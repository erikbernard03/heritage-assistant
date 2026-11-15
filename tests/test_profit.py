"""
Test deterministici del calcolo net profit (nessuna rete, nessuna credenziale).

Verificano che la matematica torni esattamente, secondo la formula della spec.
"""
from src.config_loader import CogsResolver
from src.metrics.profit import compute_breakeven, compute_daily_metrics

RESOLVER = CogsResolver()  # usa config/cogs.yaml reale


def _order(order_id, total, line_items, cancelled=False):
    return {
        "id": order_id,
        "total_price": total,
        "cancelled_at": "2026-05-29T10:00:00Z" if cancelled else None,
        "line_items": line_items,
    }


def test_cogs_resolution():
    # handle custom noto (sterling silver signet — M23 base $47.90)
    assert RESOLVER.cogs_for_handle("personalized-sterling-silver-signet-ring") == 47.90
    # classic ring -> 3
    assert RESOLVER.cogs_for_handle("carnelian-signet-ring") == 3
    # sconosciuto -> default 3
    assert RESOLVER.cogs_for_handle("prodotto-inesistente-xyz") == 3
    # match per titolo quando l'handle non è noto
    assert RESOLVER.cogs_for_handle(None, "Carnelian Signet Ring") == 3


def test_cogs_title_rules_family_match():
    r = RESOLVER
    # variante gold signet ROUND NON elencata negli handle -> 11.20 (M23 base)
    assert r.cogs_for_handle(
        "personalized-gold-plated-signet-ring-raised-black-paint",
        "Personalized Gold Plated Signet Ring (Raised, Black Paint)",
    ) == 11.20
    # variante white gold SQUARE -> 7.75 (regola square PRIMA del generico signet)
    assert r.cogs_for_handle(
        "personalized-white-gold-plated-square-signet-ring",
        "Personalized White Gold Plated Square Signet Ring",
    ) == 7.75
    # Coat of Arms Bracelet -> 7.75 (M23 base)
    assert r.cogs_for_handle(
        "personalized-coat-of-arms-bracelet", "Personalized Coat of Arms Bracelet"
    ) == 7.75
    # Sterling variante (non in custom_products) -> 47.90, NON 11.20 (regola prima del generico)
    assert r.cogs_for_handle(
        "personalized-sterling-silver-signet-ring-engraved",
        "Personalized Sterling Silver Signet Ring Engraved",
    ) == 47.90
    # Ring Size Adjuster Kit -> 1.72 (M23 base)
    assert r.cogs_for_handle("ring-size-adjuster-kit", "Ring Size Adjuster Kit") == 1.72
    # classic/stone ring (NON personalized) -> 3 (non aggancia la regola signet)
    assert r.cogs_for_handle("amethyst-signet-ring", "Amethyst Signet Ring") == 3


def test_cogs_verification_all_products():
    """Verifica esplicita del mapping richiesto (ordine: first match wins)."""
    r = RESOLVER
    cases = [
        # (handle, title, expected)
        ("personalized-coat-of-arms-necklace",
         "Personalized Coat of Arms Necklace", 7.75),
        ("personalized-coat-of-arms-bracelet",
         "Personalized Coat of Arms Bracelet", 7.75),
        ("personalized-sterling-silver-signet-ring",
         "Personalized Sterling Silver Signet Ring", 47.90),
        ("personalized-gold-plated-square-signet-ring",
         "Personalized Gold Plated Square Signet Ring", 7.75),
        ("personalized-white-gold-plated-square-signet-ring",
         "Personalized White Gold Plated Square Signet Ring", 7.75),
        ("personalized-gold-plated-signet-ring",
         "Personalized Gold Plated Signet Ring", 11.20),
        ("personalized-white-gold-plated-signet-ring",
         "Personalized White Gold Plated Signet Ring", 11.20),
        # wooden box (handle custom_products) -> M23 base $2.76
        ("personalized-wooden-ring-box", "Personalized Wooden Ring Box", 2.76),
    ]
    for handle, title, expected in cases:
        assert r.cogs_for_handle(handle, title) == expected, (handle, title)
        # match anche solo per titolo (handle assente)
        assert r.cogs_for_handle(None, title) == expected, ("title-only", title)


def test_daily_metrics_basic():
    # 2 ordini: uno personalized sterling (M23 base 47.90) + uno classic (3)
    handle_map = {111: "personalized-sterling-silver-signet-ring", 222: "carnelian-signet-ring"}
    orders = [
        _order(1, "100.00", [{"id": 10, "product_id": 111, "title": "Sterling", "quantity": 1}]),
        _order(2, "50.00", [{"id": 20, "product_id": 222, "title": "Carnelian", "quantity": 2}]),
    ]
    m = compute_daily_metrics("2026-05-29", orders, handle_map, resolver=RESOLVER)

    assert m.num_orders == 2
    assert m.revenue == 150.0
    # COGS: 47.90*1 + 3*2 = 53.90
    assert round(m.cogs_total, 2) == 53.90
    # spedizione: 7 * 2 = 14 (giorno pre-2026-11-01 -> flat $7/ordine)
    assert m.shipping_total == 14.0
    # fee: 0.075 * 150 = 11.25
    assert round(m.payment_fees, 2) == 11.25
    # operativo = 150 - 53.90 - 14 - 11.25 - 0 = 70.85
    assert round(m.net_profit_operativo, 2) == 70.85
    # costi fissi DATATI: 2026-05-29 è PRIMA del 2026-06-11 -> 5668/30 = 188.93
    assert round(m.fixed_cost_daily, 2) == 188.93
    # netto = 70.85 - 188.93 = -118.08
    assert round(m.net_profit_netto, 2) == -118.08
    # AOV = 150/2 = 75
    assert m.aov == 75.0


