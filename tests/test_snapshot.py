"""
Test deterministici degli snapshot single-day /today e /yesterday.
Nessuna rete: la matematica usa compute_daily_metrics + il resolver reale; il wiring
(header, provisional, break-even del giorno stesso) si testa monkeypatchando _gather_day.
"""
from datetime import datetime

import pytz

from src.config_loader import CogsResolver
from src.metrics.profit import DailyMetrics, compute_daily_metrics
from src.report import (
    GatheredDay,
    _own_day_breakeven,
    _store_views_live,
    build_today_snapshot,
    build_yesterday_snapshot,
    format_snapshot,
)

RESOLVER = CogsResolver()


def _order(oid, total, title, qty=1):
    return {"id": oid, "total_price": str(total), "cancelled_at": None,
            "line_items": [{"id": oid * 10, "title": title, "quantity": qty}]}


def _gathered(m, **kw):
    # store_views con la sola vista .com (own-day break-even), come nel path live mono-store.
    kw.setdefault("meta_daily", None)
    kw.setdefault("google_daily", None)
    kw.setdefault("klaviyo_daily", None)
    return GatheredDay(metrics=m, meta_campaigns=[], tiktok_daily=None,
                       tiktok_campaigns=[], klaviyo_campaigns=[],
                       store_views=_store_views_live([("com", [], {}, m)]), **kw)


def _two_gold_signet_day():
    # 2 ordini, 1 gold round signet ciascuno (COGS M23 base 11.20); rev 100 + 50 = 150
    orders = [_order(1, 100, "Personalized Gold Plated Signet Ring"),
              _order(2, 50, "Personalized Gold Plated Signet Ring")]
    return compute_daily_metrics("2026-08-19", orders, {}, resolver=RESOLVER)


def test_own_day_breakeven_from_that_days_numbers():
    m = _two_gold_signet_day()
    # AOV 75, COGS/order 11.20 -> be_cpa = 75 - 11.20 - 0.075*75 - 7 = 51.175 ; roas = 75/51.175
    be = _own_day_breakeven(m)
    assert round(be["cpa"], 3) == 51.175
    assert round(be["roas"], 6) == round(75 / 51.175, 6)


def test_own_day_breakeven_zero_orders_is_none():
    m = compute_daily_metrics("2026-08-19", [], {}, resolver=RESOLVER)
    be = _own_day_breakeven(m)
    assert be["roas"] is None and be["cpa"] is None
    assert be["profit_roas"] is None and be["profit_cpa"] is None


def test_snapshot_math_and_layout():
    m = _two_gold_signet_day()
    text = format_snapshot(_gathered(m), _own_day_breakeven(m),
                           "📊 *Today so far — 2026-08-19 14:30 Rome* _(USD)_",
                           provisional=True)
    assert "Today so far — 2026-08-19 14:30 Rome" in text
    # sezione PER STORE (.com) con le metriche complete dello store
    assert "*PER STORE*" in text
    assert "🏪 *heritagering.com*" in text
    assert "💰 Revenue *$150.00* · 🛒 Orders *2* · 🧾 AOV $75.00" in text
    assert "🏷️ COGS $22.40 ($11.20/order) · 📦 Shipping $14.00 · 💳 Fees $11.25 (7.5%)" in text
    # net operating/profit NON compaiono nella sezione store — solo sulla riga TOTAL
    assert "💵 Net operating" not in text
    # break-even dello store (own AOV/COGS): 75/51.175 = 1.47x ; CPA $51.17
    assert "⚖️ Break-even ROAS 1.47x · CPA $51.17 _(own day)_" in text
    # riga TOTAL: net operating 102.35, net = 102.35 − 203.90(fixed) = −101.55
    assert "Σ *TOTAL*" in text
    assert "Net operating *$102.35*" in text
    assert "Net _(− fixed $203.90)_ *$-101.55*" in text
    assert "today's ad attribution is provisional" in text


def test_snapshot_zero_orders_shows_na_and_no_provisional_note():
    m = compute_daily_metrics("2026-08-18", [], {}, resolver=RESOLVER)
    text = format_snapshot(_gathered(m), _own_day_breakeven(m),
                           "📊 *Yesterday — 2026-08-18* _(USD)_", provisional=False)
    # store senza ordini -> "no orders"
    assert "🏪 *heritagering.com* — no orders" in text
    assert "Σ *TOTAL*" in text
    assert "_No ad-platform data yet._" in text
    assert "provisional" not in text          # nessuna nota per ieri


def test_snapshot_platform_lines_and_provisional_flag():
    m = _two_gold_signet_day()
    g = _gathered(
        m,
        meta_daily={"spend": 40.0, "revenue": 120.0, "roas": 3.0, "orders": 2, "cpa": 20.0},
        klaviyo_daily={"revenue": 15.0},
    )
    text = format_snapshot(g, _own_day_breakeven(m), "H", provisional=True)
    # riga compatta piattaforma nella sezione AD PLATFORMS
    assert "📣 Meta — spend $40.00 · rev $120.00 · ROAS 3.00x · 2 purch" in text
    # Meta ROAS vs break-even dello store nella sezione .com
    assert "📣 Meta ROAS 3.00x (break-even 1.47x)" in text
    assert "✉️ Klaviyo campaign revenue (.com): $15.00" in text


def test_build_today_snapshot_wiring(monkeypatch):
    m = _two_gold_signet_day()
    monkeypatch.setattr("src.report._gather_day", lambda window, persist: _gathered(m))
    # now nel fuso dei report (Asia/Dubai): l'header mostra l'ora e il label REPORT_TZ.
    now = pytz.timezone("Asia/Dubai").localize(datetime(2026, 8, 19, 14, 30))
    text = build_today_snapshot(now=now)
    assert "Today so far — 2026-08-19 14:30 Dubai" in text
    assert "today's ad attribution is provisional" in text
    # break-even per store dai propri numeri (own AOV/COGS)
    assert "_(own day)_" in text


def test_build_yesterday_snapshot_wiring(monkeypatch):
    m = _two_gold_signet_day()
    captured = {}

    def _fake_gather(window, persist):
        captured["persist"] = persist
        captured["day"] = window.day_str
        return _gathered(m)

    monkeypatch.setattr("src.report._gather_day", _fake_gather)
    now = pytz.timezone("Europe/Rome").localize(datetime(2026, 8, 19, 9, 0))
    text = build_yesterday_snapshot(now=now)
    assert "Yesterday — 2026-08-18" in text
    assert captured["day"] == "2026-08-18"
    assert captured["persist"] is True          # ieri completo -> refresh canonico
    assert "provisional" not in text
