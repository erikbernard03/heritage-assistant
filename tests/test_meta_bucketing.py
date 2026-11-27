"""
Test deterministici del re-bucketing ORARIO Meta (fuso account -> giorni Europe/Rome).
Nessuna rete: si testano le funzioni pure di src/metrics/meta.py.

Scenario chiave: l'ad account è in Asia/Dubai (UTC+4, no DST). I report usano i giorni
di Europe/Rome (CEST=UTC+2 d'estate, CET=UTC+1 d'inverno). Un acquisto a mezzanotte-1
di Roma (es. 23:30 del giorno X) cade nell'ora successiva di Dubai e va comunque
attribuito al giorno X di Roma.
"""
from src.metrics.meta import (
    HOURLY_BREAKDOWN,
    compute_meta_metrics,
    rebucket_hourly_to_daily_rows,
    rome_day_for_hour,
)


def _hrow(date_start, hour, *, cid="c1", name="Prospecting", spend="0",
          impressions="0", clicks="0", orders=0, revenue=0.0):
    """Costruisce una riga oraria Meta (breakdown nel fuso account)."""
    return {
        "date_start": date_start,
        HOURLY_BREAKDOWN: f"{hour:02d}:00:00 - {hour:02d}:59:59",
        "campaign_id": cid,
        "campaign_name": name,
        "spend": spend,
        "impressions": impressions,
        "clicks": clicks,
        "actions": [{"action_type": "purchase", "value": orders}],
        "action_values": [{"action_type": "purchase", "value": revenue}],
    }


# --------------------------------------------------------------------------- #
# rome_day_for_hour — conversione istante (fuso account) -> giorno Roma
# --------------------------------------------------------------------------- #
def test_rome_day_23h30_rome_purchase_lands_in_correct_rome_day_summer():
    """
    Acquisto alle 23:30 di Roma dell'11 agosto = 01:30 di Dubai del 12 agosto
    (Dubai è 2h avanti a Roma d'estate). Meta lo bucketizza come Dubai 12/08 ora 01;
    ri-bucketato deve tornare al giorno di Roma 2026-08-11.
    """
    assert rome_day_for_hour("2026-08-12", "01:00:00 - 01:59:59",
                             "Asia/Dubai", "Europe/Rome") == "2026-08-11"


def test_rome_day_same_day_when_hour_is_later():
    # Dubai 12/08 03:00 -> Rome 12/08 01:00 -> stesso giorno di Roma
    assert rome_day_for_hour("2026-08-12", "03:00:00 - 03:59:59",
                             "Asia/Dubai", "Europe/Rome") == "2026-08-12"


def test_rome_day_winter_dst_offset_three_hours():
    """
    D'inverno Roma è UTC+1: Dubai è 3h avanti. Un acquisto 23:30 Roma del 15/01 =
    02:30 Dubai del 16/01; ri-bucketato deve tornare a Roma 2026-01-15.
    """
    assert rome_day_for_hour("2026-01-16", "02:00:00 - 02:59:59",
                             "Asia/Dubai", "Europe/Rome") == "2026-01-15"


def test_rome_day_reads_account_tz_dynamically_utc():
    # account già in UTC: nessuno shift di giorno per ore centrali
    assert rome_day_for_hour("2026-08-12", "12:00:00 - 12:59:59",
                             "UTC", "Europe/Rome") == "2026-08-12"


# --------------------------------------------------------------------------- #
# rebucket_hourly_to_daily_rows — aggregazione in giorni di Roma
# --------------------------------------------------------------------------- #
def test_rebucket_splits_hours_into_correct_rome_days():
    rows = [
        # Dubai 12/08 ora 01 -> Rome 11/08 23:00 -> giorno Roma 08-11
        _hrow("2026-08-12", 1, spend="5", impressions="50", clicks="3",
              orders=1, revenue=130.0),
        # Dubai 12/08 ora 03 -> Rome 12/08 01:00 -> giorno Roma 08-12
        _hrow("2026-08-12", 3, spend="7", impressions="70", clicks="4",
              orders=2, revenue=260.0),
    ]
    by_day = rebucket_hourly_to_daily_rows(rows, "Asia/Dubai", "Europe/Rome")

    assert set(by_day.keys()) == {"2026-08-11", "2026-08-12"}
    r11 = by_day["2026-08-11"][0]
    assert r11["spend"] == 5.0 and r11["impressions"] == 50 and r11["clicks"] == 3
    assert r11["actions"][0]["value"] == 1 and r11["action_values"][0]["value"] == 130.0
    r12 = by_day["2026-08-12"][0]
    assert r12["spend"] == 7.0 and r12["action_values"][0]["value"] == 260.0