def test_cancelled_orders_excluded():
    handle_map = {222: "carnelian-signet-ring"}
    orders = [
        _order(1, "50.00", [{"id": 20, "product_id": 222, "title": "Carnelian", "quantity": 1}], cancelled=True),
    ]
    m = compute_daily_metrics("2026-05-29", orders, handle_map, resolver=RESOLVER)
    assert m.num_orders == 0
    assert m.revenue == 0.0


def test_tax_excluded_shipping_kept_in_net_profit():
    """Le TASSE sono ESCLUSE da revenue; la spedizione del cliente RESTA in revenue."""
    handle_map = {222: "carnelian-signet-ring"}
    # current_total_price 60 = prodotto 50 + IVA 6 + spedizione 4; tassa = 6
    order = {
        "id": 1, "current_total_price": "60.00", "total_price": "60.00", "cancelled_at": None,
        "current_total_tax": "6.00", "total_tax": "6.00",
        "total_shipping_price_set": {"shop_money": {"amount": "4.00"}},
        "line_items": [{"id": 20, "product_id": 222, "title": "Carnelian", "quantity": 1}],
    }
    m = compute_daily_metrics("2026-05-29", [order], handle_map, resolver=RESOLVER)

    # revenue = current_total_price − current_total_tax = 60 − 6 = 54 (tasse ESCLUSE, ship dentro)
    assert m.revenue == 54.0
    # fee 7.5% sulla revenue NETTA tasse; net = 54 − 3(COGS) − 7(ship cost) − 4.05(fee) = 39.95
    assert round(m.payment_fees, 2) == 4.05
    assert round(m.net_profit_operativo, 2) == 39.95
    # tasse tracciate a parte (NON in revenue); product_revenue = revenue − spedizione
    assert m.tax_collected == 6.0
    assert round(m.product_revenue + m.shipping_collected, 2) == 54.0
    assert round(m.product_revenue, 2) == 50.0


def test_shipping_collected_fallback_to_shipping_lines():
    handle_map = {222: "carnelian-signet-ring"}
    order = {
        "id": 1, "total_price": "55.00", "cancelled_at": None, "total_tax": "0",
        "shipping_lines": [{"price": "5.00"}],  # niente total_shipping_price_set
        "line_items": [{"id": 20, "product_id": 222, "title": "Carnelian", "quantity": 1}],
    }
    m = compute_daily_metrics("2026-05-29", [order], handle_map, resolver=RESOLVER)
    assert m.shipping_collected == 5.0
    assert m.tax_collected == 0.0


def test_compute_breakeven_4day_avg():
    """FEATURE 1: break-even ROAS/CPA dalla media (aggregata) dei giorni precedenti."""
    # 4 giorni: totali revenue=400, ordini=4, cogs=40  -> AOV=100, COGS/ordine=10
    rows = [
        {"revenue": 100, "num_orders": 1, "cogs_total": 10},
        {"revenue": 100, "num_orders": 1, "cogs_total": 10},
        {"revenue": 100, "num_orders": 1, "cogs_total": 10},
        {"revenue": 100, "num_orders": 1, "cogs_total": 10},
    ]
    be_roas, be_cpa = compute_breakeven(rows)
    # break-even CPA = 100 - 10 - 0.075*100 - 7 = 75.5 (invariato)
    assert round(be_cpa, 2) == 75.5
    # break-even ROAS ora sottrae COGS + fee + spedizione: 100 / 75.5
    assert round(be_roas, 4) == round(100 / 75.5, 4)
    # ROAS == AOV / CPA (coerenti)
    assert round(be_roas, 6) == round(100 / be_cpa, 6)


def test_compute_breakeven_insufficient_data():
    assert compute_breakeven([]) == (None, None)
    assert compute_breakeven([{"revenue": 0, "num_orders": 0, "cogs_total": 0}]) == (None, None)


class _FakeStore:
    """Store fittizio: ritorna le righe 'più recenti che esistono' (con buchi)."""

    def __init__(self, rows):
        self._rows = rows

    def get_daily_metrics_before(self, day, limit=4):
        return [r for r in self._rows if r["day"] < day][:limit]


