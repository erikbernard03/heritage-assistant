"""
Job notturno (ONE-SHOT): genera il report di IERI, lo invia su Telegram, ed ESCE.

Deve terminare in pochi secondi. NON avvia il bot in polling né alcun processo
long-running: è uno script one-shot che fa il suo lavoro e termina.

GARANZIE DI TERMINAZIONE (anti-hang):
- Invio Telegram via HTTP sincrono (requests): niente event loop asyncio / client
  async di python-telegram-bot.
- Generazione report a prova di guasto: se un connettore fallisce/va in timeout, la
  sua parte viene saltata (0/empty) e il report parte comunque (vedi src/report.py).
- WATCHDOG: un thread daemon forza l'uscita (os._exit) se l'intera run supera ~3 min.
- USCITA HARD con os._exit(): termina subito il processo senza attendere thread o
  connection pool ancora vivi (es. il thread di refresh token di Supabase), che
  altrimenti terrebbero il processo in stato Running per ore.

Schedulazione su Railway (Cron Schedule in UTC):

    Cron Schedule (UTC):  0 20 * * *      (= mezzanotte Asia/Dubai, UTC+4, NO DST)
    Variabile (opzionale): RAILWAY_CRON_GUARD  (default = guardia ATTIVA)

La guardia mezzanotte-REPORT_TZ è ATTIVA DI DEFAULT (anche senza env var). Per disattivarla
(test/refresh immediato) imposta RAILWAY_CRON_GUARD=0.
La guardia fa procedere SOLO la run che cade alle 00:xx del fuso dei report (settings.REPORT_TZ,
default Asia/Dubai). Dubai non ha ora legale: 20:00 UTC = 00:00 Dubai tutto l'anno, quindi con
cron `0 20 * * *` parte esattamente UN report al giorno a mezzanotte di Dubai.
(La guardia resta generica: con un fuso DST basterebbe schedulare i due slot UTC di confine,
come si faceva per Europe/Rome con `0 22,23 * * *`.)
"""
from __future__ import annotations

import os
import sys
import threading
import time as _time
from datetime import datetime
from typing import Optional

import pytz
import requests

from config import settings
from src.report import build_daily_report

_SEND_TIMEOUT = 30  # secondi per ogni chiamata Telegram
# Tetto massimo per l'intera run; oltre, il watchdog forza l'uscita. 300s di default per
# dare margine alla run con DUE store Shopify (doppio pull ordini/handle/sessioni) +
# Stripe: con 180s il watchdog poteva uccidere il processo DURANTE _persist, lasciando le
# tabelle per-store a metà (buco silenzioso). _persist ora scrive le per-store PRIMA della
# rete lenta, ma il margine extra evita del tutto la corsa.
WATCHDOG_SECONDS = int(os.getenv("RUN_DAILY_WATCHDOG_SECONDS", "300"))


def _start_watchdog(seconds: int) -> None:
    """Thread daemon: se la run supera `seconds`, forza l'uscita immediata."""
    def _kill() -> None:
        _time.sleep(seconds)
        print(f"[run_daily] WATCHDOG: run exceeded {seconds}s — forcing exit.", flush=True)
        os._exit(2)

    threading.Thread(target=_kill, daemon=True, name="run-daily-watchdog").start()


def _should_run_now(now: Optional[datetime] = None) -> tuple[bool, int]:
    """
    (deve_inviare, ora_REPORT_TZ).

    La guardia mezzanotte-REPORT_TZ è ATTIVA DI DEFAULT (anche se la env var non è impostata):
    invia SOLO se nel fuso dei report (settings.REPORT_TZ, default Asia/Dubai) è l'ora 00:xx.
    Dubai non ha ora legale, quindi mezzanotte Dubai = 20:00 UTC tutto l'anno: con cron UTC
    `0 20 * * *` la run cade sempre a mezzanotte Dubai e invia (una sola volta al giorno).
    La logica è GENERICA (non Rome-specifica): per un fuso con DST basterebbero i due slot UTC.
    Per disabilitare la guardia (es. test/refresh immediato): RAILWAY_CRON_GUARD=0.
    `now` è iniettabile per i test (qualsiasi istante tz-aware o naive-UTC).
    """
    tz = pytz.timezone(settings.REPORT_TZ)
    if now is None:
        local = datetime.now(tz)
    else:
        if now.tzinfo is None:
            now = pytz.utc.localize(now)
        local = now.astimezone(tz)
    local_hour = local.hour
    guard = os.getenv("RAILWAY_CRON_GUARD", "1").strip().lower()
    if guard in ("0", "false", "no", "off", "disabled"):
        return True, local_hour       # guardia disabilitata -> esegue/invia sempre
    return local_hour == 0, local_hour