def test_rebucket_sums_multiple_hours_same_rome_day():
    # due ore Dubai che cadono entrambe nel giorno di Roma 08-12
    rows = [
        _hrow("2026-08-12", 3, spend="2", orders=1, revenue=100.0),   # Rome 01:00 08-12
        _hrow("2026-08-12", 14, spend="8", orders=3, revenue=300.0),  # Rome 12:00 08-12
    ]
    by_day = rebucket_hourly_to_daily_rows(rows, "Asia/Dubai", "Europe/Rome")
    assert list(by_day.keys()) == ["2026-08-12"]
    row = by_day["2026-08-12"][0]
    assert row["spend"] == 10.0
    assert row["actions"][0]["value"] == 4          # 1 + 3
    assert row["action_values"][0]["value"] == 400.0


def test_rebucket_keeps_campaigns_separate():
    rows = [
        _hrow("2026-08-12", 14, cid="c1", name="Prospecting", spend="8", orders=2, revenue=200.0),
        _hrow("2026-08-12", 14, cid="c2", name="Retargeting", spend="4", orders=1, revenue=90.0),
    ]
    by_day = rebucket_hourly_to_daily_rows(rows, "Asia/Dubai", "Europe/Rome")
    day = by_day["2026-08-12"]
    assert len(day) == 2
    by_id = {r["campaign_id"]: r for r in day}
    assert by_id["c1"]["spend"] == 8.0 and by_id["c2"]["spend"] == 4.0


# --------------------------------------------------------------------------- #
# end-to-end: rebucket -> compute_meta_metrics (stesso calcolo di sempre)
# --------------------------------------------------------------------------- #
def test_rebucketed_rows_feed_compute_meta_metrics():
    rows = [
        _hrow("2026-08-12", 1, spend="5", clicks="3", orders=1, revenue=130.0),   # Rome 08-11
        _hrow("2026-08-12", 3, spend="7", clicks="4", orders=2, revenue=260.0),   # Rome 08-12
    ]
    by_day = rebucket_hourly_to_daily_rows(rows, "Asia/Dubai", "Europe/Rome")

    m11 = compute_meta_metrics("2026-08-11", by_day["2026-08-11"], account_currency="USD")
    assert m11.spend == 5.0 and m11.revenue == 130.0 and m11.orders == 1
    assert round(m11.roas, 4) == 26.0 and round(m11.cpa, 2) == 5.0

    m12 = compute_meta_metrics("2026-08-12", by_day["2026-08-12"], account_currency="USD")
    assert m12.spend == 7.0 and m12.orders == 2 and round(m12.cpa, 2) == 3.5


def test_rebucketed_rows_apply_fx_once_for_eur_account():
    from config import settings

    rows = [_hrow("2026-08-12", 14, spend="10", orders=1, revenue=100.0)]  # Rome 08-12
    by_day = rebucket_hourly_to_daily_rows(rows, "Asia/Dubai", "Europe/Rome")
    m = compute_meta_metrics("2026-08-12", by_day["2026-08-12"], account_currency="EUR")
    # fx applicato UNA sola volta in compute_meta_metrics
    assert round(m.spend, 4) == round(10.0 * settings.EUR_TO_USD, 4)
    assert round(m.revenue, 4) == round(100.0 * settings.EUR_TO_USD, 4)


# --------------------------------------------------------------------------- #
# refresh_meta_range — ri-bucketing storico (bulk) con upsert per giorno
# --------------------------------------------------------------------------- #
class _FakeMeta:
    """
    Connettore Meta fittizio. `account_tz` configurabile:
    - == REPORT_TZ (Asia/Dubai): percorso ALLINEATO -> pull GIORNALIERA (daily_by_day).
    - != REPORT_TZ: percorso ORARIO -> pull oraria bulk (hourly).
    """
    HOURLY_BREAKDOWN = HOURLY_BREAKDOWN

    def __init__(self, hourly=None, account_tz="Asia/Dubai", daily_by_day=None):
        self._hourly = hourly or []
        self._account_tz = account_tz
        self._daily_by_day = daily_by_day or {}
        self.hourly_calls = []
        self.daily_calls = []

    def get_account_currency(self):
        return "USD"

    def get_account_timezone_name(self):
        return self._account_tz

    def get_hourly_campaign_insights(self, since, until):
        self.hourly_calls.append((since, until))
        return self._hourly

    def get_daily_campaign_insights(self, day):
        self.daily_calls.append(day)
        return self._daily_by_day.get(day, [])


