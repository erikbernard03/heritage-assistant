"""
COGS DATATO (fatture HyperSKU M26–M29, in vigore dal 2026-11-01).
Stesso prodotto: valore VECCHIO il 2026-10-31, valore NUOVO il 2026-11-01. Nessuna rete.
"""
from src.config_loader import CogsResolver

R = CogsResolver()
OLD = "2026-10-31"
NEW = "2026-11-01"

# (handle, title, old, new)
CASES = [
    # OLD = valore BASE M23 (pre-2026-11-01); NEW = overlay M26–M29 (dal 2026-11-01)
    ("personalized-gold-plated-signet-ring", "Personalized Gold Plated Signet Ring", 11.20, 11.46),
    ("personalized-white-gold-plated-signet-ring", "Personalized White Gold Plated Signet Ring", 11.20, 11.46),
    ("personalized-silver-plated-signet-ring", "Personalized Silver Plated Signet Ring", 11.20, 11.46),
    ("personalized-sterling-silver-signet-ring", "Personalized Sterling Silver Signet Ring", 47.90, 45.51),
    ("personalized-gold-plated-square-signet-ring", "Personalized Gold Plated Square Signet Ring", 7.75, 7.93),
    ("personalized-white-gold-plated-square-signet-ring", "Personalized White Gold Plated Square Signet Ring", 7.75, 7.93),
    ("personalized-wooden-ring-box", "Personalized Wooden Ring Box", 2.76, 2.82),
    (None, "Matte Dark Brown Jewelry Organizer", 3.0, 2.82),
    ("personalized-coat-of-arms-bracelet", "Personalized Coat of Arms Bracelet", 7.75, 8.47),
    ("personalized-coat-of-arms-necklace", "Personalized Coat of Arms Necklace", 7.75, 8.47),
    (None, "Personalized Cufflinks", 13.78, 14.11),
    ("carnelian-signet-ring", "Carnelian Signet Ring", 3.0, 3.20),
    ("cross-texture-ring", "Cross Texture Ring", 3.0, 3.53),
    ("cable-bracelet", "Cable Bracelet", 3.0, 2.58),
    ("ring-size-adjuster-kit", "Ring Size Adjuster Kit", 1.72, 1.72),
]


def test_old_value_on_2026_10_31_new_value_on_2026_11_01():
    for handle, title, old, new in CASES:
        assert round(R.cogs_for_handle(handle, title, order_date=OLD), 2) == round(old, 2), (handle, title, "OLD")
        assert round(R.cogs_for_handle(handle, title, order_date=NEW), 2) == round(new, 2), (handle, title, "NEW")


def test_no_date_resolves_to_base_current_values():
    # senza data = valori BASE (= pre-2026-11-01), identici a oggi
    assert R.cogs_for_handle("personalized-gold-plated-signet-ring",
                             "Personalized Gold Plated Signet Ring") == 11.20
    assert R.cogs_for_handle(None, "Square Signet Ring") == 7.75


def test_black_onyx_wins_over_generic_signet_families():
    # deve risolvere al valore del Black Onyx (3.20 dal 2026-11-01), MAI alle famiglie signet
    cost, source = R.resolve_with_source("black-onyx-signet-ring", "Black Onyx Signet Ring", order_date=NEW)
    assert cost == 3.20 and source in ("exact-title", "handle")
    assert cost != 11.46 and cost != 7.93
    # anche solo per titolo
    cost2, source2 = R.resolve_with_source(None, "Black Onyx Signet Ring", order_date=NEW)
    assert cost2 == 3.20 and source2 == "exact-title"


