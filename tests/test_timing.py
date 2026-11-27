"""
Test deterministici delle sezioni "best vs worst times": net profit medio per weekday
e vendite per ORA (con conversione dei timestamp ordine a Europe/Rome). Nessuna rete.
"""
from src.dashboard.monthly import weekday_net_profit
from src.metrics.sales_timing import (
    remap_hours,
    revenue_by_hour,
    sales_by_hour_by_month,
    tz_shift_hours,
)


# ---- Weekday net profit (media, non somma) ----
def test_weekday_net_profit_averages_per_weekday():
    # 2 lunedì (2026-08-03, 2026-08-10) e 1 martedì (2026-08-04)
    rows = [
        {"day": "2026-08-03", "net_profit_netto": 100.0},   # lunedì
        {"day": "2026-08-10", "net_profit_netto": 300.0},   # lunedì
        {"day": "2026-08-04", "net_profit_netto": 50.0},    # martedì
    ]
    wp = {d["name"]: d for d in weekday_net_profit(rows)}
    # lunedì: media (100+300)/2 = 200, count 2
    assert round(wp["Mon"]["avg"], 2) == 200.0 and wp["Mon"]["count"] == 2
    # martedì: 50, count 1
    assert round(wp["Tue"]["avg"], 2) == 50.0 and wp["Tue"]["count"] == 1
    # giorni senza dati -> avg None, count 0
    assert wp["Sun"]["avg"] is None and wp["Sun"]["count"] == 0
    # 7 giorni sempre presenti, ordinati lun→dom
    names = [d["name"] for d in weekday_net_profit(rows)]
    assert names == ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]


# ---- Sales by hour — conversione a Roma ----
def test_revenue_by_hour_converts_to_rome():
    # created_at in UTC 21:30 = 23:30 a Roma (CEST, +02:00) d'estate -> ora 23
    orders = [
        {"total_price": "100.00", "created_at": "2026-08-19T21:30:00Z"},   # Roma 23
        {"total_price": "50.00", "created_at": "2026-08-19T21:45:00+00:00"},  # Roma 23
        {"total_price": "30.00", "created_at": "2026-08-19T08:00:00+02:00"},  # Roma 08
        {"total_price": "999.00", "cancelled_at": "x",
         "created_at": "2026-08-19T08:00:00+02:00"},                          # cancellato -> escluso
    ]
    by = revenue_by_hour(orders, tz_name="Europe/Rome")
    assert by[23] == {"revenue": 150.0, "orders": 2}
    assert by[8] == {"revenue": 30.0, "orders": 1}
    assert 999.0 not in [v["revenue"] for v in by.values()]


def test_revenue_by_hour_offset_timestamp_maps_to_local_hour():
    # created_at con offset diverso: 2026-08-19T14:30:00-04:00 = 18:30 UTC = 20:30 Roma -> 20
    orders = [{"total_price": "10.00", "created_at": "2026-08-19T14:30:00-04:00"}]
    by = revenue_by_hour(orders, tz_name="Europe/Rome")
    assert by[20] == {"revenue": 10.0, "orders": 1}


def test_tz_shift_from_report_base_dubai_to_rome_dst():
    # Le ore sono SALVATE nel fuso dei report (default Asia/Dubai). Il display "Rome" rimappa
    # Dubai -> Roma (DST-aware): estate Roma(+2)-Dubai(+4) = -2; inverno Roma(+1)-Dubai(+4) = -3.
    assert tz_shift_hours("2026-08", "Europe/Rome") == -2      # base default = REPORT_TZ (Dubai)
    assert tz_shift_hours("2026-01", "Europe/Rome") == -3
    # Dubai -> Dubai = 0 (nessuna rimappatura per il fuso nativo dei dati)
    assert tz_shift_hours("2026-08", "Asia/Dubai") == 0
    # mechanism generico, con base ESPLICITA (indipendente da REPORT_TZ): Roma->Dubai = +2
    assert tz_shift_hours("2026-08", "Asia/Dubai", base_tz_name="Europe/Rome") == 2
    assert tz_shift_hours("2026-01", "Asia/Dubai", base_tz_name="Europe/Rome") == 3


def test_remap_hours_shifts_buckets():
    # bucket SALVATI nel fuso nativo dei report (Dubai); display su Roma (shift -2 d'estate)
    by_hour = {1: {"revenue": 100.0, "orders": 2}, 10: {"revenue": 30.0, "orders": 1}}
    rome = remap_hours(by_hour, "2026-08", "Europe/Rome")   # base default = Dubai
    assert rome[23] == {"revenue": 100.0, "orders": 2}      # 1 - 2 = -1 % 24 = 23
    assert rome[8] == {"revenue": 30.0, "orders": 1}        # 10 - 2 = 8
    # inverno (shift -3): ora 2 -> 23
    rome_w = remap_hours({2: {"revenue": 5.0, "orders": 1}}, "2026-01", "Europe/Rome")
    assert rome_w[23] == {"revenue": 5.0, "orders": 1}
    # Dubai nativo invariato (copia, shift 0)
    dubai = remap_hours(by_hour, "2026-08", "Asia/Dubai")
    assert dubai[1] == {"revenue": 100.0, "orders": 2} and dubai[10]["orders"] == 1


def test_remap_hours_merges_collisions():
    # due ore native che finiscono nella stessa ora target si SOMMANO. Base esplicita per
    # isolare il mechanism: Roma->Dubai +2 -> 22->0, 23->1 (adiacenti, nessuna collisione);
    # usiamo invece un target che collide per verificare la somma.
    by_hour = {22: {"revenue": 10.0, "orders": 1}, 23: {"revenue": 20.0, "orders": 2}}
    out = remap_hours(by_hour, "2026-08", "Asia/Dubai", base_tz_name="Europe/Rome")
    assert out[0]["orders"] == 1 and out[1]["orders"] == 2


def test_sales_by_hour_by_month_groups():
    rows = [
        {"day": "2026-07-31", "hour": 23, "revenue": 100.0, "orders": 1},
        {"day": "2026-08-01", "hour": 23, "revenue": 200.0, "orders": 2},
        {"day": "2026-08-02", "hour": 23, "revenue": 50.0, "orders": 1},
        {"day": "2026-08-02", "hour": 9, "revenue": 40.0, "orders": 1},
    ]
    by = sales_by_hour_by_month(rows)
    assert by["2026-07"][23] == {"revenue": 100.0, "orders": 1}
    assert by["2026-08"][23] == {"revenue": 250.0, "orders": 3}
    assert by["2026-08"][9] == {"revenue": 40.0, "orders": 1}