def test_load_breakeven_uses_4_real_days_despite_gaps():
    from src.report import _load_breakeven

    # giorni reali NON contigui (06-06/07/08 mancano): 06-09, 06-05, 06-02, 06-01
    rows = [
        {"day": "2026-06-09", "revenue": 100, "num_orders": 1, "cogs_total": 10},
        {"day": "2026-06-05", "revenue": 100, "num_orders": 1, "cogs_total": 10},
        {"day": "2026-06-02", "revenue": 100, "num_orders": 1, "cogs_total": 10},
        {"day": "2026-06-01", "revenue": 100, "num_orders": 1, "cogs_total": 10},
        {"day": "2026-05-20", "revenue": 999, "num_orders": 9, "cogs_total": 99},  # oltre i 4
    ]
    be = _load_breakeven("2026-06-10", store=_FakeStore(rows))
    # 4 giorni reali aggregati -> AOV 100, COGS/ord 10 -> CPA = 100-10-7.5-7 = 75.5
    assert round(be["cpa"], 2) == 75.5
    assert round(be["roas"], 6) == round(100 / 75.5, 6)


def test_load_breakeven_single_day_still_works():
    """Anche con un solo giorno reale, calcola (non resta vuoto/None per i buchi)."""
    from src.report import _load_breakeven

    rows = [{"day": "2026-06-09", "revenue": 120, "num_orders": 1, "cogs_total": 12}]
    be = _load_breakeven("2026-06-10", store=_FakeStore(rows))
    assert be["cpa"] is not None and be["roas"] is not None


class _FakeShop:
    """Shop fittizio: handle_map fisso + un ordine round-signet per ogni giorno."""

    currency_to_usd = 1.0        # store in USD (nessuna conversione)

    def __init__(self):
        self.handle_map = {111: "personalized-gold-plated-signet-ring"}

    def get_products_handle_map(self):
        return self.handle_map

    def get_orders(self, start, end):
        # 1 ordine, 1 round signet -> COGS = costo corrente del round signet
        return [{
            "id": 1, "total_price": "100.00", "cancelled_at": None,
            "line_items": [{"id": 10, "product_id": 111,
                            "title": "Personalized Gold Plated Signet Ring", "quantity": 1}],
        }]

    def get_sessions(self, day):
        # sessioni reali Shopify (scope read_reports disponibile nel fake)
        return 440


class _CaptureStore:
    """Cattura le righe daily_metrics scritte dal backfill."""

    def __init__(self):
        self.written = {}
        self.units = {}

    def upsert_orders(self, orders, handle_map):
        pass

    def upsert_line_items(self, metrics):
        pass

    def upsert_daily_metrics(self, metrics):
        self.written[metrics.day] = metrics

    def upsert_product_units(self, day, units_by_key, store="com"):
        self.units[day] = dict(units_by_key)

    def upsert_store_daily(self, day, store, metrics):
        pass


def test_backfill_recomputes_cogs_from_current_config():
    """
    /backfill RICALCOLA cogs_total dalla config CORRENTE (cogs.yaml su disco) e
    sovrascrive la riga daily_metrics — NON lascia il vecchio valore. Round signet
    base (M23) = 11.20: per 1 ordine round-signet il backfill deve scrivere cogs_total=11.20.

    Il backfill costruisce un resolver FRESCO (CogsResolver()) e invalida il singleton
    @lru_cache di get_resolver(): verifichiamo entrambe le cose.
    """
    import src.config_loader as cl
    from src.report import backfill_daily_metrics

    # Scalda il singleton PRIMA: dimostra che dopo il backfill viene invalidato.
    warmed = cl.get_resolver()
    assert cl.get_resolver() is warmed            # cache attiva (stesso oggetto)

    store = _CaptureStore()
    result = backfill_daily_metrics(
        "2026-06-24", "2026-06-24", shop=_FakeShop(), store=store
    )

    # cogs_total scritto = costo CORRENTE del round signet (M23 base 11.20), non stale.
    m = store.written["2026-06-24"]
    assert round(m.cogs_total, 2) == 11.20
    # visitatori reali (sessioni Shopify) salvati sul giorno
    assert m.store_sessions == 440
    # unità prodotto classificate e salvate (round signet)
    assert store.units["2026-06-24"] == {"gold_signet_round": 1}
    # il riepilogo restituito riporta cogs_total + cogs/order + sessions
    day, orders, rev, cogs, cogs_po, sessions = result[0][:6]
    assert orders == 1 and cogs == 11.20 and cogs_po == 11.20 and sessions == 440
    # il singleton è stato invalidato dal backfill (nuovo oggetto al prossimo accesso)
    assert cl.get_resolver() is not warmed


def test_backfill_sessions_none_when_scope_missing():
    """Se le sessioni Shopify non sono disponibili (scope mancante), store_sessions=None
    e il riepilogo riporta sessions=None (la dashboard stimerà i visitatori)."""
    from src.report import backfill_daily_metrics

    class _NoSessionsShop(_FakeShop):
        def get_sessions(self, day):
            return None                      # scope read_reports mancante

    store = _CaptureStore()
    result = backfill_daily_metrics(
        "2026-06-24", "2026-06-24", shop=_NoSessionsShop(), store=store
    )
    assert store.written["2026-06-24"].store_sessions is None
    assert result[0][5] is None              # sessions nel tuple
