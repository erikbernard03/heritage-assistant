"""
Parametri configurabili del sistema (NON hardcoded nei moduli).
Tutti i valori monetari sono in USD. Valuta base = USD.

In Fase 1 (solo Shopify) molti parametri riguardano piattaforme ads non ancora
collegate: restano qui pronti, ma non influenzano il report Shopify.
"""
from __future__ import annotations

import os

from dotenv import load_dotenv

load_dotenv()

# ---------------------------------------------------------------------------
# Credenziali via env (mai hardcoded, mai su git)
# ---------------------------------------------------------------------------
SHOPIFY_STORE = os.getenv("SHOPIFY_STORE", "")
SHOPIFY_CLIENT_ID = os.getenv("SHOPIFY_CLIENT_ID", "")
SHOPIFY_CLIENT_SECRET = os.getenv("SHOPIFY_CLIENT_SECRET", "")
SHOPIFY_API_VERSION = os.getenv("SHOPIFY_API_VERSION", "2026-04")

# ---- Secondo store Shopify (heritagering.co, LATAM/Europe) — SOLA LETTURA ----
# Stessa API version del primo store. Se SHOPIFY_STORE_2 è vuoto, il secondo store è
# semplicemente ignorato (nessun pull, nessuna riga 'co'): il sistema resta mono-store.
SHOPIFY_STORE_2 = os.getenv("SHOPIFY_STORE_2", "")
SHOPIFY_CLIENT_ID_2 = os.getenv("SHOPIFY_CLIENT_ID_2", "")
SHOPIFY_CLIENT_SECRET_2 = os.getenv("SHOPIFY_CLIENT_SECRET_2", "")
# Tasso di cambio valuta-base-dello-store-2 -> USD. Se il .co ha come valuta base USD
# (consigliato: Shopify converte già il presentment in USD nel shop_money), lascia 1.0.
# Se la valuta base NON è USD, imposta qui il tasso (es. EUR->USD 1.08).
SHOPIFY_STORE_2_CURRENCY_TO_USD = float(os.getenv("SHOPIFY_STORE_2_CURRENCY_TO_USD", "1.0"))

SUPABASE_URL = os.getenv("SUPABASE_URL", "")
SUPABASE_KEY = os.getenv("SUPABASE_KEY", "")

TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "")
TELEGRAM_CHAT_ID = os.getenv("TELEGRAM_CHAT_ID", "")

ANTHROPIC_API_KEY = os.getenv("ANTHROPIC_API_KEY", "")
# Modello Claude per le risposte libere (solo linguaggio, mai i numeri).
ANTHROPIC_MODEL = os.getenv("ANTHROPIC_MODEL", "claude-opus-4-8")

# ---- Meta (Fase 2, SOLA LETTURA: ads_read + read_insights) ----
# System User token via Business Manager. MAI ads_management.
META_ACCESS_TOKEN = os.getenv("META_ACCESS_TOKEN", "")
META_AD_ACCOUNT_ID = os.getenv("META_AD_ACCOUNT_ID", "")
META_API_VERSION = os.getenv("META_API_VERSION", "v21.0")

# ---- Klaviyo (Fase 4, SOLA LETTURA: solo CAMPAGNE, NO flows) ----
# Private API key (pk_...). Una sola chiamata Reporting API al giorno, cache su DB.
KLAVIYO_API_KEY = os.getenv("KLAVIYO_API_KEY", "")
KLAVIYO_API_REVISION = os.getenv("KLAVIYO_API_REVISION", "2024-10-15")
# Metrica di conversione (di solito "Placed Order"). Se vuoto, viene risolta a runtime.
KLAVIYO_CONVERSION_METRIC_ID = os.getenv("KLAVIYO_CONVERSION_METRIC_ID", "")

# ---- Triple Whale (Fase 3, SOLA LETTURA: SOLO TikTok) ----
# API key con scope "Summary Page: Read" + "Pixel Attribution: Read".
# Una sola chiamata Summary al giorno, cache su DB. Estrae SOLO il canale TikTok.
TRIPLEWHALE_API_KEY = os.getenv("TRIPLEWHALE_API_KEY", "")
TRIPLEWHALE_API_BASE = os.getenv("TRIPLEWHALE_API_BASE", "https://api.triplewhale.com/api/v2")
TRIPLEWHALE_SUMMARY_PATH = os.getenv("TRIPLEWHALE_SUMMARY_PATH", "/summary-page/get-data")
# Opzionale: dominio/ID dello shop, se l'endpoint Summary lo richiede.
TRIPLEWHALE_SHOP_ID = os.getenv("TRIPLEWHALE_SHOP_ID", "")

# ---- Stripe (Fase 8, SOLA LETTURA: riconciliazione, fee reali, payout, dispute) ----
# API key RISTRETTA read-only (rk_live_...): Charges/Balance transactions/Payouts/Disputes = Read.
STRIPE_API_KEY = os.getenv("STRIPE_API_KEY", "")

