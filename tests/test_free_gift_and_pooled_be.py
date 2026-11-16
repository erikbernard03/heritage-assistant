"""Free gift bracelets (COGS reale + non contano come pezzi spediti quando gratis) e
break-even per store con spedizione reale / 4 giorni pooled."""
from src.config_loader import CogsResolver
from src.metrics.store_report import build_store_view, store_breakeven
from src.report import _pooled_store_breakevens

NOV = "2026-11-15"


def _cfg():
    return CogsResolver()


def test_gift_bracelet_real_cogs_from_nov():
    c = _cfg()
    assert c.cogs_for_handle(None, "Rope Bracelet", NOV) == 1.54
    assert c.cogs_for_handle(None, "Cuban Bracelet", NOV) == 1.65
    assert c.cogs_for_handle(None, "White Gold Rope Bracelet", NOV) == 0.99
    assert c.cogs_for_handle(None, "White Gold Cuban Bracelet", NOV) == 1.10
    assert c.cogs_for_handle(None, "Silver Cuban Bracelet", NOV) == 1.10
    # PRE-ORDER omonimi restano $3 (titolo diverso)
    assert c.cogs_for_handle(None, "Rope Bracelet (PRE-ORDER)", NOV) == 3.00
    # storico prima del 2026-11-01 invariato
    assert c.cogs_for_handle(None, "Rope Bracelet", "2026-10-25") == 3.00


def _li(title, price, qty=1, discount=None):
    li = {"title": title, "price": str(price), "quantity": qty}
    if discount is not None:
        li["discount_allocations"] = [{"amount": str(discount)}]
    return li


def test_free_gift_not_counted_as_piece():
    c = _cfg()
    order = {"shipping_address": {"country_code": "US"}, "line_items": [
        _li("Personalized Gold Plated Signet Ring", 79),
        _li("Cuban Bracelet", 45, discount=45),
        _li("Rope Bracelet", 45, discount=45),
    ]}
    assert c.order_pieces(order, NOV) == 1
    assert round(c.shipping_for_order(order, NOV), 2) == 6.50      # US base, 1 pezzo


def test_paid_gift_title_still_counts():
    c = _cfg()
    order = {"shipping_address": {"country_code": "US"}, "line_items": [
        _li("Personalized Gold Plated Signet Ring", 79),
        _li("Rope Bracelet", 45),                                    # pagato: conta
    ]}
    assert c.order_pieces(order, NOV) == 2


def test_free_ring_b2g1_still_counts():
    c = _cfg()
    order = {"shipping_address": {"country_code": "US"}, "line_items": [
        _li("Personalized Gold Plated Signet Ring", 69, qty=2),
        _li("Personalized White Gold Plated Signet Ring", 69, discount=69),  # B2G1F: pezzo vero
    ]}
    assert c.order_pieces(order, NOV) == 3


def test_store_breakeven_uses_real_shipping_not_flat_7():
    # .com 2026-11-15: AOV 139.87, COGS 36.33, fee 7.5%, shipping 10.48 / ordine
    rows = [{"revenue": 9371.35, "num_orders": 67, "cogs_total": 2434.18,
             "shipping_total": 702.10, "day": NOV}]
    be = store_breakeven(rows, "com")
    assert round(be["cpa"], 2) == 82.57
    assert round(be["roas"], 2) == 1.69


class _FakeStore:
    def __init__(self, rows):
        self.rows = rows

    def get_store_daily_before(self, day, store, limit=4):
        return [r for r in self.rows if r["store"] == store and r["day"] < day][:limit]


def test_pooled_store_breakeven_replaces_own_day():
    own = build_store_view("com", 1000, 10, 200, 0, {"roas": 9.9, "cpa": 1.0})
    rows = [{"store": "com", "day": f"2026-11-1{i}", "revenue": 1400, "orders": 10,
             "cogs_total": 300, "shipping_total": 100} for i in range(1, 5)]
    out = _pooled_store_breakevens([own], NOV, store=_FakeStore(rows))
    be = out[0]["breakeven"]
    # AOV 140 − COGS 30 − fee 10.5 − ship 10 = 89.5 ; ROAS 140/89.5
    assert round(be["cpa"], 2) == 89.50
    assert round(be["roas"], 2) == 1.56
    assert out[0]["be_basis"] == "pooled"


def test_pooled_falls_back_to_own_day_without_rows():
    own = build_store_view("co", 500, 5, 100, 0, {"roas": 1.4, "cpa": 70.0})
    out = _pooled_store_breakevens([own], NOV, store=_FakeStore([]))
    assert out[0]["breakeven"]["roas"] == 1.4
    assert "be_basis" not in out[0]
