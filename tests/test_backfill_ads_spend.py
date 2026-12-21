"""
Part B — backfill_daily_metrics NON azzera più ads_spend: legge la spesa GIÀ salvata
(meta+google+tiktok) e la mette sul .com, ricalcolando il net profit salvato. Se la
lettura della spesa fallisce, il giorno NON riscrive daily_metrics né store_daily.
Nessuna rete.
"""
from src.metrics.fixed_costs import daily_fixed_allocation
from src.report import _recompute_stored_profit_for_days, backfill_daily_metrics

DAY = "2026-11-15"   # periodo overlay di novembre


class _FakeShop:
    currency_to_usd = 1.0

    def __init__(self):
        self.handle_map = {111: "personalized-gold-plated-signet-ring"}

    def get_products_handle_map(self):
        return self.handle_map

    def get_orders(self, start, end):
        return [{
            "id": 1, "current_total_price": "100.00", "cancelled_at": None,
            "created_at": f"{DAY}T10:00:00+04:00",
            "shipping_address": {"country_code": "US"},
            "line_items": [{"id": 10, "product_id": 111,
                            "title": "Personalized Gold Plated Signet Ring", "quantity": 1}],
        }]

    def get_sessions(self, day):
        return None


class _FakeStore:
    """Cattura daily_metrics e store_daily; espone la spesa-piattaforma GIÀ salvata."""

    def __init__(self, meta=0.0, google=0.0, tiktok=0.0, raise_meta=False):
        self.written = {}            # daily_metrics: day -> DailyMetrics
        self.store_daily = {}        # (day, store) -> DailyMetrics
        self._meta, self._google, self._tiktok = meta, google, tiktok
        self._raise_meta = raise_meta

    # --- letture spesa piattaforma ---
    def get_meta_daily_for_day(self, day):
        if self._raise_meta:
            raise RuntimeError("meta_daily read boom")
        return {"spend": self._meta}

    def get_google_daily_for_day(self, day):
        return {"spend": self._google}

    def get_tiktok_daily_for_day(self, day):
        return {"spend": self._tiktok}

    # --- scritture (no-op tranne cattura) ---
    def upsert_daily_metrics(self, metrics):
        self.written[metrics.day] = metrics

    def upsert_store_daily(self, day, store, metrics):
        self.store_daily[(day, store)] = metrics

    def upsert_orders(self, orders, handle_map): pass
    def upsert_line_items(self, metrics): pass
    def upsert_product_units(self, day, units_by_key, store="com"): pass
    def upsert_sales_by_country(self, day, by_country, store="com"): pass
    def upsert_sales_by_hour(self, day, by_hour, store="com"): pass
    def upsert_orders_by_source(self, day, by_source, store="com"): pass
    def upsert_refunds_daily(self, day, agg, store="com"): pass


def test_backfill_stores_ads_spend_and_net_profit():
    store = _FakeStore(meta=20.0, google=5.0, tiktok=3.0)   # totale 28
    result = backfill_daily_metrics(DAY, DAY, shop=_FakeShop(), store=store)

    m = store.written[DAY]
    assert round(m.ads_spend, 2) == 28.0
    # net profit operativo = revenue − COGS − spedizione − fee − ads (identità, con ads=28)
    expect_op = round(m.revenue - m.cogs_total - m.shipping_total - m.payment_fees - 28.0, 2)
    assert round(m.net_profit_operativo, 2) == expect_op
    # e NON è il valore senza ads (la spesa è stata davvero sottratta)
    assert round(m.net_profit_operativo, 2) != round(expect_op + 28.0, 2)
    # net profit netto = operativo − quota costi fissi datata
    fixed = daily_fixed_allocation(DAY)
    assert round(m.net_profit_netto, 2) == round(m.net_profit_operativo - fixed, 2)

    # store_daily .com riceve tutta la spesa; .co (assente qui) nessuna
    com = store.store_daily[(DAY, "com")]
    assert round(com.ads_spend, 2) == 28.0
    assert round(com.net_profit_operativo, 2) == round(
        com.revenue - com.cogs_total - com.shipping_total - com.payment_fees - 28.0, 2)

    # il riepilogo non segnala errori di lettura spesa per il giorno
    day_failed = result[0][6]
    assert not any("ads_spend" in e for e in day_failed)