# Surcharge di Shopify sul gateway: usando Stripe TRAMITE Shopify (non Shopify Payments),
# Shopify addebita una commissione aggiuntiva sulla transazione, fatturata da Shopify e
# INVISIBILE a Stripe. Si somma alla fee Stripe reale per ottenere il costo di pagamento
# TOTALE, che è ciò che va confrontato con la stima FEE_PAGAMENTI (7.5%).
# FRAZIONE (es. 0.02 = 2%). Da confermare dal proprio piano Shopify.
# Override via env SHOPIFY_GATEWAY_SURCHARGE_PCT.
SHOPIFY_GATEWAY_SURCHARGE_PCT = float(os.getenv("SHOPIFY_GATEWAY_SURCHARGE_PCT", "0.0"))

# ---------------------------------------------------------------------------
# Fuso orario dei REPORT (il "giorno" del business: mezzanotte-mezzanotte di questo fuso).
# Entrambi gli store Shopify e l'ad account Meta sono su Asia/Dubai (UTC+4, NO DST).
# Override via env REPORT_TZ. TUTTA la logica "giorno" (finestre ordini, sessioni, refund,
# store_daily, sales_by_hour/country/source, product_units, Stripe, aggregati periodo/
# settimana, /today /yesterday /report*, filtri dashboard, lookup FIXED_COSTS_SCHEDULE,
# risoluzione schedule COGS/spedizione) usa QUESTO fuso.
# ---------------------------------------------------------------------------
REPORT_TZ = os.getenv("REPORT_TZ", "Asia/Dubai")
# Alias retro-compatibile: molto codice storico legge settings.TIMEZONE. Punta a REPORT_TZ
# così il cambio di fuso è governato da UN solo parametro.
TIMEZONE = REPORT_TZ

# ---- Dashboard web (Streamlit, SOLA LETTURA) ----
# Password d'accesso: se vuota, la dashboard NON è accessibile (blocca tutto).
DASHBOARD_PASSWORD = os.getenv("DASHBOARD_PASSWORD", "")

# ---------------------------------------------------------------------------
# Parametri di business (configurabili)
# ---------------------------------------------------------------------------
# Net profit / costi
FEE_PAGAMENTI = 0.075          # 7.5% sul revenue (retro-compat; = fee del .com)
# Fee pagamenti PER-STORE (le fee dei due store differiscono):
#  - .com: Stripe 6.16% + surcharge Shopify 1% (verificato) = 7.5%
#  - .co : Shopify Payments multi-valuta (carte intl + conversione) — stima iniziale 5%,
#          da tarare sui dati reali di Shopify Finance.
PAYMENT_FEE_RATE_COM = float(os.getenv("PAYMENT_FEE_RATE_COM", "0.075"))
PAYMENT_FEE_RATE_CO = float(os.getenv("PAYMENT_FEE_RATE_CO", "0.05"))
# Mappa store -> fee rate (usata dal cost breakdown: Σ revenue_store × rate_store).
PAYMENT_FEE_RATE_BY_STORE = {"com": PAYMENT_FEE_RATE_COM, "co": PAYMENT_FEE_RATE_CO}
SPEDIZIONE_PER_ORDINE = 7      # USD flat per ordine
INCLUDI_COSTI_FISSI_IN_NET_PROFIT = True
COSTI_FISSI_MENSILI = 6117     # USD (valore CORRENTE; retro-compat)
GIORNI_MESE_ALLOCAZIONE = 30   # quota giornaliera = costo_mensile_in_vigore / 30

# Costi fissi mensili STORICI (dated): ogni giorno usa il valore IN VIGORE a quella data.
# `from` = prima data (inclusa) in cui vale `monthly`. Ordinati per data crescente.
# Default = date dei commit di modifica (da confermare):
#   5668 dall'inizio · 7666 dal 2026-06-11 · 6117 dal 2026-08-02.
FIXED_COSTS_SCHEDULE = [
    {"from": "2000-01-01", "monthly": 5668},
    {"from": "2026-06-11", "monthly": 7666},
    {"from": "2026-08-02", "monthly": 6117},
    # Dal 2026-09-01 include lo stipendio del titolare: 12135.77/mese -> 404.53/giorno.
    {"from": "2026-09-01", "monthly": 12135.77},
]

# Soglie alert (Fase 2+ per la parte ads, qui solo predisposte)
BREAK_EVEN_ROAS = 1.58
SOGLIA_CREATIVE_SPEND = 150           # USD
SOGLIA_CREATIVE_GIORNI = 1
META_CPA_MAX = 90                     # USD
META_FREQ_MAX = 1.5
META_FINESTRA_GIORNI = 5
ORDINI_NON_SPEDITI_GIORNI = 21
ORDINI_NON_SPEDITI_SOGLIA = 100
PIATTAFORMA_PERDITA_GIORNI_CONSECUTIVI = 3
CAP_PRODUZIONE_GIORNALIERO = 40       # solo prodotti personalized

# ROAS: in futuro si potrà passare a "shopify_reale"
FONTE_ROAS = "piattaforma"

# Cambio valuta (Fase 1 Shopify già in USD; pronto per gli ads in EUR)
EUR_TO_USD = float(os.getenv("EUR_TO_USD", "1.08"))

# ---------------------------------------------------------------------------
# Percorsi
# ---------------------------------------------------------------------------
_BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
COGS_YAML_PATH = os.path.join(_BASE_DIR, "config", "cogs.yaml")