def test_fleur_de_lis_bracelet_does_not_catch_preorder_or_signet():
    # la regola Fleur-de-Lis Bracelet (2.58) NON deve toccare il Tile Bracelet (PRE-ORDER) né il signet
    assert R.cogs_for_handle("fleur-de-lis-bracelet-1", "Fleur-de-Lis Bracelet", order_date=NEW) == 2.58
    # Tile bracelet (con e senza PRE-ORDER) = 7.76457 (exact-title), NON 2.58
    for t in ("Fleur-de-Lis Tile Bracelet (PRE-ORDER)", "Fleur-de-Lis Tile Bracelet"):
        tile, src = R.resolve_with_source(None, t, order_date=NEW)
        assert tile == 7.76457 and src == "exact-title"
    # Fleur-de-Lis signet (con e senza PRE-ORDER) = 3.44, NON 2.58
    for t in ("Fleur-de-Lis Signet Ring (PRE-ORDER)", "Fleur-de-Lis Signet Ring"):
        sig, src2 = R.resolve_with_source(None, t, order_date=NEW)
        assert sig == 3.44 and src2 == "exact-title"


def test_variant_diamonds_rule_wins_over_product_title_signet():
    # Variante "Engraved + Diamonds" su un signet = 12.92, vince sulla regola del titolo-prodotto.
    cost, source = R.resolve_with_source(
        "personalized-gold-plated-signet-ring", "Personalized Gold Plated Signet Ring",
        order_date=NEW, variant_title="4.5 / Engraved + Diamonds")
    assert cost == 12.92 and source == "variant"
    # senza la variante Diamonds -> torna al prezzo del titolo-prodotto (11.46)
    cost2, _ = R.resolve_with_source(
        "personalized-gold-plated-signet-ring", "Personalized Gold Plated Signet Ring",
        order_date=NEW, variant_title="4.5 / Engraved")
    assert cost2 == 11.46
    # case-insensitive e su altri signet
    cost3, src3 = R.resolve_with_source(
        None, "Personalized White Gold Plated Signet Ring",
        order_date=NEW, variant_title="7 / engraved + DIAMONDS")
    assert cost3 == 12.92 and src3 == "variant"
    # la regola variante NON si applica prima del 2026-11-01 (resta il valore base)
    old, _ = R.resolve_with_source(
        "personalized-gold-plated-signet-ring", "Personalized Gold Plated Signet Ring",
        order_date=OLD, variant_title="4.5 / Engraved + Diamonds")
    assert old == 11.20


def test_new_handles_from_point_3():
    assert R.cogs_for_handle("turquoise-blue-signet-ring", None, order_date=NEW) == 3.20
    assert R.cogs_for_handle("black-stone-square-signet-ring", None, order_date=NEW) == 3.20
    assert R.cogs_for_handle("oval-carnelian-pinky-ring", None, order_date=NEW) == 3.17
    assert R.cogs_for_handle("tiger-s-eye-signet-ring-copy", None, order_date=NEW) == 3.20
    # bead/pearl/edge bracelets: costi dal file 27/11/2026
    assert R.cogs_for_handle("black-onyx-bead-bracelet", None, order_date=NEW) == 3.17
    assert R.cogs_for_handle("white-edge-bracelet", None, order_date=NEW) == 2.15
    # carnelian bead bracelet non nel file -> resta $3 (base)
    assert R.cogs_for_handle("carnelian-bead-bracelet", None, order_date=NEW) == 3.00
    # Malachite via exact-title (handle malachite-signet-ring)
    assert R.cogs_for_handle("malachite-signet-ring", "Malachite Signet Ring", order_date=NEW) == 3.20


def test_preorder_entries_new_costs_on_new_date():
    # ex PRE-ORDER: costi reali dal 2026-11-01, con e senza suffisso
    assert R.cogs_for_handle(None, "Compass Necklace (PRE-ORDER)", order_date=NEW) == 2.90
    assert R.cogs_for_handle(None, "Compass Necklace", order_date=NEW) == 2.90
    assert R.cogs_for_handle(None, "Anchor Signet Ring (PRE-ORDER)", order_date=NEW) == 3.44
    assert R.cogs_for_handle(None, "Navy Leather Cuff", order_date=NEW) == 3.40659
    # Rope Bracelet (PRE-ORDER) non nel file -> resta 3.00 (base)
    assert R.cogs_for_handle(None, "Rope Bracelet (PRE-ORDER)", order_date=NEW) == 3.00
    # prima del 2026-11-01 i PRE-ORDER restano ai valori base
    assert R.cogs_for_handle(None, "Compass Necklace (PRE-ORDER)", order_date=OLD) == 3.50