def _send(text: str) -> None:
    """Invia il report via HTTP sincrono (chunked per il limite 4096; fallback no-markdown)."""
    url = f"https://api.telegram.org/bot{settings.TELEGRAM_BOT_TOKEN}/sendMessage"
    chunk = 3900
    for i in range(0, len(text), chunk):
        part = text[i : i + chunk]
        resp = requests.post(
            url,
            json={"chat_id": settings.TELEGRAM_CHAT_ID, "text": part, "parse_mode": "Markdown"},
            timeout=_SEND_TIMEOUT,
        )
        if not resp.ok:
            # es. errore di parsing Markdown -> reinvia come testo semplice
            requests.post(
                url,
                json={"chat_id": settings.TELEGRAM_CHAT_ID, "text": part},
                timeout=_SEND_TIMEOUT,
            )


def main() -> int:
    """Esegue una volta sola e ritorna un exit code (0 = ok)."""
    should_send, local_hour = _should_run_now()
    tz_name = settings.REPORT_TZ
    local_now = datetime.now(pytz.timezone(tz_name)).strftime("%Y-%m-%d %H:%M")
    guard_env = os.getenv("RAILWAY_CRON_GUARD", "(unset→guard ON)")
    print(
        f"[run_daily] {tz_name} now {local_now} (hour {local_hour}) · "
        f"RAILWAY_CRON_GUARD={guard_env} · decision="
        f"{'SEND (midnight ' + tz_name + ')' if should_send else 'SKIP (not midnight ' + tz_name + ')'}",
        flush=True,
    )
    if not should_send:
        return 0

    # Log esplicito del giorno trattato: così nei log di Railway si vede CHE notte
    # è girato il cron (e, con il log di _persist, se il giorno è stato salvato).
    from src.report import yesterday_window

    target = yesterday_window().day_str
    print(f"[run_daily] RUN START — report day={target}", flush=True)

    # Generazione: se fallisce del tutto, invio comunque una nota di errore.
    try:
        _, text = build_daily_report(persist=True)
    except Exception as exc:  # noqa: BLE001
        print(f"[run_daily] report generation FAILED for day={target}: {exc}", flush=True)
        text = f"⚠️ Daily report could not be generated: {exc}"

    try:
        _send(text)
        print("[run_daily] report sent.", flush=True)
    except Exception as exc:  # noqa: BLE001
        print(f"[run_daily] send FAILED: {exc}", flush=True)
        return 1

    # DOPO l'invio (così non ritarda il report): rinfresca la cache Klaviyo del mese CORRENTE
    # su Supabase, poi warm-up UNA-TANTUM dei mesi PASSATI mancanti (sequenziale, idempotente:
    # i mesi già in cache sono saltati per sempre). Così il primo load della dashboard è
    # DB-only e veloce. Best-effort — eventuali errori non toccano il report già inviato.
    try:
        from src.report import refresh_klaviyo_month_cache, warm_klaviyo_past_months

        refresh_klaviyo_month_cache()
        warm_klaviyo_past_months()
    except Exception as exc:  # noqa: BLE001
        print(f"[run_daily] klaviyo cache refresh/warm-up skipped: {exc}", flush=True)
    return 0


if __name__ == "__main__":
    _start_watchdog(WATCHDOG_SECONDS)
    code = 0
    try:
        code = main() or 0
    except SystemExit as exc:
        code = exc.code if isinstance(exc.code, int) else 0
    except Exception as exc:  # noqa: BLE001
        print(f"[run_daily] fatal: {exc}", flush=True)
        code = 1
    sys.stdout.flush()
    sys.stderr.flush()
    # USCITA HARD: termina subito, ignorando thread/connection pool ancora vivi.
    os._exit(code)