class _CaptureStore:
    def __init__(self):
        self.daily = {}
        self.camps = {}

    def upsert_meta_daily(self, computed):
        self.daily[computed.day] = computed

    def upsert_meta_campaigns(self, computed):
        self.camps[computed.day] = list(computed.campaigns)


def _drow(cid="c1", name="Prospecting", spend="0", impressions="0", clicks="0",
          orders=0, revenue=0.0):
    """Riga GIORNALIERA Meta (già per-giorno nel fuso account)."""
    return {
        "campaign_id": cid, "campaign_name": name, "spend": spend,
        "impressions": impressions, "clicks": clicks,
        "actions": [{"action_type": "purchase", "value": orders}],
        "action_values": [{"action_type": "purchase", "value": revenue}],
    }


def test_refresh_meta_range_aligned_uses_daily_1to1_no_hourly(monkeypatch):
    # account tz == REPORT_TZ (Asia/Dubai): i giorni Meta mappano 1:1, pull GIORNALIERA,
    # NESSUNA pull oraria, NESSUN re-bucketing.
    monkeypatch.setattr("config.settings.META_ACCESS_TOKEN", "x")
    monkeypatch.setattr("config.settings.META_AD_ACCOUNT_ID", "act_123")
    from src.report import refresh_meta_range

    daily = {
        "2026-08-11": [_drow(spend="5", clicks="3", orders=1, revenue=130.0)],
        "2026-08-12": [_drow(spend="7", clicks="4", orders=2, revenue=260.0)],
    }
    meta = _FakeMeta(account_tz="Asia/Dubai", daily_by_day=daily)
    store = _CaptureStore()
    result = refresh_meta_range("2026-08-11", "2026-08-12", meta=meta, store=store)

    # ALLINEATO: nessuna pull oraria; una pull giornaliera per ciascun giorno dell'intervallo
    assert meta.hourly_calls == []
    assert meta.daily_calls == ["2026-08-11", "2026-08-12"]
    assert store.daily["2026-08-11"].spend == 5.0 and store.daily["2026-08-11"].orders == 1
    assert store.daily["2026-08-12"].spend == 7.0 and store.daily["2026-08-12"].orders == 2
    modes = {day: mode for (day, spend, orders, mode) in result}
    assert modes == {"2026-08-11": "daily 1:1", "2026-08-12": "daily 1:1"}


def test_refresh_meta_range_aligned_day_with_no_data_writes_zero_row(monkeypatch):
    monkeypatch.setattr("config.settings.META_ACCESS_TOKEN", "x")
    monkeypatch.setattr("config.settings.META_AD_ACCOUNT_ID", "act_123")
    from src.report import refresh_meta_range

    # dati solo per 08-12: il 08-11 (nessuna riga giornaliera) deve essere scritto a zero.
    daily = {"2026-08-12": [_drow(spend="7", orders=2, revenue=260.0)]}
    store = _CaptureStore()
    meta = _FakeMeta(account_tz="Asia/Dubai", daily_by_day=daily)
    refresh_meta_range("2026-08-11", "2026-08-12", meta=meta, store=store)
    assert store.daily["2026-08-11"].spend == 0.0 and store.daily["2026-08-11"].orders == 0
    assert store.daily["2026-08-12"].spend == 7.0


def test_refresh_meta_range_unaligned_rebuckets_hourly(monkeypatch):
    # account tz != REPORT_TZ (es. account UTC, report Dubai): resta il percorso ORARIO→report-tz.
    monkeypatch.setattr("config.settings.META_ACCESS_TOKEN", "x")
    monkeypatch.setattr("config.settings.META_AD_ACCOUNT_ID", "act_123")
    from src.report import refresh_meta_range

    # account UTC: Dubai = UTC+4. Un acquisto UTC 12/08 ora 21 -> Dubai 13/08 01:00 -> giorno 08-13.
    hourly = [
        _hrow("2026-08-12", 21, spend="5", clicks="3", orders=1, revenue=130.0),   # -> 08-13
        _hrow("2026-08-12", 10, spend="7", clicks="4", orders=2, revenue=260.0),   # UTC10->Dubai14 08-12
    ]
    meta = _FakeMeta(hourly=hourly, account_tz="UTC")
    store = _CaptureStore()
    result = refresh_meta_range("2026-08-12", "2026-08-13", meta=meta, store=store)

    # NON allineato: pull oraria bulk (±1 giorno account), nessuna pull giornaliera
    assert meta.hourly_calls == [("2026-08-11", "2026-08-14")]
    assert meta.daily_calls == []
    assert store.daily["2026-08-12"].spend == 7.0 and store.daily["2026-08-12"].orders == 2
    assert store.daily["2026-08-13"].spend == 5.0 and store.daily["2026-08-13"].orders == 1
    modes = {day: mode for (day, spend, orders, mode) in result}
    assert modes == {"2026-08-12": "hourly→report-tz", "2026-08-13": "hourly→report-tz"}