def test_backfill_zero_ads_when_no_platform_spend_stored():
    store = _FakeStore(meta=0.0, google=0.0, tiktok=0.0)
    backfill_daily_metrics(DAY, DAY, shop=_FakeShop(), store=store)
    m = store.written[DAY]
    assert m.ads_spend == 0.0
    # net operativo senza ads = revenue − COGS − spedizione − fee
    assert round(m.net_profit_operativo, 2) == round(
        m.revenue - m.cogs_total - m.shipping_total - m.payment_fees, 2)


def test_backfill_failed_spend_read_does_not_overwrite_day():
    store = _FakeStore(meta=20.0, raise_meta=True)   # la lettura meta ESPLODE
    result = backfill_daily_metrics(DAY, DAY, shop=_FakeShop(), store=store)

    # daily_metrics e store_daily NON scritti per il giorno (spesa non leggibile)
    assert DAY not in store.written
    assert (DAY, "com") not in store.store_daily
    # il giorno è segnalato nel riepilogo/avviso
    day_failed = result[0][6]
    assert any("ads_spend-read" in e for e in day_failed)


class _RecomputeStore:
    """Store con le righe GIÀ salvate: cattura gli update di daily_metrics e store_daily."""

    def __init__(self, meta, google, tiktok, dm_row, com_row):
        self._meta, self._google, self._tiktok = meta, google, tiktok
        self._dm = dict(dm_row)
        self._com = dict(com_row)
        self.dm_update = None
        self.sd_update = None

    def get_meta_daily_for_day(self, day): return {"spend": self._meta}
    def get_google_daily_for_day(self, day): return {"spend": self._google}
    def get_tiktok_daily_for_day(self, day): return {"spend": self._tiktok}
    def get_daily_metrics_for_day(self, day): return dict(self._dm)
    def get_store_daily_range(self, s, e): return [dict(self._com)]

    def update_daily_metrics_ads_profit(self, day, ads, net_op, net_net):
        self.dm_update = (day, ads, net_op, net_net)

    def update_store_daily_ads_profit(self, day, store, ads, net_op):
        self.sd_update = (day, store, ads, net_op)


def test_recompute_after_refresh_updates_profit_from_stored_spend():
    # riga salvata: revenue 100, COGS 10, spedizione 6.50, fee 7.50, costi fissi 404.53
    dm = {"revenue": 100.0, "cogs_total": 10.0, "shipping_total": 6.50,
          "payment_fees": 7.50, "fixed_cost_daily": 404.53}
    com = {"store": "com", "revenue": 100.0, "cogs_total": 10.0,
           "shipping_total": 6.50, "payment_fees": 7.50}
    store = _RecomputeStore(meta=20.0, google=5.0, tiktok=3.0, dm_row=dm, com_row=com)

    _recompute_stored_profit_for_days(store, [DAY])

    # ads totale 28 -> daily_metrics: ads_spend 28, net_op = 100-10-6.5-7.5-28 = 48, net_net = 48-404.53
    assert store.dm_update == (DAY, 28.0, 48.0, round(48.0 - 404.53, 2))
    # store_daily .com: ads_spend 28, net_op 48 (store_daily non ha costi fissi)
    assert store.sd_update == (DAY, "com", 28.0, 48.0)


def test_recompute_is_noop_without_methods():
    # uno store che non espone get_daily_metrics_for_day non viene toccato (nessun errore)
    class _Bare:
        def upsert_meta_daily(self, c): pass
    _recompute_stored_profit_for_days(_Bare(), [DAY])   # non deve sollevare
