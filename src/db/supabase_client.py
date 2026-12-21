"""
Wrapper Supabase per persistere ordini, line items e metriche giornaliere.

Tutti i valori monetari sono in USD. Le scritture usano upsert idempotente
(richiamabili più volte sullo stesso giorno senza duplicare).
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Optional

from config import settings
from src.metrics.profit import DailyMetrics


class SupabaseStore:
    def __init__(self, url: Optional[str] = None, key: Optional[str] = None):
        self.url = url or settings.SUPABASE_URL
        self.key = key or settings.SUPABASE_KEY
        if not (self.url and self.key):
            raise RuntimeError("SUPABASE_URL / SUPABASE_KEY non configurati (.env).")
        # import lazy: evita di richiedere il pacchetto se Supabase non si usa
        from supabase import create_client

        # auto_refresh_token=False evita il thread di refresh in background (NON-daemon)
        # che terrebbe vivo il processo del cron dopo il lavoro; timeouts bounded sulle
        # chiamate REST per non restare appesi.
        client_kwargs = {}
        try:
            from supabase import ClientOptions

            client_kwargs["options"] = ClientOptions(
                auto_refresh_token=False,
                persist_session=False,
                postgrest_client_timeout=30,
                storage_client_timeout=30,
            )
        except Exception:  # noqa: BLE001 — se ClientOptions non disponibile, fallback
            pass
        self.client = create_client(self.url, self.key, **client_kwargs)

    # ----------------------------------------------------------------- orders
    def upsert_orders(self, orders: list[dict], handle_map: dict[int, str]) -> int:
        """Upsert degli ordini Shopify nella tabella `orders`."""
        rows = []
        for o in orders:
            line_items = o.get("line_items", [])
            rows.append(
                {
                    "id": int(o["id"]),
                    "order_number": str(o.get("order_number") or o.get("name") or ""),
                    "created_at": o.get("created_at"),
                    "processed_at": o.get("processed_at"),
                    "cancelled_at": o.get("cancelled_at"),
                    "financial_status": o.get("financial_status"),
                    "fulfillment_status": o.get("fulfillment_status"),
                    "currency": o.get("currency"),
                    "total_price": _num(o.get("total_price")),
                    "subtotal_price": _num(o.get("subtotal_price")),
                    "total_tax": _num(o.get("total_tax")),
                    "total_shipping": _shipping(o),
                    "num_line_items": len(line_items),
                    "day_rome": o.get("_day_rome"),
                    "raw": o,
                }
            )
        if not rows:
            return 0
        self.client.table("orders").upsert(rows).execute()
        return len(rows)

    # ------------------------------------------------------------- line items
    def upsert_line_items(self, metrics: DailyMetrics) -> int:
        """Upsert dei line items con il COGS applicato (da DailyMetrics)."""
        rows = []
        for li in metrics.line_items:
            if li.line_item_id is None:
                continue
            rows.append(
                {
                    "id": int(li.line_item_id),
                    "order_id": li.order_id,
                    "product_id": li.product_id,
                    "handle": li.handle,
                    "title": li.title,
                    "sku": li.sku,
                    "quantity": li.quantity,
                    "unit_cogs": round(li.unit_cogs, 2),
                    "line_cogs": round(li.line_cogs, 2),
                }
            )
        if not rows:
            return 0
        self.client.table("line_items").upsert(rows).execute()
        return len(rows)

    # ---------------------------------------------------------- daily metrics
    def upsert_daily_metrics(self, metrics: DailyMetrics) -> None:
        """Upsert della riga giornaliera (chiave = day)."""
        self.client.table("daily_metrics").upsert(metrics.as_db_row()).execute()

    def update_daily_metrics_ads_profit(self, day: str, ads_spend: float,
                                        net_profit_operativo: float,
                                        net_profit_netto: float) -> None:
        """Aggiorna SOLO ads_spend + net profit della riga daily_metrics del giorno (dopo un
        refresh Meta/Google: revenue/COGS/spedizione/fee/costi fissi restano invariati)."""
        self.client.table("daily_metrics").update({
            "ads_spend": round(float(ads_spend), 2),
            "net_profit_operativo": round(float(net_profit_operativo), 2),
            "net_profit_netto": round(float(net_profit_netto), 2),
        }).eq("day", day).execute()

    # -------------------------------------------------- product units (Fase 5)
    def upsert_product_units(self, day: str, units_by_key: dict[str, int],
                             store: str = "com") -> int:
        """
        Riscrive le unità vendute per prodotto del giorno `day` per lo `store`. DELETE-then-INSERT
        per (day, store) perché l'insieme dei bucket (product_key) può CAMBIARE tra run.
        units_by_key: {bucket: units} (bucket = chiave famiglia o titolo prodotto).
        """
        (self.client.table("product_units_daily").delete()
         .eq("day", day).eq("store", store).execute())
        rows = [
            {"day": day, "store": store, "product_key": key, "units": int(units)}
            for key, units in (units_by_key or {}).items()
            if int(units) != 0
        ]
        if not rows:
            return 0
        self.client.table("product_units_daily").insert(rows).execute()
        return len(rows)

    # ----------------------------------------------- sales by country (Fase 6)
    def upsert_sales_by_country(self, day: str, by_country: dict[str, dict],
                                store: str = "com") -> int:
        """
        Riscrive le vendite per paese del giorno `day` per lo `store` (DELETE-then-INSERT per
        (day, store)). by_country: {country: {revenue, orders}}.
        """
        (self.client.table("sales_by_country_daily").delete()
         .eq("day", day).eq("store", store).execute())
        rows = [
            {"day": day, "store": store, "country": c,
             "revenue": round(float(v.get("revenue") or 0), 2),
             "orders": int(v.get("orders") or 0)}
            for c, v in (by_country or {}).items()
            if int(v.get("orders") or 0) != 0
        ]
        if not rows:
            return 0
        self.client.table("sales_by_country_daily").insert(rows).execute()
        return len(rows)

    # ----------------------------------------------------- Stripe (Fase 8)
    def upsert_stripe_daily(self, day: str, agg: dict) -> None:
        """Upsert dell'aggregato Stripe del giorno (chiave = day)."""
        self.client.table("stripe_daily").upsert({
            "day": day,
            "gross_amount": round(float(agg.get("gross") or 0), 2),
            "fee_amount": round(float(agg.get("fee") or 0), 2),
            "net_amount": round(float(agg.get("net") or 0), 2),
            "charge_count": int(agg.get("charge_count") or 0),
            "refund_amount": round(float(agg.get("refund_amount") or 0), 2),
            "refund_count": int(agg.get("refund_count") or 0),
        }).execute()

    def upsert_stripe_payouts(self, payouts: list[dict]) -> int:
        """Upsert dei payout (chiave = id)."""
        rows = [{
            "id": p["id"], "arrival_date": p.get("arrival_date"),
            "amount": round(float(p.get("amount") or 0), 2),
            "status": p.get("status"), "created": p.get("created"),
        } for p in (payouts or []) if p.get("id")]
        if not rows:
            return 0
        self.client.table("stripe_payouts").upsert(rows).execute()
        return len(rows)

    def upsert_stripe_disputes(self, disputes: list[dict]) -> int:
        """Upsert delle dispute (chiave = id)."""
        rows = [{
            "id": d["id"], "amount": round(float(d.get("amount") or 0), 2),
            "status": d.get("status"), "reason": d.get("reason"),
            "created": d.get("created"), "evidence_due": d.get("evidence_due"),
        } for d in (disputes or []) if d.get("id")]
        if not rows:
            return 0
        self.client.table("stripe_disputes").upsert(rows).execute()
        return len(rows)

    def get_stripe_payouts(self, limit: int = 400) -> list[dict]:
        """Tutti i payout (più recenti per arrival_date)."""
        res = (self.client.table("stripe_payouts").select("*")
               .order("arrival_date", desc=True).limit(limit).execute())
        return res.data or []

    def get_stripe_disputes(self, limit: int = 400) -> list[dict]:
        """Tutte le dispute (più recenti per created)."""
        res = (self.client.table("stripe_disputes").select("*")
               .order("created", desc=True).limit(limit).execute())
        return res.data or []

    def upsert_store_daily(self, day: str, store: str, metrics) -> None:
        """
        Totali giornalieri PER STORE (separabilità + tabella 'Per store' della dashboard).
        `metrics` è un DailyMetrics del singolo store. Chiave = (day, store).
        """
        self.client.table("store_daily").upsert({
            "day": day,
            "store": store,
            "revenue": round(float(metrics.revenue), 2),
            "orders": int(metrics.num_orders),
            "cogs_total": round(float(metrics.cogs_total), 2),
            "shipping_total": round(float(metrics.shipping_total), 2),
            "payment_fees": round(float(metrics.payment_fees), 2),
            "ads_spend": round(float(metrics.ads_spend), 2),
            "net_profit_operativo": round(float(metrics.net_profit_operativo), 2),
            # Tasse incassate (ESCLUSE da revenue) per mese/store — serve alla riconciliazione
            # Stripe sui mesi vecchi. current_total_tax netto, in USD (migration 019).
            "tax_total": round(float(getattr(metrics, "tax_collected", 0.0) or 0.0), 2),
            **({"store_sessions": int(metrics.store_sessions)}
               if metrics.store_sessions is not None else {}),
        }).execute()

    def update_store_daily_ads_profit(self, day: str, store: str, ads_spend: float,
                                      net_profit_operativo: float) -> None:
        """Aggiorna SOLO ads_spend + net_profit_operativo della riga store_daily (day, store)
        dopo un refresh Meta/Google (store_daily non tiene i costi fissi -> solo operativo)."""
        self.client.table("store_daily").update({
            "ads_spend": round(float(ads_spend), 2),
            "net_profit_operativo": round(float(net_profit_operativo), 2),
        }).eq("day", day).eq("store", store).execute()

    def get_store_daily_range(self, start_day: str, end_day: str) -> list[dict]:
        """Righe store_daily nel range [start, end] (per la tabella 'Per store')."""
        res = (self.client.table("store_daily").select("*")
               .gte("day", start_day).lte("day", end_day).execute())
        return res.data or []

    def get_store_daily_before(self, day: str, store: str, limit: int = 4) -> list[dict]:
        """
        Ultime `limit` righe store_daily di uno STORE con day < `day` e ordini > 0 (le più
        recenti prima). Per il break-even 4-giorni PER STORE (gap-safe; il .co usa solo i
        giorni in cui ha ordini).
        """
        res = (self.client.table("store_daily").select("*")
               .eq("store", store).lt("day", day).gt("orders", 0)
               .order("day", desc=True).limit(limit).execute())
        return res.data or []

    # ------------------------------------- Klaviyo monthly cache (persistente)
    def get_klaviyo_month_cache(self, month: str) -> Optional[dict]:
        """
        Cache Klaviyo a finestra piena del mese (persistita). Ritorna
        {"kp": <risultato tipo load_klaviyo_period>, "ts": epoch_float} oppure None se assente.
        Ricompone kp dalle righe 'campaign' (sempre) + 'flow' (se presente). None se manca la
        riga 'campaign'.
        """
        res = (self.client.table("klaviyo_monthly_cache").select("*")
               .eq("month", month).execute())
        rows = {r.get("kind"): r for r in (res.data or [])}
        camp = rows.get("campaign")
        if not camp:
            return None
        cp = camp.get("payload") or {}
        fp = (rows.get("flow") or {}).get("payload") or {}
        kp = {
            "ok": True,
            "error": cp.get("error"),
            "campaigns_revenue": cp.get("campaigns_revenue"),
            "campaigns": cp.get("campaigns") or [],
            "daily": cp.get("daily"),
            "flows_revenue": fp.get("flows_revenue"),
            "flows": fp.get("flows") or [],
        }
        ts = 0.0
        try:
            raw = str(camp.get("fetched_at") or "").replace("Z", "+00:00")
            ts = datetime.fromisoformat(raw).timestamp()
        except (ValueError, TypeError):
            pass
        return {"kp": kp, "ts": ts}

    def get_klaviyo_cached_months(self) -> set:
        """Insieme dei mesi ('YYYY-MM') già presenti in cache (riga 'campaign')."""
        res = (self.client.table("klaviyo_monthly_cache").select("month")
               .eq("kind", "campaign").execute())
        return {r.get("month") for r in (res.data or []) if r.get("month")}

    def upsert_klaviyo_month_cache(self, month: str, kp: dict) -> None:
        """
        Scrive la cache del mese (DELETE-then-INSERT per month, così i kind stale spariscono).
        Riga 'campaign' sempre (se kp valido); riga 'flow' solo se i flows sono disponibili.
        """
        now_iso = datetime.now(timezone.utc).isoformat()
        rows = [{
            "month": month, "kind": "campaign", "fetched_at": now_iso,
            "payload": {
                "campaigns_revenue": kp.get("campaigns_revenue"),
                "campaigns": kp.get("campaigns") or [],
                "daily": kp.get("daily"),
                "error": kp.get("error"),
            },
        }]
        if kp.get("flows_revenue") is not None or kp.get("flows"):
            rows.append({
                "month": month, "kind": "flow", "fetched_at": now_iso,
                "payload": {"flows_revenue": kp.get("flows_revenue"), "flows": kp.get("flows") or []},
            })
        self.client.table("klaviyo_monthly_cache").delete().eq("month", month).execute()
        self.client.table("klaviyo_monthly_cache").insert(rows).execute()

    def upsert_refunds_daily(self, day: str, agg: dict, store: str = "com") -> None:
        """Upsert dei refund Shopify del giorno per lo `store` (chiave = day+store)."""
        self.client.table("refunds_daily").upsert({
            "day": day,
            "store": store,
            "refund_amount": round(float((agg or {}).get("amount") or 0), 2),
            "refund_count": int((agg or {}).get("count") or 0),
        }).execute()

    # -------------------------------------- sales by source (last-click, Fase 9)
    def upsert_orders_by_source(self, day: str, by_source: dict[str, dict],
                                store: str = "com") -> int:
        """
        Riscrive le vendite per SORGENTE del giorno per lo `store` (DELETE-then-INSERT per
        (day, store)). by_source: {source: {revenue, orders}}.
        """
        (self.client.table("orders_by_source_daily").delete()
         .eq("day", day).eq("store", store).execute())
        rows = [
            {"day": day, "store": store, "source": s,
             "revenue": round(float(v.get("revenue") or 0), 2),
             "orders": int(v.get("orders") or 0)}
            for s, v in (by_source or {}).items()
            if int(v.get("orders") or 0) != 0
        ]
        if not rows:
            return 0
        self.client.table("orders_by_source_daily").insert(rows).execute()
        return len(rows)

    def upsert_tw_pixel_daily(self, day: str, by_channel: dict[str, dict]) -> int:
        """
        Riscrive l'attribuzione pixel Triple Whale del giorno (DELETE-then-INSERT).
        by_channel: {channel: {orders, revenue}}.
        """
        self.client.table("tw_pixel_daily").delete().eq("day", day).execute()
        rows = [
            {"day": day, "channel": c, "orders": round(float(v.get("orders") or 0), 2),
             "revenue": round(float(v.get("revenue") or 0), 2),
             "kind": v.get("kind") or "platform-reported"}
            for c, v in (by_channel or {}).items()
            if (float(v.get("orders") or 0) != 0 or float(v.get("revenue") or 0) != 0)
        ]
        if not rows:
            return 0
        self.client.table("tw_pixel_daily").insert(rows).execute()
        return len(rows)

    def upsert_sales_by_hour(self, day: str, by_hour: dict[int, dict],
                             store: str = "com") -> int:
        """
        Riscrive le vendite per ORA del giorno `day` per lo `store` (DELETE-then-INSERT per
        (day, store)). by_hour: {ora(0–23): {revenue, orders}}.
        """
        (self.client.table("sales_by_hour_daily").delete()
         .eq("day", day).eq("store", store).execute())
        rows = [
            {"day": day, "store": store, "hour": int(h),
             "revenue": round(float(v.get("revenue") or 0), 2),
             "orders": int(v.get("orders") or 0)}
            for h, v in (by_hour or {}).items()
            if int(v.get("orders") or 0) != 0
        ]
        if not rows:
            return 0
        self.client.table("sales_by_hour_daily").insert(rows).execute()
        return len(rows)

    # ----------------------------------------------------- letture (read-only)
    def get_recent_daily_metrics(self, days: int = 14) -> list[dict]:
        """Ultime N righe di daily_metrics (più recenti prima)."""
        res = (
            self.client.table("daily_metrics")
            .select("*")
            .order("day", desc=True)
            .limit(days)
            .execute()
        )
        return res.data or []

    def get_daily_metrics_for_day(self, day: str) -> Optional[dict]:
        """Riga di metriche per un giorno specifico (YYYY-MM-DD), se esiste."""
        res = (
            self.client.table("daily_metrics")
            .select("*")
            .eq("day", day)
            .limit(1)
            .execute()
        )
        return (res.data or [None])[0]

    def get_daily_metrics_range(self, start_day: str, end_day: str) -> list[dict]:
        """Righe di metriche nell'intervallo [start_day, end_day] inclusi."""
        res = (
            self.client.table("daily_metrics")
            .select("*")
            .gte("day", start_day)
            .lte("day", end_day)
            .order("day", desc=False)
            .execute()
        )
        return res.data or []

    def get_daily_metrics_before(self, day: str, limit: int = 4) -> list[dict]:
        """
        Le ultime `limit` righe di daily_metrics con day < `day` (le più recenti prima).
        Robusto ai buchi: salta i giorni mancanti e prende N giorni REALI.
        """
        res = (
            self.client.table("daily_metrics")
            .select("*")
            .lt("day", day)
            .order("day", desc=True)
            .limit(limit)
            .execute()
        )
        return res.data or []

    _RANGE_TABLES = {
        "daily_metrics", "meta_daily", "meta_campaigns", "tiktok_daily",
        "tiktok_campaigns", "google_daily", "klaviyo_daily", "klaviyo_campaigns",
        "product_units_daily", "sales_by_country_daily", "sales_by_hour_daily",
        "stripe_daily", "refunds_daily", "orders_by_source_daily", "tw_pixel_daily",
        "store_daily",
    }

    # Ordine TOTALE (chiavi primarie) per ogni tabella range: serve alla paginazione
    # deterministica (vedi get_table_range). Senza un ordine univoco l'OFFSET può
    # duplicare/saltare righe ai confini di pagina.
    _RANGE_ORDER = {
        "daily_metrics": ("day",),
        "meta_daily": ("day",),
        "meta_campaigns": ("day", "campaign_id"),
        "tiktok_daily": ("day",),
        "tiktok_campaigns": ("day", "campaign_id"),
        "google_daily": ("day",),
        "klaviyo_daily": ("day",),
        "klaviyo_campaigns": ("day", "campaign_id"),
        "product_units_daily": ("day", "store", "product_key"),
        "sales_by_country_daily": ("day", "store", "country"),
        "sales_by_hour_daily": ("day", "store", "hour"),
        "stripe_daily": ("day",),
        "refunds_daily": ("day", "store"),
        "orders_by_source_daily": ("day", "store", "source"),
        "tw_pixel_daily": ("day", "store", "channel"),
        "store_daily": ("day", "store"),
    }

    def get_table_range(self, table: str, start_day: str, end_day: str) -> list[dict]:
        """
        TUTTE le righe di `table` con day in [start_day, end_day] (per i report multi-giorno).

        PAGINATO: PostgREST/Supabase tronca le risposte a 1000 righe di default. Una select
        singola su tabelle multi-riga-per-giorno (product_units, sales_by_hour, ...) su molti
        mesi e 2 store supera 1000 righe -> venivano restituite solo le prime 1000, e SENZA
        ORDER BY la fetta cambiava tra un load e l'altro (es. unità di agosto che "calano" da
        sole). Qui si paginano TUTTE le righe con un ordine TOTALE (le chiavi primarie), così
        il risultato è completo e stabile.
        """
        if table not in self._RANGE_TABLES:
            raise ValueError(f"table non consentita: {table}")
        order_cols = self._RANGE_ORDER.get(table, ("day",))
        page = 1000
        out: list[dict] = []
        offset = 0
        while True:
            q = (self.client.table(table).select("*")
                 .gte("day", start_day).lte("day", end_day))
            for col in order_cols:
                q = q.order(col)
            batch = (q.range(offset, offset + page - 1).execute().data) or []
            out.extend(batch)
            if len(batch) < page:
                break
            offset += page
        return out

    # ----------------------------------------------------------- Meta (Fase 2)
    def upsert_meta_daily(self, meta) -> None:
        """Upsert dei totali Meta giornalieri (chiave = day)."""
        self.client.table("meta_daily").upsert(meta.as_db_row()).execute()

    def upsert_meta_campaigns(self, meta) -> int:
        """Upsert del breakdown per campagna (chiave = day+campaign_id)."""
        rows = [c.as_db_row() for c in meta.campaigns if c.campaign_id]
        if not rows:
            return 0
        self.client.table("meta_campaigns").upsert(rows).execute()
        return len(rows)

    def get_meta_daily_for_day(self, day: str) -> Optional[dict]:
        """Totali Meta per un giorno specifico, se già presenti (cache 1-call/giorno)."""
        res = (
            self.client.table("meta_daily")
            .select("*")
            .eq("day", day)
            .limit(1)
            .execute()
        )
        return (res.data or [None])[0]

    def get_meta_campaigns_for_day(self, day: str) -> list[dict]:
        """Breakdown campagne Meta per un giorno (ordinate per spesa decrescente)."""
        res = (
            self.client.table("meta_campaigns")
            .select("*")
            .eq("day", day)
            .order("spend", desc=True)
            .execute()
        )
        return res.data or []

    def get_recent_meta_daily(self, days: int = 14) -> list[dict]:
        """Ultime N righe di meta_daily (più recenti prima)."""
        res = (
            self.client.table("meta_daily")
            .select("*")
            .order("day", desc=True)
            .limit(days)
            .execute()
        )
        return res.data or []

    def get_recent_meta_campaigns(self, days: int = 7, limit: int = 60) -> list[dict]:
        """Campagne Meta recenti (per dare contesto all'assistente AI)."""
        res = (
            self.client.table("meta_campaigns")
            .select("*")
            .order("day", desc=True)
            .order("spend", desc=True)
            .limit(limit)
            .execute()
        )
        return res.data or []

    # -------------------------------------------------------- Klaviyo (Fase 4)
    def upsert_klaviyo_daily(self, kla) -> None:
        """Upsert dei totali Klaviyo (campagne) giornalieri (chiave = day)."""
        self.client.table("klaviyo_daily").upsert(kla.as_db_row()).execute()

    def upsert_klaviyo_campaigns(self, kla) -> int:
        """Upsert del breakdown per campagna (chiave = day+campaign_id)."""
        rows = [c.as_db_row() for c in kla.campaigns if c.campaign_id]
        if not rows:
            return 0
        self.client.table("klaviyo_campaigns").upsert(rows).execute()
        return len(rows)

    def get_klaviyo_daily_for_day(self, day: str) -> Optional[dict]:
        """Totali Klaviyo per un giorno, se presenti (cache 1-call/giorno)."""
        res = (
            self.client.table("klaviyo_daily")
            .select("*")
            .eq("day", day)
            .limit(1)
            .execute()
        )
        return (res.data or [None])[0]

    def get_klaviyo_campaigns_for_day(self, day: str) -> list[dict]:
        """Breakdown campagne Klaviyo per un giorno (ordinate per revenue desc)."""
        res = (
            self.client.table("klaviyo_campaigns")
            .select("*")
            .eq("day", day)
            .order("revenue", desc=True)
            .execute()
        )
        return res.data or []

    def get_recent_klaviyo_daily(self, days: int = 14) -> list[dict]:
        """Ultime N righe di klaviyo_daily (più recenti prima)."""
        res = (
            self.client.table("klaviyo_daily")
            .select("*")
            .order("day", desc=True)
            .limit(days)
            .execute()
        )
        return res.data or []

    def get_recent_klaviyo_campaigns(self, days: int = 7, limit: int = 60) -> list[dict]:
        """Campagne Klaviyo recenti (per dare contesto all'assistente AI)."""
        res = (
            self.client.table("klaviyo_campaigns")
            .select("*")
            .order("day", desc=True)
            .order("revenue", desc=True)
            .limit(limit)
            .execute()
        )
        return res.data or []

    # --------------------------------------------------------- TikTok (Fase 3)
    def upsert_tiktok_daily(self, tt) -> None:
        """Upsert dei totali TikTok giornalieri (chiave = day)."""
        self.client.table("tiktok_daily").upsert(tt.as_db_row()).execute()

    def upsert_tiktok_campaigns(self, tt) -> int:
        """Upsert del breakdown per campagna (chiave = day+campaign_id)."""
        rows = [c.as_db_row() for c in tt.campaigns if c.campaign_id]
        if not rows:
            return 0
        self.client.table("tiktok_campaigns").upsert(rows).execute()
        return len(rows)

    def get_tiktok_daily_for_day(self, day: str) -> Optional[dict]:
        """Totali TikTok per un giorno, se presenti (cache 1-call/giorno)."""
        res = (
            self.client.table("tiktok_daily")
            .select("*")
            .eq("day", day)
            .limit(1)
            .execute()
        )
        return (res.data or [None])[0]

    def get_tiktok_campaigns_for_day(self, day: str) -> list[dict]:
        """Breakdown campagne TikTok per un giorno (ordinate per spesa decrescente)."""
        res = (
            self.client.table("tiktok_campaigns")
            .select("*")
            .eq("day", day)
            .order("spend", desc=True)
            .execute()
        )
        return res.data or []

    def get_recent_tiktok_daily(self, days: int = 14) -> list[dict]:
        """Ultime N righe di tiktok_daily (più recenti prima)."""
        res = (
            self.client.table("tiktok_daily")
            .select("*")
            .order("day", desc=True)
            .limit(days)
            .execute()
        )
        return res.data or []

    def get_recent_tiktok_campaigns(self, days: int = 7, limit: int = 60) -> list[dict]:
        """Campagne TikTok recenti (per dare contesto all'assistente AI)."""
        res = (
            self.client.table("tiktok_campaigns")
            .select("*")
            .order("day", desc=True)
            .order("spend", desc=True)
            .limit(limit)
            .execute()
        )
        return res.data or []

    # --------------------------------------------------------- Google (Fase 2)
    def upsert_google_daily(self, g) -> None:
        """Upsert dei totali Google giornalieri (chiave = day)."""
        self.client.table("google_daily").upsert(g.as_db_row()).execute()

    def get_google_daily_for_day(self, day: str) -> Optional[dict]:
        """Totali Google per un giorno, se presenti (cache 1-call/giorno)."""
        res = (
            self.client.table("google_daily")
            .select("*")
            .eq("day", day)
            .limit(1)
            .execute()
        )
        return (res.data or [None])[0]

    def get_recent_google_daily(self, days: int = 14) -> list[dict]:
        """Ultime N righe di google_daily (più recenti prima)."""
        res = (
            self.client.table("google_daily")
            .select("*")
            .order("day", desc=True)
            .limit(days)
            .execute()
        )
        return res.data or []


def _num(value) -> float:
    try:
        return round(float(value), 2)
    except (TypeError, ValueError):
        return 0.0


def _shipping(order: dict) -> float:
    """Spedizione pagata dal cliente (somma delle shipping_lines)."""
    total = 0.0
    for line in order.get("shipping_lines", []) or []:
        total += _num(line.get("price"))
    return round(total, 2)