def test_onyx_crown_necklace_by_variant():
    wg, s1 = R.resolve_with_source(None, "Onyx Crown Necklace", order_date=NEW, variant_title="White Gold")
    yg, s2 = R.resolve_with_source(None, "Onyx Crown Necklace", order_date=NEW, variant_title="Yellow Gold")
    assert (wg, s1) == (1.70841, "variant") and (yg, s2) == (2.73141, "variant")


def test_every_product_in_cost_file_resolves_to_file_value():
    file_costs = {
        "Personalized Gold Plated Signet Ring": 11.46, "Personalized Wooden Ring Box": 2.82,
        "Personalized White Gold Plated Signet Ring": 11.46, "Gold Cuban Bracelet": 1.65,
        "Gold Rope Bracelet": 1.54, "Personalized Sterling Silver Signet Ring": 45.51,
        "Black Onyx Signet Ring": 3.2, "Ring Size Adjuster Kit": 1.72,
        "Personalized Coat of Arms Necklace": 8.47, "Carnelian Signet Ring": 3.2,
        "Lapis Lazuli Signet Ring": 3.2, "Personalized Coat of Arms Bracelet": 8.47,
        "Fleur-de-Lis Bracelet": 2.58, "Tiger\u2019s Eye Signet Ring": 3.2,
        "Black Stone Square Signet Ring": 3.2, "Malachite Signet Ring": 3.2,
        "Green Stone Signet Ring": 3.2, "Turquoise Blue Signet Ring": 3.2, "Cable Bracelet": 2.58,
        "Tiger\u2019s Eye Square Signet Ring": 3.2, "Silver Rope Bracelet": 0.99,
        "Oval Carnelian Pinky Ring": 3.17, "Silver Cuban Bracelet": 1.1,
        '"FAITH" Black Onyx Pearls': 3.17, "Personalized Cufflinks": 14.11,
        "Black Onyx Bead Bracelet": 3.17, "Diamond Inset Ring": 3.45,
        '"FAITH" Tiger Eye Pearls': 3.17, "Tiger Eye Bead Bracelet": 3.17,
        "Personalized Gold Plated Square Signet Ring": 7.93,
        "Personalized White Gold Plated Square Signet Ring": 7.93,
        "Minimal Oval Signet Ring": 3.53, "Cross Texture Ring": 3.53, "White Edge Bracelet": 2.15,
        "Oval Onyx Pinky Ring": 3.17, "Marble Bead Bracelet": 2.58, "Compass Necklace": 2.9,
        "Turquoise Bead Bracelet": 1.09461, "Fleur-de-Lis Signet Ring": 3.44,
        "Black Shackle Bracelet": 2.38359, "Tutto Passa Signet Ring": 3.44,
        "Blue Edge Bracelet": 2.1483, "Black Cord Cuff": 2.43474,
        "Hammered Cross Necklace": 2.89509, "Fleur-de-Lis Tile Bracelet": 7.76457,
        "Anchor Signet Ring": 3.44, "Gold Hook Bracelet": 2.53704,
        "Navy Mariner Bracelet": 2.59842, "Regatta Bracelet": 2.43474,
        "Navy Leather Cuff": 3.40659, "Onyx Crown Necklace White Gold": 1.70841,
        "Turquoise Signet Necklace White Gold": 2.43474, "Dolce Vita Signet Ring": 3.44,
        "Onyx Crown Necklace Yellow Gold": 2.73141, "Turquoise Signet Necklace Yellow Gold": 2.43474,
    }
    for title, cost in file_costs.items():
        assert R.cogs_for_handle(None, title, order_date=NEW) == cost, title
