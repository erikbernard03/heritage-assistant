"""
COGS DATATO dal 2026-12-01: nuovo layer `product_costs` (match titolo normalizzato +
variante white/silver/gold/default) e merge INCATENATO degli overlay (dicembre eredita
novembre). I giorni PRIMA del 2026-12-01 NON devono cambiare. Nessuna rete.
"""
from src.config_loader import CogsResolver, _norm_product_title

R = CogsResolver()
NOV = "2026-11-30"
DEC = "2026-12-01"


def _cost(handle, title, variant, order_date):
    return R.resolve_with_source(handle, title, order_date=order_date, variant_title=variant)[0]


def test_dec_transition_cases():
    # (label, handle, title, variant, nov, dec)
    cases = [
        ("Sterling Silver Signet",
         "personalized-sterling-silver-signet-ring",
         "Personalized Sterling Silver Signet Ring", "10 / Standard", 45.51, 39.00),
        ("White Tennis Bracelet (PRE-ORDER) White Gold",
         None, "White Tennis Bracelet (PRE-ORDER)", "White Gold Plated", 3.00, 9.34),
        ("Onyx Crown Necklace White Gold",
         None, "Onyx Crown Necklace", "White Gold Plated", 1.70841, 2.82),
        ("Coat of Arms Necklace (unchanged)",
         "personalized-coat-of-arms-necklace",
         "Personalized Coat of Arms Necklace", "Standard", 8.47, 8.47),
        ("White Edge Bracelet (unchanged)",
         "white-edge-bracelet", "White Edge Bracelet", "Standard", 2.15, 2.15),
        ("Gold signet Engraved + Diamonds (unchanged)",
         "personalized-gold-plated-signet-ring",
         "Personalized Gold Plated Signet Ring", "8 / Engraved + Diamonds", 12.92, 12.92),
    ]
    for label, handle, title, variant, nov, dec in cases:
        assert round(_cost(handle, title, variant, NOV), 5) == nov, (label, "NOV")
        assert round(_cost(handle, title, variant, DEC), 5) == dec, (label, "DEC")


def test_product_cost_source_label_and_priority():
    # il nuovo layer è etichettato 'product-cost' e vince dopo variant_rules, prima di exact-title
    cost, src = R.resolve_with_source(
        "personalized-sterling-silver-signet-ring",
        "Personalized Sterling Silver Signet Ring", order_date=DEC, variant_title="Standard")
    assert cost == 39.00 and src == "product-cost"
    # ma la variant_rule (diamonds) resta prioritaria sul product-cost
    cost2, src2 = R.resolve_with_source(
        "personalized-gold-plated-signet-ring", "Personalized Gold Plated Signet Ring",
        order_date=DEC, variant_title="8 / Engraved + Diamonds")
    assert cost2 == 12.92 and src2 == "variant"


def test_product_cost_variant_selection_white_silver_gold():
    # Fleur-de-Lis Bracelet: {white: 3.26, gold: 3.81, default: 3.81}
    f = lambda v: R.resolve_with_source(None, "Fleur-de-Lis Bracelet",
                                        order_date=DEC, variant_title=v)[0]
    assert f("White Gold Plated") == 3.26        # 'white' presente in variante e entry
    assert f("Yellow Gold Plated") == 3.81       # 'gold' presente
    assert f("Classic") == 3.81                  # nessuna -> default
    # Cable Bracelet: {gold: 3.26, default: 2.56} — 'white' NON è nell'entry.
    g = lambda v: R.resolve_with_source(None, "Cable Bracelet",
                                        order_date=DEC, variant_title=v)[0]
    assert g("Gold") == 3.26
    # "White Gold Plated": 'white' assente nell'entry -> si prosegue a 'gold' (presente) -> 3.26
    assert g("White Gold Plated") == 3.26
    # nessuna chiave variante presente -> default
    assert g("Classic Silver") == 2.56           # 'silver' non è una chiave dell'entry -> default
    # Crucifix Pendant: {white: 2.10, gold: 3.06, default: 3.06} — ordine white prima di gold
    h = lambda v: R.resolve_with_source(None, "Crucifix Pendant",
                                        order_date=DEC, variant_title=v)[0]
    assert h("White Gold Plated") == 2.10        # 'white' viene PRIMA di 'gold' nell'ordine


def test_norm_product_title_necklace_to_pendant_and_preorder():
    # necklace finale -> pendant; (PRE-ORDER) rimosso; apostrofi via; spazi collassati
    assert _norm_product_title("Onyx Crown Necklace (PRE-ORDER)") == "onyx crown pendant"
    assert _norm_product_title("Compass  Necklace") == "compass pendant"
    assert _norm_product_title("Tiger's Eye Signet Ring") == "tigers eye signet ring"
    # "Cuban Chain Necklace" (config) e l'ordine collassano allo stesso valore
    assert _norm_product_title("Cuban Chain Necklace") == "cuban chain pendant"


def test_days_before_december_use_november_chain():
    # Merge incatenato: a novembre i costi di novembre restano (non persi dal 2° overlay).
    # Stone signet: exact-title novembre 3.20 (product_costs dicembre lo porta a 3.02).
    assert round(_cost("carnelian-signet-ring", "Carnelian Signet Ring", "Standard", NOV), 2) == 3.20
    assert round(_cost("carnelian-signet-ring", "Carnelian Signet Ring", "Standard", DEC), 2) == 3.02
    # e un giorno pre-novembre (base) resta sui valori base
    base = R.resolve_with_source(None, "Carnelian Signet Ring", order_date="2026-10-31")[0]
    assert round(base, 2) == 3.00
