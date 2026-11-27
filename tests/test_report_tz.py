"""
Passaggio del sistema ai giorni Asia/Dubai (REPORT_TZ). Nessuna rete.

Copre:
(a) un ordine a 23:30 Roma = 02:30 Dubai del giorno DOPO cade sul giorno di Dubai;
(b) il filtro di confine [start, end) a mezzanotte Dubai evita il doppio conteggio;
(c) la guardia del cron scatta UNA sola volta, a 20:00 UTC (= mezzanotte Dubai).
"""
from datetime import date, datetime, timezone

import pytz

from config import settings
from src.report import _orders_in_window, day_window


def _order(oid, created_at):
    return {"id": oid, "created_at": created_at, "total_price": "10.00",
            "cancelled_at": None, "line_items": []}


def test_report_tz_default_is_dubai():
    assert settings.REPORT_TZ == "Asia/Dubai"
    # TIMEZONE è alias retro-compatibile e punta allo stesso fuso
    assert settings.TIMEZONE == settings.REPORT_TZ


def test_day_window_is_dubai_midnight():
    w = day_window(date(2026, 1, 16))
    assert w.day_str == "2026-01-16"
    # start = mezzanotte Dubai (UTC+4) = 20:00 UTC del giorno prima; fine esclusiva +24h
    assert w.start.astimezone(timezone.utc) == datetime(2026, 1, 15, 20, 0, tzinfo=timezone.utc)
    assert w.end.astimezone(timezone.utc) == datetime(2026, 1, 16, 20, 0, tzinfo=timezone.utc)


# (a) 23:30 Roma (inverno, CET +1) = 22:30 UTC = 02:30 Dubai del giorno DOPO.
def test_order_2330_rome_lands_on_next_dubai_day():
    o = _order(1, "2026-01-15T23:30:00+01:00")      # 23:30 Roma del 15/01
    win_16 = day_window(date(2026, 1, 16))          # giorno Dubai 16/01
    win_15 = day_window(date(2026, 1, 15))          # giorno Dubai 15/01
    # cade sul giorno di Dubai 16/01 (02:30 Dubai), NON sul 15/01
    assert _orders_in_window([o], win_16) == [o]
    assert _orders_in_window([o], win_15) == []


# (a-bis) stessa cosa d'estate: 23:30 Roma (CEST +2) = 21:30 UTC = 01:30 Dubai del giorno dopo.
def test_order_2330_rome_summer_lands_on_next_dubai_day():
    o = _order(2, "2026-08-11T23:30:00+02:00")      # 23:30 Roma dell'11/08
    assert _orders_in_window([o], day_window(date(2026, 8, 12))) == [o]
    assert _orders_in_window([o], day_window(date(2026, 8, 11))) == []


# (b) confine di mezzanotte Dubai: [start, end) -> l'ordine di mezzanotte sta in UN solo giorno.
def test_midnight_boundary_no_double_count():
    # mezzanotte Dubai del 16/01 = 20:00 UTC del 15/01 (istante di confine fra i due giorni).
    midnight = _order(3, "2026-01-15T20:00:00+00:00")
    win_16 = day_window(date(2026, 1, 16))
    win_15 = day_window(date(2026, 1, 15))
    # start INCLUSIVO -> appartiene al 16/01
    assert _orders_in_window([midnight], win_16) == [midnight]
    # end ESCLUSIVO -> NON ricompare nel 15/01 (niente doppio conteggio al boundary)
    assert _orders_in_window([midnight], win_15) == []
    # e un ordine un minuto PRIMA della mezzanotte Dubai resta sul 15/01
    just_before = _order(4, "2026-01-15T19:59:00+00:00")
    assert _orders_in_window([just_before], win_15) == [just_before]
    assert _orders_in_window([just_before], win_16) == []


# (c) guardia cron: scatta SOLO a mezzanotte Dubai = 20:00 UTC (NO DST), una sola volta al giorno.
def test_cron_guard_fires_once_at_2000_utc(monkeypatch):
    import src.run_daily as rd
    monkeypatch.delenv("RAILWAY_CRON_GUARD", raising=False)   # guardia ATTIVA (default)

    # 20:00 UTC = 00:00 Dubai -> invia
    fire, hour = rd._should_run_now(now=datetime(2026, 1, 15, 20, 0, tzinfo=timezone.utc))
    assert fire is True and hour == 0
    # un'ora prima/dopo -> NON invia
    assert rd._should_run_now(now=datetime(2026, 1, 15, 19, 0, tzinfo=timezone.utc))[0] is False
    assert rd._should_run_now(now=datetime(2026, 1, 15, 21, 0, tzinfo=timezone.utc))[0] is False
    # su tutte le 24 ore UTC del giorno scatta ESATTAMENTE una volta
    fires = sum(
        1 for h in range(24)
        if rd._should_run_now(now=datetime(2026, 1, 15, h, 0, tzinfo=timezone.utc))[0]
    )
    assert fires == 1
    # vale tutto l'anno (niente DST a Dubai): anche in estate 20:00 UTC = mezzanotte Dubai
    assert rd._should_run_now(now=datetime(2026, 8, 11, 20, 0, tzinfo=timezone.utc))[0] is True


def test_cron_guard_disabled_always_runs(monkeypatch):
    import src.run_daily as rd
    monkeypatch.setenv("RAILWAY_CRON_GUARD", "0")
    # a qualsiasi ora -> invia
    assert rd._should_run_now(now=datetime(2026, 1, 15, 13, 0, tzinfo=timezone.utc))[0] is True