class _StoredCaptureStore(_CaptureStore):
    """Store con valori meta_daily già memorizzati (per la regola non-zero)."""
    def __init__(self, stored):
        super().__init__()
        self._stored = stored

    def get_meta_daily_for_day(self, day):
        return self._stored.get(day)


def test_refresh_meta_range_never_overwrites_nonzero_with_zero(monkeypatch):
    # Ad account cambiato: l'account attuale non ha dati per i giorni vecchi -> 0.
    # Un valore memorizzato NON-ZERO va TENUTO; un giorno memorizzato a 0 si può scrivere.
    monkeypatch.setattr("config.settings.META_ACCESS_TOKEN", "x")
    monkeypatch.setattr("config.settings.META_AD_ACCOUNT_ID", "act_123")
    from src.report import refresh_meta_range

    store = _StoredCaptureStore({"2026-03-01": {"spend": 812.5, "orders": 9},
                                 "2026-03-02": {"spend": 0, "orders": 0}})
    meta = _FakeMeta(account_tz="Asia/Dubai", daily_by_day={})
    result = refresh_meta_range("2026-03-01", "2026-03-02", meta=meta, store=store)
    assert "2026-03-01" not in store.daily          # non sovrascritto
    assert store.daily["2026-03-02"].spend == 0.0   # 0 su 0: ok
    modes = {d: m for (d, s, o, m) in result}
    assert modes["2026-03-01"] == "kept (non-zero stored)"


class _PartialHourlyMeta(_FakeMeta):
    """Orario incompleto (Meta su date vecchie) + totale giornaliero completo."""
    def __init__(self, hourly, daily_by_day, account_tz="Europe/Rome"):
        super().__init__(hourly=hourly, account_tz=account_tz, daily_by_day=daily_by_day)

    def get_campaign_insights(self, since, until, time_increment=1):
        return [r for d, rows in self._daily_by_day.items() if since <= d <= until for r in rows]


def test_refresh_meta_range_incomplete_hourly_falls_back_to_daily(monkeypatch):
    monkeypatch.setattr("config.settings.META_ACCESS_TOKEN", "x")
    monkeypatch.setattr("config.settings.META_AD_ACCOUNT_ID", "act_123")
    from src.report import refresh_meta_range

    hourly = [_hrow("2025-09-10", 12, spend="5", orders=0, revenue=0.0)]   # solo $5 orari
    daily = {"2025-09-10": [_drow(spend="300", orders=4, revenue=500.0)],
             "2025-09-11": [_drow(spend="250", orders=3, revenue=400.0)]}
    meta = _PartialHourlyMeta(hourly, daily)
    store = _CaptureStore()
    result = refresh_meta_range("2025-09-10", "2025-09-11", meta=meta, store=store)
    assert store.daily["2025-09-10"].spend == 300.0
    assert store.daily["2025-09-11"].spend == 250.0
    assert {m for (_, _, _, m) in result} == {"daily (account tz)"}


def test_refresh_meta_range_complete_hourly_kept(monkeypatch):
    monkeypatch.setattr("config.settings.META_ACCESS_TOKEN", "x")
    monkeypatch.setattr("config.settings.META_AD_ACCOUNT_ID", "act_123")
    from src.report import refresh_meta_range

    hourly = [_hrow("2025-09-10", 12, spend="300", orders=4, revenue=500.0)]
    daily = {"2025-09-10": [_drow(spend="300", orders=4, revenue=500.0)]}
    meta = _PartialHourlyMeta(hourly, daily, account_tz="UTC")
    store = _CaptureStore()
    result = refresh_meta_range("2025-09-10", "2025-09-10", meta=meta, store=store)
    assert {m for (_, _, _, m) in result} == {"hourly→report-tz"}
