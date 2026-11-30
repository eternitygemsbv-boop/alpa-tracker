#!/usr/bin/env python3
"""
Investment Tracker — Alpa Parag Gandhi | Bank of Singapore
========================================================
Tracks FCNs, AT1 bonds, and accumulators with live prices.

Usage:
  python investment_tracker.py

To add a received coupon, add an entry to the 'coupons_received' list
in the relevant position:
  {"date": "2026-07-17", "amount_usd": 1938.75, "note": "Period 1"}

To fill in a missing FCN (Semiconductor FCN), replace the None values
with the actual figures from the term sheet.
"""

import subprocess, sys, json, webbrowser, threading, time, os
from datetime import datetime, date
from pathlib import Path
from http.server import HTTPServer, BaseHTTPRequestHandler

# ── Auto-install yfinance ─────────────────────────────────────────────────────
try:
    import yfinance as yf
except ImportError:
    print("📦 Installing yfinance...")
    subprocess.check_call([sys.executable, "-m", "pip", "install", "yfinance",
                           "--break-system-packages", "-q"])
    import yfinance as yf

# ═════════════════════════════════════════════════════════════════════════════
#  PORTFOLIO CONFIGURATION  ← Edit this section to match your positions
# ═════════════════════════════════════════════════════════════════════════════

OWNER  = "Alpa Parag Gandhi"
BANK   = "Bank of Singapore"
AUDUSD = 0.6986  # AUD → USD rate (updated 15 Jul 2026 from BOS ad-hoc statement)

# ─── Cash / Transfers ────────────────────────────────────────────────────────
# All inward SWIFT transfers to BOS account 1000400774-1 (as of 22 Jun 2026)
CASH_TRANSFERS = [
    {"date": "07 MAY 26", "amount_usd": 130_000.00},
    {"date": "08 MAY 26", "amount_usd": 129_990.00},
    {"date": "08 MAY 26", "amount_usd": 129_990.00},
    {"date": "20 MAY 26", "amount_usd": 130_000.00},
    {"date": "21 MAY 26", "amount_usd": 130_000.00},
    {"date": "21 MAY 26", "amount_usd": 129_990.00},
    {"date": "22 MAY 26", "amount_usd": 129_990.00},
    {"date": "26 MAY 26", "amount_usd": 129_990.00},
    {"date": "05 JUN 26", "amount_usd": 130_000.00},
    {"date": "05 JUN 26", "amount_usd": 129_990.00},
    {"date": "05 JUN 26", "amount_usd": 129_990.00},
    {"date": "08 JUN 26", "amount_usd": 130_000.00},
    {"date": "11 JUN 26", "amount_usd": 130_000.00},
    {"date": "12 JUN 26", "amount_usd": 129_990.00},
    {"date": "12 JUN 26", "amount_usd": 129_990.00},
    {"date": "24 JUN 26", "amount_usd": 130_000.00},   # FT26175K06N8
    {"date": "31 JUL 26", "amount_usd": 129_990.00},   # FT26211MPQDJ
    {"date": "05 AUG 26", "amount_usd": 90_000.00},    # FT26217279M3
    {"date": "05 AUG 26", "amount_usd": 130_000.00},   # FT26217DW9Z6
    {"date": "20 AUG 26", "amount_usd": 80_000.00},    # FT26231RFR89
    {"date": "25 AUG 26", "amount_usd": 90_100.00},    # FT262362FB1T
    {"date": "25 SEP 26", "amount_usd": 79_990.00},
    {"date": "28 SEP 26", "amount_usd": 129_990.00},
    {"date": "28 SEP 26", "amount_usd": 130_000.00},
    {"date": "02 OCT 26", "amount_usd": 79_990.00},
]
TOTAL_CASH_DEPOSITED = sum(t["amount_usd"] for t in CASH_TRANSFERS)  # $2,079,910

# ─── Cash Balance ─────────────────────────────────────────────────────────────
# HOW TO MAINTAIN:
#   1. When you get a new BOS statement → update CASH_BALANCE_BOS + CASH_BALANCE_DATE
#      and clear TRADES_SINCE_STATEMENT (it's now baked into the new BOS number).
#   2. When you add a new trade to the tracker → also add it to TRADES_SINCE_STATEMENT.
#      The tracker auto-deducts it from the available cash.
#   3. New SWIFT deposits after the statement → add to CASH_TRANSFERS and also add a
#      positive entry in TRADES_SINCE_STATEMENT (or just wait for next BOS statement).
#
# Available cash = CASH_BALANCE_BOS - sum(TRADES_SINCE_STATEMENT costs)
# Accumulators are NOT listed here — they're a forward equity delivery, not a cash debit.

# ─── Dashboard Password (HTTP Basic Auth) ────────────────────────────────────
# Change these to whatever you like. Anyone visiting the Render URL will be
# prompted for username + password before they can see the dashboard.
DASHBOARD_USER     = "alpa"
DASHBOARD_PASSWORD = "invest2026"

CASH_BALANCE_BOS    = 211_325.00
CASH_BALANCE_DATE   = "1 Sep 2026"    # Re-baselined to BOS app USD current-account balance (reconciled vs 15 Jul–1 Sep export)
# This is the bank's authoritative "balance including pending payables" as of 1 Sep 2026.
# It ALREADY includes the two pending Barclays FCN settlements:
#   − $100,000 GOOGL/AMZN/AVGO FCN (value date 08 Sep 2026)
#   − $100,000 UBER/SPOT/NFLX FCN (value date 09 Sep 2026)
# Everything through 1 Sep (all coupons/dividends/deposits/purchases/autocall redemption) is baked in.
# Prior 15 Jul baseline ($214,950.33) accumulated ~$3.3k of drift from pending-settlement timing; this reset clears it.

# ═════════════════════════════════════════════════════════════════════════════
#  SWISSQUOTE ACCOUNT — SEPARATE from BOS (via Three Comma Capital Advisors)
#  Account 3389202 · IBAN CH2008781000338920200. Kept fully distinct from BOS;
#  the two never co-mingle. Dashboard shows this in its own section + a combined
#  net-worth figure at the top. Add holdings/trades here as Swissquote confirms them.
# ═════════════════════════════════════════════════════════════════════════════
SWISSQUOTE_DEPOSITS = [
    {"date": "21 Oct 26", "amount_usd": 130_000.00, "ref": "FT26294BG847"},
    {"date": "18 Nov 26", "amount_usd": 130_000.00, "ref": "SWIFT deposit (Swissquote statement 18 Nov)"},
    {"date": "27 Nov 26", "amount_usd": 130_000.00, "ref": "FT263316M07H"},
]
SWISSQUOTE_CASH_BASE = sum(t["amount_usd"] for t in SWISSQUOTE_DEPOSITS)
# Cash movements since (purchases negative, income positive) — same convention as TRADES_SINCE_STATEMENT.
SWISSQUOTE_TRADES = [
    {"date": "23 Oct 26", "description": "Buy 21 QQQ @ $702.10 (+$48.37 comm) — ref 1200020092", "cost_usd": -14_792.47},
    {"date": "13 Nov 26", "description": "Buy 90 NVDA @ $165.00 (+$48.53 comm) — ref 1213167796", "cost_usd": -14_898.53},
    {"date": "17 Nov 26", "description": "Buy CSI/CITIC Healthcare FCN (JNJ/LLY/TMO) @ par (+$257.50 costs) XS3536160487 — transferred to BOS custody", "cost_usd": -100_257.50},
    {"date": "18 Nov 26", "description": "Buy CSI/CITIC US Index FCN (DIA/QQQ/SPY) @ par XS3536146148 — transferred to BOS custody (settles ~25 Nov; exact commission pending next statement)", "cost_usd": -125_000.00},
    {"date": "27 Nov 26", "description": "Buy 29 GLD @ $333.22 (+$40.75 comm) — ref 1222179100", "cost_usd": -9_704.13},
    {"date": "27 Nov 26", "description": "Buy CSI/CITIC US Index FCN #3 (DIA/QQQ/SPY) @ par XS3536113486 — transferred to BOS custody (settles ~4 Dec; exact commission pending)", "cost_usd": -100_000.00},
]
# Equities / ETFs held in Swissquote (same shape as DIRECT_HOLDINGS; yfinance prices live).
SWISSQUOTE_HOLDINGS = [
    {
        "id": "sq_qqq",
        "name": "Invesco QQQ Trust",
        "ticker": "QQQ",
        "isin": "US46090E1038",
        "shares": 21,
        "purchase_price": 704.4033,  # $14,792.47 total (incl $48.37 commission) / 21 sh
        "currency": "USD",
        "note": "Bought 23 Oct 2026 @ $702.10 + $48.37 commission (Swissquote ref 1200020092)",
    },
    {
        "id": "sq_nvda",
        "name": "NVIDIA Corporation",
        "ticker": "NVDA",
        "isin": "US67066G1040",
        "shares": 90,
        "purchase_price": 165.5392,  # $14,898.53 total (incl $48.53 commission) / 90 sh
        "currency": "USD",
        "note": "Bought 13 Nov 2026 @ $165.00 + $48.53 commission (Swissquote ref 1213167796)",
    },
    {
        "id": "sq_gld",
        "name": "SPDR Gold Shares ETF",
        "ticker": "GLD",
        "isin": "US78463V1070",
        "shares": 29,
        "purchase_price": 334.6252,  # $9,704.13 total (incl $40.75 commission) / 29 sh
        "currency": "USD",
        "note": "Bought 27 Nov 2026 @ $333.22 + $40.75 commission (Swissquote ref 1222179100)",
    },
]

# New trades / deposits since the last BOS statement.
# cost_usd: positive = cash in (deposit/dividend), negative = cash out (purchase).
TRADES_SINCE_STATEMENT = [
    # Re-baselined to $211,325.00 as of 1 Sep 2026. Full USD current-account movement list from
    # BOS export (Sub AssetClass "Current Accounts") 2 Sep–25 Sep 2026 -> cash = -$201,687.06 (OVERDRAWN).
    {"date": "08 Sep 26", "description": "GS European Banks FCN #1 — final Period 3 coupon", "cost_usd": +1_114.17},
    {"date": "08 Sep 26", "description": "Nomura Semiconductor FCN coupon — Period 3", "cost_usd": +1_543.30},
    {"date": "08 Sep 26", "description": "MS DRAM FCN coupon — Period 1", "cost_usd": +1_839.20},
    {"date": "08 Sep 26", "description": "JPM Eaton/Vertiv FCN purchase (XS3434031780)", "cost_usd": -100_000.00},
    {"date": "08 Sep 26", "description": "OCBC Palo Alto/CrowdStrike FCN purchase (XS3490319905)", "cost_usd": -100_000.00},
    {"date": "08 Sep 26", "description": "Super Micro Computer (SMCI) — 135 sh", "cost_usd": -5_556.80},
    {"date": "08 Sep 26", "description": "GS European Banks FCN #1 autocall — par redemption", "cost_usd": +100_000.00},
    {"date": "09 Sep 26", "description": "Man Global InvGrade Opps Fund dividend — Sep", "cost_usd": +466.40},
    {"date": "09 Sep 26", "description": "Man Dynamic Income Fund dividend — Sep", "cost_usd": +784.40},
    {"date": "09 Sep 26", "description": "GS Europe Banks FCN #2 purchase (XS3453960984)", "cost_usd": -100_000.00},
    {"date": "10 Sep 26", "description": "Microsoft (MSFT) cash dividend", "cost_usd": +41.40},
    {"date": "10 Sep 26", "description": "Eli Lilly (LLY) cash dividend", "cost_usd": +47.23},
    {"date": "10 Sep 26", "description": "BNP Gold Miners FCN coupon — Period 1", "cost_usd": +931.67},
    {"date": "11 Sep 26", "description": "HSBC Aerospace FCN coupon — Period 2", "cost_usd": +1_021.67},
    {"date": "14 Sep 26", "description": "Alphabet (GOOGL) cash dividend", "cost_usd": +8.62},
    {"date": "14 Sep 26", "description": "JPM AAPL/TSLA FCN coupon — Period 1", "cost_usd": +1_042.50},
    {"date": "14 Sep 26", "description": "QQQ accumulator delivery — 9 sh", "cost_usd": -5_165.79},
    {"date": "18 Sep 26", "description": "HSBC Industrials FCN coupon — Period 3", "cost_usd": +1_014.17},
    {"date": "18 Sep 26", "description": "Nomura AMZN/ORCL FCN coupon — Period 2", "cost_usd": +1_721.25},
    {"date": "18 Sep 26", "description": "SCB Banks FCN coupon — Period 3", "cost_usd": +1_791.60},
    {"date": "21 Sep 26", "description": "MS Asia ETF FCN coupon — Period 3", "cost_usd": +1_938.75},
    {"date": "21 Sep 26", "description": "BNP Power Utilities FCN (CEG/VST) purchase (XS3502401105)", "cost_usd": -100_000.00},
    {"date": "23 Sep 26", "description": "Barclays Corning (GLW) FCN coupon — Period 1", "cost_usd": +1_437.50},
    {"date": "24 Sep 26", "description": "OCBC TMO/JNJ/LLY FCN coupon — Period 2", "cost_usd": +976.70},
    {"date": "24 Sep 26", "description": "Citi Memory FCN (SK Hynix/SanDisk) purchase (XS3446114244)", "cost_usd": -100_000.00},
    {"date": "25 Sep 26", "description": "Inward SWIFT deposit", "cost_usd": +79_990.00},
    {"date": "25 Sep 26", "description": "Barclays China Tech FCN (Alibaba/Tencent/BYD) purchase (XS3213039608)", "cost_usd": -100_000.00},
    {"date": "25 Sep 26", "description": "GS India Banks FCN (HDFC/ICICI) purchase (XS3503818133) — $200k notional", "cost_usd": -200_000.00},
    {"date": "28 Sep 26", "description": "QQQ accumulator delivery — 10 sh @ strike $573.977", "cost_usd": -5_739.77},
    {"date": "28 Sep 26", "description": "Meta Platforms (META) cash dividend — 77 sh", "cost_usd": +28.30},
    {"date": "28 Sep 26", "description": "Inward SWIFT deposit (FT26271JGTG1)", "cost_usd": +129_990.00},
    {"date": "28 Sep 26", "description": "Inward SWIFT deposit (FT26271PR0Y5)", "cost_usd": +130_000.00},
    {"date": "30 Sep 26", "description": "HSBC US Tech FCN (META/GOOGL/NVDA) coupon — Period 4", "cost_usd": +1_083.33},
    {"date": "30 Sep 26", "description": "Current-account interest credit (value 1 Oct)", "cost_usd": +283.46},
    {"date": "01 Oct 26", "description": "Correction of credit interest", "cost_usd": +0.09},
    {"date": "02 Oct 26", "description": "Inward SWIFT deposit (FT26275DGG5B)", "cost_usd": +79_990.00},
    {"date": "05 Oct 26", "description": "QQQ accumulator delivery — 4 sh @ strike $573.9775", "cost_usd": -2_295.91},
    {"date": "07 Oct 26", "description": "Semiconductor FCN (INTC/TSM/ASML) AUTOCALL — par redemption (DIARSC2628086557)", "cost_usd": +100_000.00},
    {"date": "07 Oct 26", "description": "Semiconductor FCN final coupon — Period 4 (DIARSC2627474090)", "cost_usd": +1_543.30},
    {"date": "07 Oct 26", "description": "Roundhill DRAM FCN coupon — Period 2 (DIARSC2627420660)", "cost_usd": +1_839.20},
    {"date": "07 Oct 26", "description": "Gold Miners FCN coupon — Period 2 (DIARSC2627443090)", "cost_usd": +931.67},
    {"date": "08 Oct 26", "description": "OCBC Financials FCN (Citi/BlackRock/Blackstone) purchase (XS3523713942)", "cost_usd": -100_000.00},
    {"date": "12 Oct 26", "description": "GS Semiconductor FCN #2 (ASML/MRVL/TSM) purchase (XS3503484415)", "cost_usd": -100_000.00},
    {"date": "13 Oct 26", "description": "GOOGL Accu #3 KO delivery — 10 sh @ strike $275.8665 (SYACDC2626800017)", "cost_usd": -2_758.67},
    {"date": "09 Oct 26", "description": "Man Global InvGrade Opps Fund distribution — Oct", "cost_usd": +545.60},
    {"date": "09 Oct 26", "description": "Man Dynamic Income Fund distribution — Oct", "cost_usd": +917.60},
    {"date": "13 Oct 26", "description": "GOOGL/AMZN/AVGO FCN coupon — Period 1 (DIARSC2628084080)", "cost_usd": +981.70},
    {"date": "14 Oct 26", "description": "Aerospace FCN coupon — Period 3 (DIARSC2628105279)", "cost_usd": +1_021.67},
    {"date": "14 Oct 26", "description": "UBER/SPOT/NFLX FCN coupon — Period 1 (DIARSC2628146212)", "cost_usd": +1_010.00},
    {"date": "14 Oct 26", "description": "AAPL/TSLA FCN coupon — Period 2 (DIARSC2628582990)", "cost_usd": +1_042.50},
    {"date": "22 Oct 26", "description": "TMO/JNJ/LLY FCN AUTOCALL — par redemption (pending BOS advice)", "cost_usd": +100_000.00},
    {"date": "22 Oct 26", "description": "TMO/JNJ/LLY FCN final coupon — Period 3 (DIARSC2629340400, 26 Oct)", "cost_usd": +976.70},
    {"date": "08 Oct 26", "description": "GOOGL Accu #3 delivery — 10 sh @ strike $275.8665 (period 1, SCTRSC2628220951)", "cost_usd": -2_758.67},
    {"date": "23 Oct 26", "description": "GLD accumulator delivery — 20 sh @ strike $355.1815 (SCTRSC2629999084)", "cost_usd": -7_103.63},
    {"date": "20 Oct 26", "description": "Banks FCN (GS/JPM/MS) coupon — Period 4 (DIARSC2628712186)", "cost_usd": +1_791.60},
    {"date": "20 Oct 26", "description": "AMZN/ORCL FCN coupon — Period 3 (DIARSC2628790543)", "cost_usd": +1_721.25},
    {"date": "20 Oct 26", "description": "Industrials FCN (HON/SU/SIE) coupon — Period 4 (DIARSC2628873394)", "cost_usd": +1_014.17},
    {"date": "21 Oct 26", "description": "Asia ETF FCN coupon — Period 4 (DIARSC2629290902)", "cost_usd": +1_938.75},
    {"date": "22 Oct 26", "description": "Corning (GLW) FCN coupon — Period 2 (DIARSC2629209710)", "cost_usd": +1_437.50},
    {"date": "26 Oct 26", "description": "Palo Alto/CrowdStrike FCN coupon — Period 1 (DIARSC2629312947)", "cost_usd": +957.50},
    {"date": "26 Oct 26", "description": "Eaton/Vertiv FCN coupon — Period 1 (DIARSC2629360382)", "cost_usd": +971.67},
    {"date": "27 Oct 26", "description": "GS Europe Banks #2 FCN coupon — Period 1 (DIARSC2629480499)", "cost_usd": +920.83},
    {"date": "09 Nov 26", "description": "Gold Miners FCN (AAL/NEM/B) AUTOCALL — par redemption (DIARSC2631370379)", "cost_usd": +100_000.00},
    {"date": "09 Nov 26", "description": "Gold Miners FCN final coupon — Period 3 (pending BOS advice)", "cost_usd": +931.67},
    {"date": "09 Nov 26", "description": "HDB Accumulator KO delivery — 580 sh @ strike $20.4617 (SYACDC2629200026)", "cost_usd": -11_867.79},
    {"date": "30 Oct 26", "description": "HDB accumulator delivery — 200 sh @ strike $20.4617 (period 1, SCTRSC2630614475)", "cost_usd": -4_092.34},
    {"date": "30 Oct 26", "description": "AVGO accumulator delivery — 10 sh @ strike $276.485 (SCTRSC2630648070)", "cost_usd": -2_764.85},
    {"date": "06 Nov 26", "description": "GLD accumulator delivery — 20 sh @ strike $355.1815 (period 2, SCTRSC2631319908)", "cost_usd": -7_103.63},
    {"date": "06 Nov 26", "description": "GOOGL Accu #4 delivery — 10 sh @ strike $267.0078 (SCTRSC2631387326)", "cost_usd": -2_670.08},
    {"date": "30 Oct 26", "description": "US Tech FCN (META/GOOGL/NVDA) coupon — Period 5 (DIARSC2630122520)", "cost_usd": +1_083.33},
    {"date": "30 Oct 26", "description": "SPY shares cash dividend (DIARSC2626485020)", "cost_usd": +46.28},
    {"date": "30 Oct 26", "description": "Current-account interest credit", "cost_usd": +128.60},
    {"date": "30 Oct 26", "description": "Current-account interest/fee debit", "cost_usd": -111.33},
    {"date": "02 Nov 26", "description": "Current-account interest credit", "cost_usd": +0.39},
    {"date": "05 Nov 26", "description": "Roundhill DRAM FCN coupon — Period 3 (DIARSC2630316014)", "cost_usd": +1_839.20},
    {"date": "09 Nov 26", "description": "Power Utilities FCN (CEG/VST) coupon — Period 1 (DIARSC2630731438)", "cost_usd": +975.00},
    {"date": "13 Nov 26", "description": "AAPL/TSLA FCN AUTOCALL — par redemption (MCAL XS3407131419)", "cost_usd": +100_000.00},
    {"date": "13 Nov 26", "description": "AAPL/TSLA FCN final coupon — Period 3 (pending BOS advice)", "cost_usd": +1_042.50},
    {"date": "11 Nov 26", "description": "MS GOOGL/META Note purchase (XS3557952259)", "cost_usd": -100_000.00},
    # NOTE: CSI/CITIC Healthcare FCN (JNJ/LLY/TMO, XS3536160487) was PURCHASED THROUGH SWISSQUOTE
    # (see SWISSQUOTE_TRADES) and transferred into BOS custody — so it is NOT funded from BOS cash.
    # The note position is kept in FCN_POSITIONS (held for portfolio 1000400774-1); no BOS cash entry.
    {"date": "16 Nov 26", "description": "HSBC Gold Miners FCN #2 (Anglo/Newmont/Barrick) purchase (XS3495027552)", "cost_usd": -100_000.00},
    # NOTE: CSI/CITIC US Index FCN (DIA/QQQ/SPY, XS3536146148) was PURCHASED THROUGH SWISSQUOTE
    # (see SWISSQUOTE_TRADES), transferred into BOS custody — NOT funded from BOS cash. No BOS cash entry.
    {"date": "12 Nov 26", "description": "China Tech FCN (Alibaba/Tencent/BYD) coupon — Period 1 (DIARSC...)", "cost_usd": +959.20},
    {"date": "12 Nov 26", "description": "GS India Banks FCN (HDFC/ICICI) coupon — Period 1", "cost_usd": +1_666.67},
    {"date": "12 Nov 26", "description": "Aerospace FCN coupon — Period 4", "cost_usd": +1_021.67},
    {"date": "12 Nov 26", "description": "Memory FCN (SanDisk/SK Hynix) coupon — Period 1", "cost_usd": +1_128.33},
    {"date": "12 Nov 26", "description": "GOOGL/AMZN/AVGO FCN coupon — Period 2", "cost_usd": +981.70},
    {"date": "12 Nov 26", "description": "UBER/SPOT/NFLX FCN coupon — Period 2", "cost_usd": +1_010.00},
    {"date": "12 Nov 26", "description": "AVGO accumulator KO delivery — 29 sh @ strike $276.4853 (SYACDC2629200235)", "cost_usd": -8_018.07},
    {"date": "18 Nov 26", "description": "Industrials FCN (HON/SU/SIE) coupon — Period 5", "cost_usd": +1_014.17},
    {"date": "18 Nov 26", "description": "Banks FCN (GS/JPM/MS) coupon — Period 5", "cost_usd": +1_791.60},
    {"date": "18 Nov 26", "description": "AMZN/ORCL FCN coupon — Period 4", "cost_usd": +1_721.25},
    {"date": "19 Nov 26", "description": "Asia ETF FCN coupon — Period 5", "cost_usd": +1_938.75},
    {"date": "20 Nov 26", "description": "GOOGL Accu #4 delivery — 11 sh @ strike $267.0078 (SCTRSC26327JW5M4)", "cost_usd": -2_937.09},
    {"date": "20 Nov 26", "description": "GLD accumulator delivery — 32 sh @ strike $355.1815 (SCTRSC26327F2V4F)", "cost_usd": -11_365.81},
    {"date": "24 Nov 26", "description": "Corning (GLW) FCN coupon — Period 3", "cost_usd": +1_437.50},
    {"date": "25 Nov 26", "description": "Financials FCN (Citi/BlackRock/Blackstone) coupon — Period 1", "cost_usd": +1_008.30},
    {"date": "25 Nov 26", "description": "Palo Alto/CrowdStrike FCN coupon — Period 2", "cost_usd": +957.50},
    {"date": "25 Nov 26", "description": "Eaton/Vertiv FCN coupon — Period 2", "cost_usd": +971.67},
    {"date": "25 Nov 26", "description": "GS Europe Banks #2 FCN coupon — Period 2", "cost_usd": +920.83},
]
CASH_SINCE_STATEMENT = sum(t["cost_usd"] for t in TRADES_SINCE_STATEMENT)

# ─── Known Accumulator KO Events ─────────────────────────────────────────────
# Add an entry here whenever an accumulator is knocked out.
# This is the source of truth for Render (no persistent filesystem there).
# The local file-based KO log merges with this at runtime.
KNOWN_KO_EVENTS = {
    "googl_accumulator": {
        "ko_date":          "2026-06-20",
        "ko_price":         368.03,
        "ticker":           "GOOGL",
        "knockout_barrier": 367.0611,
    },
    "googl_accumulator_2": {
        "ko_date":          "2026-06-29",
        "ko_price":         353.65,
        "ticker":           "GOOGL",
        "knockout_barrier": 352.7647,
    },
    "lly_accumulator": {
        "ko_date":          "2026-06-24",
        "ko_price":         1208.12,
        "ticker":           "LLY",
        "knockout_barrier": 1143.30,
    },
    "meta_accumulator": {
        "ko_date":          "2026-07-01",
        "ko_price":         612.91,
        "ticker":           "META",
        "knockout_barrier": 590.0458,
    },
    "spy_accumulator": {
        "ko_date":          "2026-08-04",
        "ko_price":         771.33,      # SPY close 4 Aug 2026 (vs barrier 765.261)
        "ticker":           "SPY",
        "knockout_barrier": 765.2610,
    },
    "meta_accumulator_2": {
        "ko_date":          "2026-08-26",
        "ko_price":         578.77,      # META close 26 Aug 2026 (vs barrier 574.1295)
        "ticker":           "META",
        "knockout_barrier": 574.1295,
    },
    "qqq_accumulator": {
        "ko_date":          "2026-10-05",
        "ko_price":         756.20,      # QQQ close 5 Oct 2026 (vs barrier 753.816)
        "ticker":           "QQQ",
        "knockout_barrier": 753.8160,
    },
    "googl_accumulator_3": {
        "ko_date":          "2026-10-13",
        "ko_price":         353.78,      # GOOGL ref spot 13 Oct 2026 (vs barrier 353.5455)
        "ticker":           "GOOGL",
        "knockout_barrier": 353.5455,
    },
    "hdb_accumulator": {
        "ko_date":          "2026-11-06",
        "ko_price":         25.14,       # HDB ref spot 6 Nov 2026 (vs barrier 24.8955)
        "ticker":           "HDB",
        "knockout_barrier": 24.8955,
    },
    "avgo_accumulator": {
        "ko_date":          "2026-11-12",
        "ko_price":         364.36,      # AVGO ref spot 12 Nov 2026 (vs barrier 355.7715)
        "ticker":           "AVGO",
        "knockout_barrier": 355.7715,
    },
}

# ─── FCN Positions ────────────────────────────────────────────────────────────
# currency field on underlyings: "USD" (default), "GBP", "EUR", "CHF"
# For non-USD tickers, Yahoo Finance returns local-currency prices — barriers
# are stored in the same local currency, so % comparisons stay valid.

FCN_POSITIONS = [

    # ── 1. US Index Worst-of FCN — SPY / QQQ / DIA  (BNP Paribas, XS3358849498) ─
    # *** AUTOCALLED 27 Aug 2026 *** — all 3 closed >= 100% initial on first obs date
    #   (SPY ~768>=738.37, QQQ 718.66>=709.75, DIA ~535>=496.29). Redeems at par $100,000
    #   + final Period-3 coupon $770, expected value ~1 Sep 2026. Confirm from BOS statement,
    #   then move $100k to cash and retire this note.
    {
        "id": "spy_qqq_dia",
        "name": "US Index Worst-of FCN",
        "issuer": "BNP Paribas (ISIN: XS3358849498)",
        "notional_usd": 100_000,
        "autocalled": True,
        "autocall_date": "2026-08-27",
        "coupon_monthly_pct": 0.77,
        "coupon_annual_pct": 9.24,
        "issue_date": "2026-05-13",
        "maturity_date": "2027-06-01",
        "first_autocall_date": "2026-08-27",
        "autocall_freq": "Monthly — AUTOCALLED on first obs 27 Aug 2026",
        "ki_type": "European — KI at 80%, Strike at 90%; checked only at Determination Date (27 May 2027)",
        "underlyings": [
            {"ticker": "SPY", "name": "SPDR S&P 500 ETF",  "initial": 738.37, "ki_pct": 80, "strike_pct": 90, "ac_pct": 100},
            {"ticker": "QQQ", "name": "Invesco QQQ Trust",  "initial": 709.75, "ki_pct": 80, "strike_pct": 90, "ac_pct": 100},
            {"ticker": "DIA", "name": "SPDR Dow Jones ETF", "initial": 496.29, "ki_pct": 80, "strike_pct": 90, "ac_pct": 100},
        ],
        "coupons_received": [
            {"date": "2026-07-01", "amount_usd": 770.00, "note": "Period 1 — confirmed BOS transaction report 3 Jul 2026"},
            {"date": "2026-07-29", "amount_usd": 770.00, "note": "Period 2 (DIARSC2620505085 — BOS tran report 4 Aug 2026)"},
            {"date": "2026-08-31", "amount_usd": 770.00, "note": "Period 3 / final — paid with autocall redemption 31 Aug 2026"},
        ],
    },

    # ── 2. US Tech Worst-of FCN — META / GOOGL / NVDA  (HSBC, XS3288762993) ──
    {
        "id": "meta_googl_nvda",
        "name": "US Tech Worst-of FCN",
        "issuer": "HSBC (ISIN: XS3288762993)",
        "notional_usd": 100_000,
        "coupon_monthly_pct": 1.0833,
        "coupon_annual_pct": 13.0,
        "issue_date": "2026-05-13",
        "maturity_date": "2027-06-02",
        "first_autocall_date": "2026-08-28",
        "autocall_freq": "Monthly",
        "ki_type": "European — KI checked only at Final Valuation Date (28 May 2027)",
        "underlyings": [
            {"ticker": "META",  "name": "Meta Platforms",     "initial": 598.83, "ki_pct": 60, "strike_pct": 70, "ac_pct": 100},
            {"ticker": "GOOGL", "name": "Alphabet (Google)",  "initial": 385.34, "ki_pct": 60, "strike_pct": 70, "ac_pct": 100},
            {"ticker": "NVDA",  "name": "NVIDIA Corporation", "initial": 225.00, "ki_pct": 60, "strike_pct": 70, "ac_pct": 100},
        ],
        "coupons_received": [
            {"date": "2026-07-01", "amount_usd": 1083.33, "note": "Period 1 — confirmed BOS transaction report 3 Jul 2026"},
            {"date": "2026-07-30", "amount_usd": 1083.33, "note": "Period 2 (DIARSC2620873375 — BOS tran report 4 Aug 2026)"},
            {"date": "2026-09-01", "amount_usd": 1083.33, "note": "Period 3 — BOS transactions 1 Sep 2026"},
            {"date": "2026-09-30", "amount_usd": 1083.33, "note": "Period 4 — BOS app 30 Sep 2026 (note still live, not autocalled)"},
            {"date": "2026-10-30", "amount_usd": 1083.33, "note": "Period 5 (DIARSC2630122520 — BOS export 11 Nov 2026)"},
        ],
    },

    # ── 3. European Banks Worst-of FCN — HSBA / GLE / UBS  (Goldman Sachs, XS3292699736) ──
    # Underlyings priced in local currencies (GBP / EUR) and USD (UBS NYSE).
    # UBS ticker: NYSE "UBS" in USD — confirmed from GS term sheet (Bloomberg: UBS UN Equity).
    # *** AUTOCALLED 3 Sep 2026 *** — all 3 closed >= 100% initial on first obs date
    #   (HSBA.L ~1528>=1329, GLE.PA 74.38>=67.05, UBS 54.90>=46.22). Redeems at par $100,000
    #   + final Period-3 coupon $1,114.17, expected value ~8 Sep 2026. Confirm from BOS statement,
    #   then move $100k(+coupon) to cash.
    {
        "id": "hsba_gle_ubs",
        "name": "European Banks Worst-of FCN",
        "issuer": "Goldman Sachs (ISIN: XS3292699736)",
        "notional_usd": 100_000,
        "autocalled": True,
        "autocall_date": "2026-09-03",
        "coupon_monthly_pct": 1.1142,
        "coupon_annual_pct": 13.37,
        "issue_date": "2026-05-20",
        "maturity_date": "2027-06-07",
        "first_autocall_date": "2026-09-03",
        "autocall_freq": "Monthly — AUTOCALLED on first obs 3 Sep 2026",
        "ki_type": "European — KI checked only at Final Valuation Date (3 Jun 2027)",
        "underlyings": [
            {"ticker": "HSBA.L", "name": "HSBC Group",            "initial": 1329.0, "ki_pct": 65, "strike_pct": 75, "ac_pct": 100, "currency": "GBP"},
            {"ticker": "GLE.PA", "name": "Société Générale",      "initial": 67.05,  "ki_pct": 65, "strike_pct": 75, "ac_pct": 100, "currency": "EUR"},
            {"ticker": "UBS",    "name": "UBS AG (USD/NYSE)",     "initial": 46.22,  "ki_pct": 65, "strike_pct": 75, "ac_pct": 100, "currency": "USD"},
        ],
        "coupons_received": [
            {"date": "2026-07-08", "amount_usd": 1114.17, "note": "Period 1 — confirmed BOS transaction report 10 Jul 2026"},
            {"date": "2026-08-05", "amount_usd": 1114.17, "note": "Period 2 — BOS tran report 8 Aug 2026"},
            {"date": "2026-09-08", "amount_usd": 1114.17, "note": "Period 3 / final — paid with autocall redemption (DIARSC2624631120 — BOS export 9 Sep 2026)"},
        ],
    },

    # ── 4. Semiconductor Worst-of FCN — INTC / TSM / ASML  (Nomura, XS3361984373) ──
    {
        "id": "intc_tsm_asml",
        "name": "Semiconductor Worst-of FCN",
        "issuer": "Nomura (ISIN: XS3361984373)",
        "notional_usd": 100_000,
        "coupon_monthly_pct": 1.543,
        "coupon_annual_pct": 18.52,
        "issue_date": "2026-05-20",
        "maturity_date": "2027-06-07",
        "first_autocall_date": "2026-09-03",
        "autocall_freq": "Monthly (from 3rd observation, Sep 2026)",
        "ki_type": "European — KI checked only at Final Valuation Date (3 Jun 2027)",
        "autocalled": True,                 # AUTOCALLED on 5 Oct 2026 obs (all 3 >= 95% trigger); redeemed at par 7 Oct 2026 (DIARSC2628086557)
        "autocall_date": "2026-10-05",
        "event_acked": True,                # par + final coupon booked 7 Oct — clear from dashboard banner
        "underlyings": [
            {"ticker": "INTC", "name": "Intel Corporation",          "initial": 116.39,  "ki_pct": 50, "strike_pct": 60, "ac_pct": 95},
            {"ticker": "TSM",  "name": "Taiwan Semiconductor (ADR)", "initial": 397.60,  "ki_pct": 50, "strike_pct": 60, "ac_pct": 95},
            {"ticker": "ASML", "name": "ASML Holding",               "initial": 1500.63, "ki_pct": 50, "strike_pct": 60, "ac_pct": 95},
        ],
        "coupons_received": [
            {"date": "2026-07-08", "amount_usd": 1543.30, "note": "Period 1 — confirmed BOS transaction report 10 Jul 2026"},
            {"date": "2026-08-05", "amount_usd": 1543.30, "note": "Period 2 — BOS tran report 8 Aug 2026"},
            {"date": "2026-09-08", "amount_usd": 1543.30, "note": "Period 3 (DIARSC2624623052 — BOS export 9 Sep 2026)"},
            {"date": "2026-10-07", "amount_usd": 1543.30, "note": "Period 4 FINAL coupon on autocall (DIARSC2627474090 — BOS export 8 Oct 2026)"},
        ],
    },

    # ── 5. Industrials Worst-of FCN — HON / SU / SIE  (HSBC, XS3376556539) ──
    # SIE initial 279.10 EUR confirmed from HSBC term sheet (Jun 2026).
    {
        "id": "hon_su_sie",
        "name": "Industrials Worst-of FCN",
        "issuer": "HSBC (ISIN: XS3376556539)",
        "notional_usd": 100_000,
        "coupon_monthly_pct": 1.0142,
        "coupon_annual_pct": 12.17,
        "issue_date": "2026-06-02",
        "maturity_date": "2027-06-21",
        "first_autocall_date": "2026-09-16",
        "autocall_freq": "Monthly",
        "ki_type": "European — KI checked only at Final Valuation Date (16 Jun 2027)",
        "underlyings": [
            {"ticker": "HON",   "name": "Honeywell International",  "initial": 235.94, "ki_pct": 65, "strike_pct": 75, "ac_pct": 95, "currency": "USD"},
            {"ticker": "SU.PA", "name": "Schneider Electric (EUR)", "initial": 282.10, "ki_pct": 65, "strike_pct": 75, "ac_pct": 95, "currency": "EUR"},
            {"ticker": "SIE.DE","name": "Siemens AG (EUR)",          "initial": 279.10, "ki_pct": 65, "strike_pct": 75, "ac_pct": 95, "currency": "EUR"},
        ],
        "coupons_received": [
            {"date": "2026-07-20", "amount_usd": 1014.17, "note": "Period 1 (DIARSC2619697304 — BOS tran report 22 Jul 2026)"},
            {"date": "2026-08-19", "amount_usd": 1014.17, "note": "Period 2 — BOS transactions 19 Aug 2026"},
            {"date": "2026-09-18", "amount_usd": 1014.17, "note": "Period 3 — BOS export 25 Sep 2026"},
            {"date": "2026-10-20", "amount_usd": 1014.17, "note": "Period 4 (DIARSC2628873394 — BOS export 28 Oct 2026)"},
            {"date": "2026-11-18", "amount_usd": 1014.17, "note": "Period 5 — BOS export 23 Nov 2026"},
        ],
    },

    # ── 6. US Banks Worst-of FCN — GS / JPM / MS  (SCB, XS3341866369) ──
    # Confirmed from BOS statement: GS.N, JPM.N, MS.N (Morgan Stanley — not Siemens)
    {
        "id": "gs_jpm_ms",
        "name": "Banks Worst-of FCN (Largest)",
        "issuer": "Standard Chartered (ISIN: XS3341866369)",
        "notional_usd": 200_000,
        "coupon_monthly_pct": 0.8958,
        "coupon_annual_pct": 10.75,
        "issue_date": "2026-06-02",
        "maturity_date": "2027-06-18",
        "first_autocall_date": "2026-09-16",
        "autocall_freq": "Monthly",
        "ki_type": "European — KI checked only at Final Valuation Date (16 Jun 2027)",
        "underlyings": [
            {"ticker": "GS",  "name": "Goldman Sachs",  "initial": 1049.74, "ki_pct": 65, "strike_pct": 75, "ac_pct": 95, "currency": "USD"},
            {"ticker": "JPM", "name": "JPMorgan Chase", "initial": 296.50,  "ki_pct": 65, "strike_pct": 75, "ac_pct": 95, "currency": "USD"},
            {"ticker": "MS",  "name": "Morgan Stanley", "initial": 210.86,  "ki_pct": 65, "strike_pct": 75, "ac_pct": 95, "currency": "USD"},
        ],
        "coupons_received": [
            {"date": "2026-07-20", "amount_usd": 1791.60, "note": "Period 1 (DIARSC2619685568 — BOS tran report 22 Jul 2026)"},
            {"date": "2026-08-19", "amount_usd": 1791.60, "note": "Period 2 — BOS transactions 19 Aug 2026"},
            {"date": "2026-09-18", "amount_usd": 1791.60, "note": "Period 3 — BOS export 19 Sep 2026"},
            {"date": "2026-10-20", "amount_usd": 1791.60, "note": "Period 4 (DIARSC2628712186 — BOS export 28 Oct 2026)"},
            {"date": "2026-11-18", "amount_usd": 1791.60, "note": "Period 5 — BOS export 23 Nov 2026"},
        ],
    },

    # ── 7. Asia ETF Worst-of FCN — EWY / EWJ / CQQQ  (Morgan Stanley, XS3373201808) ──
    {
        "id": "ms_asia_etf",
        "name": "Asia ETF Worst-of FCN",
        "issuer": "Morgan Stanley (ISIN: XS3373201808, Aa3/A+/AA)",
        "notional_usd": 150_000,
        "coupon_monthly_pct": 1.2925,
        "coupon_annual_pct": 15.51,
        "issue_date": "2026-06-17",
        "maturity_date": "2027-06-21",
        "first_autocall_date": "2026-09-17",
        "autocall_freq": "Monthly (17th)",
        "ki_type": "European — checked ONLY at maturity (17 Jun 2027)",
        "underlyings": [
            {"ticker": "EWY",  "name": "iShares MSCI South Korea ETF", "initial": 214.14, "ki_pct": 55, "strike_pct": 65, "ac_pct": 95},
            {"ticker": "EWJ",  "name": "iShares MSCI Japan ETF",        "initial": 94.25,  "ki_pct": 55, "strike_pct": 65, "ac_pct": 95},
            {"ticker": "CQQQ", "name": "Invesco China Technology ETF",   "initial": 53.82,  "ki_pct": 55, "strike_pct": 65, "ac_pct": 95},
        ],
        "coupons_received": [
            {"date": "2026-07-21", "amount_usd": 1938.75, "note": "Period 1 (DIARSC2619772044 — BOS tran report 22 Jul 2026)"},
            {"date": "2026-08-19", "amount_usd": 1938.75, "note": "Period 2 — BOS transactions 19 Aug 2026"},
            {"date": "2026-09-21", "amount_usd": 1938.75, "note": "Period 3 — BOS export 25 Sep 2026"},
            {"date": "2026-10-21", "amount_usd": 1938.75, "note": "Period 4 (DIARSC2629290902 — BOS export 28 Oct 2026)"},
            {"date": "2026-11-19", "amount_usd": 1938.75, "note": "Period 5 — BOS export 23 Nov 2026"},
        ],
    },

    # ── 8. Aerospace Worst-of FCN — AIR.PA / GE / SAF.PA  (HSBC, XS3377025971) ──
    {
        "id": "air_ge_saf",
        "name": "Aerospace Worst-of FCN",
        "issuer": "HSBC (ISIN: XS3377025971)",
        "notional_usd": 100_000,
        "coupon_monthly_pct": 1.02167,   # 12.26% / 12
        "coupon_annual_pct": 12.26,
        "issue_date": "2026-07-09",
        "maturity_date": "2027-07-13",
        "first_autocall_date": "2026-10-09",
        "autocall_freq": "Monthly (from 9 Oct 2026)",
        "ki_type": "European — KI at 65% of initial; checked ONLY at Final Valuation Date (9 Jul 2027)",
        "underlyings": [
            {"ticker": "AIR.PA", "name": "Airbus SE",        "initial": 193.28, "ki_pct": 65, "strike_pct": 75, "ac_pct": 95, "currency": "EUR"},
            {"ticker": "GE",     "name": "General Electric", "initial": 356.84, "ki_pct": 65, "strike_pct": 75, "ac_pct": 95, "currency": "USD"},
            {"ticker": "SAF.PA", "name": "Safran SA",        "initial": 336.20, "ki_pct": 65, "strike_pct": 75, "ac_pct": 95, "currency": "EUR"},
        ],
        "coupons_received": [
            {"date": "2026-08-12", "amount_usd": 1021.67, "note": "Period 1 — BOS transactions 12 Aug 2026"},
            {"date": "2026-09-11", "amount_usd": 1021.67, "note": "Period 2 — BOS export 19 Sep 2026"},
            {"date": "2026-10-14", "amount_usd": 1021.67, "note": "Period 3 (DIARSC2628105279 — BOS export 16 Oct 2026)"},
            {"date": "2026-11-12", "amount_usd": 1021.67, "note": "Period 4 — BOS export 13 Nov 2026"},
        ],
    },

    # ── 9. TMO/JNJ/LLY Worst-of FCN  (OCBC, XS3425415935) ──
    # Term sheet dated 08-Jul-2026; settlement 22-Jul-2026; maturity 26-Jul-2027
    # Periods 1–2 are coupon-only; first autocall observation Period 3 (22 Oct 2026)
    # KI: 65% of initial, European (checked ONLY at Final Valuation Date 22 Jul 2027)
    {
        "id": "tmo_jnj_lly",
        "name": "TMO/JNJ/LLY Worst-of FCN",
        "issuer": "OCBC (ISIN: XS3425415935, Aa1/Moody's, AA-/S&P, AA-/Fitch)",
        "notional_usd": 100_000,
        "coupon_monthly_pct": 0.9767,   # 0.9767% × $100k = $976.70/month
        "coupon_annual_pct": 11.7204,   # 0.9767% × 12
        "issue_date": "2026-07-22",
        "maturity_date": "2027-07-26",  # Last Settlement Date (26 Jul 2027, 2 biz days after Final Valuation 22 Jul 2027)
        "first_autocall_date": "2026-10-22",  # Valuation Date 3 (Periods 1–2 are coupon-only)
        "autocall_freq": "Monthly from Period 3 (22-Oct-2026); Periods 1–2 are coupon-only",
        "ki_type": "European — KI at 65% of initial; checked ONLY at Final Valuation Date (22 Jul 2027); Strike at 75%",
        "autocalled": True,                 # AUTOCALLED on 22 Oct 2026 (VD3): all 3 closed >= 95% trigger (JNJ 267.61, TMO ~677, LLY ~1307). Redeemed at par ~26 Oct.
        "autocall_date": "2026-10-22",
        "event_acked": True,                # par + final coupon booked — clear from dashboard banner (awaiting BOS redemption advice to reconcile)
        "underlyings": [
            {"ticker": "TMO",  "name": "Thermo Fisher Scientific Inc", "initial": 510.85,   "ki_pct": 65, "strike_pct": 75, "ac_pct": 95, "currency": "USD"},
            {"ticker": "JNJ",  "name": "Johnson & Johnson",             "initial": 268.00,   "ki_pct": 65, "strike_pct": 75, "ac_pct": 95, "currency": "USD"},
            {"ticker": "LLY",  "name": "Eli Lilly and Co",              "initial": 1_211.79, "ki_pct": 65, "strike_pct": 75, "ac_pct": 95, "currency": "USD"},
        ],
        "coupons_received": [
            {"date": "2026-08-26", "amount_usd": 976.70, "note": "Period 1 — BOS transactions 26 Aug 2026"},
            {"date": "2026-09-24", "amount_usd": 976.70, "note": "Period 2 — BOS export 25 Sep 2026"},
            {"date": "2026-10-22", "amount_usd": 976.70, "note": "Period 3 FINAL coupon on autocall (VD3 — pending BOS redemption advice)"},
        ],
    },

    # ── 10. AMZN/ORCL Worst-of FCN  (Nomura, XS3384042803) ──
    # Term sheet dated 02-Jul-2026; issue date 16-Jul-2026; maturity 20-Jul-2027
    # 15 securities × $10,000 = $150,000 notional
    # KO starts Period 3 (16-Oct-2026); Periods 1-2 are coupon-only (no KO obs)
    # KI: 50% of initial, European (checked ONLY at Final Valuation Date 16-Jul-2027)
    {
        "id": "amzn_orcl",
        "name": "AMZN/ORCL Worst-of FCN",
        "issuer": "Nomura International Funding Pte. Ltd. (ISIN: XS3384042803, Guarantor: Nomura Securities A-/S&P)",
        "notional_usd": 150_000,
        "coupon_monthly_pct": 1.1475,
        "coupon_annual_pct": 13.77,
        "issue_date": "2026-07-16",
        "maturity_date": "2027-07-20",
        "first_autocall_date": "2026-10-16",   # Period 3 — first KO observation date
        "autocall_freq": "Monthly from Period 3 (16-Oct-2026); Periods 1–2 are coupon-only",
        "ki_type": "European — KI at 50% of initial; checked ONLY at Final Valuation Date (16 Jul 2027); Strike at 60%",
        "underlyings": [
            {"ticker": "AMZN", "name": "Amazon.com Inc",    "initial": 241.70, "ki_pct": 50, "strike_pct": 60, "ac_pct": 95, "currency": "USD"},
            {"ticker": "ORCL", "name": "Oracle Corporation", "initial": 144.51, "ki_pct": 50, "strike_pct": 60, "ac_pct": 95, "currency": "USD"},
        ],
        "coupons_received": [
            {"date": "2026-08-19", "amount_usd": 1721.25, "note": "Period 1 — BOS transactions 19 Aug 2026"},
            {"date": "2026-09-18", "amount_usd": 1721.25, "note": "Period 2 — BOS export 19 Sep 2026"},
            {"date": "2026-10-20", "amount_usd": 1721.25, "note": "Period 3 (DIARSC2628790543 — BOS export 28 Oct 2026)"},
            {"date": "2026-11-18", "amount_usd": 1721.25, "note": "Period 4 — BOS export 23 Nov 2026"},
        ],
    },

    # ── 11. DRAM Single-ETF FCN — Roundhill DRAM Memory ETF  (Morgan Stanley, XS3427736569) ──
    # Term sheet dated 22-Jul-2026 (MSI PLC). Single underlying ETF.
    # Trade/Strike 20-Jul-2026; issue 03-Aug-2026; Final Valuation 03-Feb-2027; maturity 05-Feb-2027.
    # Coupon 1.8392% per period × 6 periods = 11.04% over the 6M life (22.07% annualised).
    # First autocall observation 03-Nov-2026 (Period 3); Periods 1–2 coupon-only.
    {
        "id": "ms_dram",
        "name": "Roundhill DRAM Memory ETF FCN",
        "issuer": "Morgan Stanley (ISIN: XS3427736569, MSI PLC — Aa3/A+/AA)",
        "notional_usd": 100_000,
        "coupon_monthly_pct": 1.8392,   # 1.8392% per observation period (monthly)
        "coupon_annual_pct": 22.07,     # 1.8392% × 12
        "issue_date": "2026-08-03",
        "maturity_date": "2027-02-05",  # Maturity Date (2 biz days after Final Valuation 3 Feb 2027)
        "first_autocall_date": "2026-11-03",  # Period 3 — first autocall observation; Periods 1–2 coupon-only
        "autocall_freq": "Monthly from Period 3 (3-Nov-2026); Periods 1–2 are coupon-only",
        "ki_type": "European — KI at 50% of initial; checked ONLY at Final Valuation Date (3 Feb 2027); Strike at 60%",
        "underlyings": [
            {"ticker": "DRAM", "name": "Roundhill DRAM Memory ETF", "initial": 54.29,
             "ki_pct": 50, "strike_pct": 60, "ac_pct": 100, "currency": "USD"},
        ],
        "coupons_received": [
            {"date": "2026-09-08", "amount_usd": 1839.20, "note": "Period 1 (DIARSC2624526609 — BOS export 9 Sep 2026)"},
            {"date": "2026-10-07", "amount_usd": 1839.20, "note": "Period 2 (DIARSC2627420660 — BOS export 8 Oct 2026)"},
            {"date": "2026-11-05", "amount_usd": 1839.20, "note": "Period 3 (DIARSC2630316014 — BOS export 11 Nov 2026)"},
        ],
    },

    # ── 12. Gold Miners Worst-of FCN — AAL.L / NEM / B  (BNP Paribas, XS3433078295) ──
    # Term sheet dated 24-Jul-2026 (BNP Paribas HK Branch, A+/A1). 12M note.
    # Trade 22-Jul-2026; issue 05-Aug-2026; Determination 05-Aug-2027; maturity 09-Aug-2027.
    # Coupon 11.18% p.a. / 12 = 0.9317% per period ($931.67/month).
    # Strike 65%, Knock-In Barrier 55% (European — checked at Determination Date only),
    # Trigger (autocall) 95%; autocall from Observation Date 3 (05-Nov-2026) to final.
    # NOTE: AAL.L quoted in GBp (pence) to match yfinance — initial 3524 = GBP 35.24.
    {
        "id": "aal_nem_b",
        "name": "Gold Miners Worst-of FCN",
        "issuer": "BNP Paribas HK Branch (ISIN: XS3433078295, A+/A1)",
        "notional_usd": 100_000,
        "coupon_monthly_pct": 0.9317,   # 11.18% p.a. ÷ 12
        "coupon_annual_pct": 11.18,
        "issue_date": "2026-08-05",
        "maturity_date": "2027-08-09",  # final Interest Payment Date (Determination 5 Aug 2027)
        "first_autocall_date": "2026-11-05",  # Observation Date 3 — first autocall; Obs 1–2 coupon-only
        "autocall_freq": "Monthly from Observation Date 3 (5-Nov-2026); Obs 1–2 are coupon-only",
        "ki_type": "European — KI at 55% of initial; checked ONLY at Determination Date (5 Aug 2027); Strike at 65%",
        "autocalled": True,                 # AUTOCALLED on 5 Nov 2026 obs (all 3 >= 95% trigger); redeemed at par 9 Nov 2026 (DIARSC2631370379)
        "autocall_date": "2026-11-05",
        "event_acked": True,                # par + final coupon booked 9 Nov — clear from dashboard banner
        "underlyings": [
            {"ticker": "AAL.L", "name": "Anglo American PLC",  "initial": 3524.00, "ki_pct": 55, "strike_pct": 65, "ac_pct": 95, "currency": "GBP"},
            {"ticker": "NEM",   "name": "Newmont Corporation", "initial": 94.65,   "ki_pct": 55, "strike_pct": 65, "ac_pct": 95, "currency": "USD"},
            {"ticker": "B",     "name": "Barrick Mining Corp", "initial": 37.29,   "ki_pct": 55, "strike_pct": 65, "ac_pct": 95, "currency": "USD"},
        ],
        "coupons_received": [
            {"date": "2026-09-10", "amount_usd": 931.67, "note": "Period 1 — BOS export 19 Sep 2026"},
            {"date": "2026-10-07", "amount_usd": 931.67, "note": "Period 2 (DIARSC2627443090 — BOS export 8 Oct 2026)"},
            {"date": "2026-11-05", "amount_usd": 931.67, "note": "Period 3 FINAL coupon on autocall (pending BOS advice)"},
        ],
    },

    # ── 13. AAPL/TSLA Worst-of FCN  (J.P. Morgan, XS3407131419) ──
    # Term sheet dated 27-Jul-2026 (JPM Structured Products B.V., guaranteed by JPMorgan Chase Bank N.A. AA-/AA/Aa2). 12M note.
    # Trade 27-Jul-2026; issue 10-Aug-2026; Final Valuation 10-Aug-2027; maturity 12-Aug-2027.
    # Coupon 12.51% p.a. × 1/12 = 1.0425% per period ($1,042.50/month).
    # Strike 70%, Barrier (autocall) 95%, Knock-in 60% (European — checked at Final Valuation Date only).
    # Early redemption observed Observation Date 3–11 (10-Nov-2026 onward); Obs 1–2 coupon-only.
    {
        "id": "aapl_tsla",
        "name": "AAPL/TSLA Worst-of FCN",
        "issuer": "J.P. Morgan (ISIN: XS3407131419, Guarantor JPMorgan Chase Bank N.A. AA-/AA/Aa2)",
        "notional_usd": 100_000,
        "coupon_monthly_pct": 1.0425,   # 12.51% p.a. ÷ 12
        "coupon_annual_pct": 12.51,
        "issue_date": "2026-08-10",
        "maturity_date": "2027-08-12",  # 2 biz days after Final Valuation 10 Aug 2027
        "first_autocall_date": "2026-11-10",  # Observation Date 3 — first early-redemption obs; Obs 1–2 coupon-only
        "autocall_freq": "Monthly from Observation Date 3 (10-Nov-2026); Obs 1–2 are coupon-only",
        "ki_type": "European — KI at 60% of initial; checked ONLY at Final Valuation Date (10 Aug 2027); Strike at 70%",
        "autocalled": True,                 # AUTOCALLED on 10 Nov 2026 obs (both >= 95% trigger); redeemed at par 13 Nov 2026 (MCAL XS3407131419)
        "autocall_date": "2026-11-10",
        "event_acked": True,                # par + final coupon booked — clear from dashboard banner
        "underlyings": [
            {"ticker": "AAPL", "name": "Apple Inc.",  "initial": 335.00, "ki_pct": 60, "strike_pct": 70, "ac_pct": 95, "currency": "USD"},
            {"ticker": "TSLA", "name": "Tesla, Inc.", "initial": 312.73, "ki_pct": 60, "strike_pct": 70, "ac_pct": 95, "currency": "USD"},
        ],
        "coupons_received": [
            {"date": "2026-09-14", "amount_usd": 1042.50, "note": "Period 1 — BOS export 19 Sep 2026"},
            {"date": "2026-10-14", "amount_usd": 1042.50, "note": "Period 2 (DIARSC2628582990 — BOS export 16 Oct 2026)"},
            {"date": "2026-11-10", "amount_usd": 1042.50, "note": "Period 3 FINAL coupon on autocall (pending BOS advice)"},
        ],
    },
    {
        "id": "googl_meta_ms",
        "name": "GOOGL/META Shares-Linked Note (14.85%)",
        "issuer": "Morgan Stanley & Co. Int'l PLC (ISIN: XS3557952259, Aa3/A+/AA)",
        "notional_usd": 100_000,
        "coupon_monthly_pct": 0.0,        # NO monthly coupon — single 14.85% payout at maturity (see autocall_freq)
        "coupon_annual_pct": 14.85,       # 14.85% min return at maturity (12M) + 100% upside participation
        "issue_date": "2026-11-25",
        "maturity_date": "2027-11-30",    # Maturity 30-Nov-2027 (Final Valuation 26-Nov-2027)
        "first_autocall_date": "2027-11-26",  # NOT autocallable — set to final valuation so autocall/coupon logic stays inert
        "autocall_freq": "Worst-of Shares-Linked Note — NOT autocallable, no monthly coupons. At maturity: par + max(14.85% coupon, 100% × worst-share performance) if worst >= 80% strike; else physical delivery of worst share. Single payout at Final Valuation 26-Nov-2027.",
        "ki_type": "At maturity only (European): Strike at 80% of initial. If Worst-of closing < 80% strike on 26-Nov-2027 → receive shares of worst performer; else cash (par + coupon/participation).",
        "underlyings": [
            {"ticker": "GOOGL", "name": "Alphabet Inc Class A", "initial": 290.19, "ki_pct": 80, "strike_pct": 80, "ac_pct": 100, "currency": "USD"},
            {"ticker": "META",  "name": "Meta Platforms Class A","initial": 646.13, "ki_pct": 80, "strike_pct": 80, "ac_pct": 100, "currency": "USD"},
        ],
        "coupons_received": [],
    },

    # ── 14. Corning (GLW) Single-Stock FCN  (Barclays, XS3457845785) ──
    # Final term sheet 06-Aug-2026 (Barclays Bank PLC, A1/A+/AA-). Single underlying: Corning Inc (GLW.N).
    # Trade/Initial Valuation 06-Aug-2026; issue 20-Aug-2026; Final Valuation 20-Aug-2027; Redemption 24-Aug-2027.
    # Coupon 1.4375% per period ($1,437.50/month). Initial $152.96.
    # Autocall (Specified Early Redemption) trigger 98% ($149.9008) — but ONLY observed from the 6th
    #   Interest Valuation Date (22-Feb-2027) to Final Valuation; Periods 1–5 are NON-CALL.
    # KI 50% ($76.48) European (Final Valuation Date only); Strike 55% ($84.128).
    # NOTE: first_autocall_date below is set to 2026-11-21 purely as the COUPON-SCHEDULE anchor
    #   (formula: first coupon = first_autocall − 2 months = 21-Sep-2026, matching the term sheet).
    #   The TRUE first autocall observation is 22-Feb-2027 (Period 6) — see autocall_freq.
    {
        "id": "barclays_glw",
        "name": "Corning (GLW) Single-Stock FCN",
        "issuer": "Barclays Bank PLC (ISIN: XS3457845785, A1/A+/AA-)",
        "notional_usd": 100_000,
        "coupon_monthly_pct": 1.4375,   # 1.4375% per period
        "coupon_annual_pct": 17.25,     # 1.4375% × 12
        "issue_date": "2026-08-20",
        "maturity_date": "2027-08-24",  # Redemption Date (2 biz days after Final Valuation 20 Aug 2027)
        "first_autocall_date": "2026-11-21",  # COUPON-SCHEDULE ANCHOR ONLY (first coupon 21-Sep-2026); true autocall 22-Feb-2027
        "autocall_freq": "Autocall from Period 6 (22-Feb-2027) to maturity; Periods 1–5 are NON-CALL",
        "ki_type": "European — KI at 50% of initial ($76.48); checked ONLY at Final Valuation Date (20 Aug 2027); Strike at 55% ($84.128)",
        "underlyings": [
            {"ticker": "GLW", "name": "Corning Incorporated", "initial": 152.96,
             "ki_pct": 50, "strike_pct": 55, "ac_pct": 98, "currency": "USD"},
        ],
        "coupons_received": [
            {"date": "2026-09-23", "amount_usd": 1437.50, "note": "Period 1 — BOS export 25 Sep 2026"},
            {"date": "2026-10-22", "amount_usd": 1437.50, "note": "Period 2 (DIARSC2629209710 — BOS export 28 Oct 2026)"},
            {"date": "2026-11-24", "amount_usd": 1437.50, "note": "Period 3 — BOS export 30 Nov 2026"},
        ],
    },

    # ── 15. GOOGL/AMZN/AVGO Worst-of FCN  (Barclays, XS3473397845) ──
    # Final term sheet 25-Aug-2026 (Barclays Bank PLC, A1/A+/AA-). Basket of 3 shares.
    # Trade/Initial Valuation 25-Aug-2026; issue 08-Sep-2026; Final Valuation 08-Sep-2027; Redemption 10-Sep-2027.
    # Coupon 0.9817% per period ($981.70/month). Autocall (trigger 95%) ONLY from the 6th Interest
    #   Valuation Date (08-Mar-2027); Periods 1–5 are NON-CALL. KI 60% European (Final Val Date only); Strike 70%.
    # NOTE: first_autocall_date set to 2026-12-08 as COUPON-SCHEDULE ANCHOR (first coupon 08-Oct-2026);
    #   TRUE first autocall observation is 08-Mar-2027 (Period 6) — see autocall_freq.
    {
        "id": "googl_amzn_avgo",
        "name": "GOOGL/AMZN/AVGO Worst-of FCN",
        "issuer": "Barclays Bank PLC (ISIN: XS3473397845, A1/A+/AA-)",
        "notional_usd": 100_000,
        "coupon_monthly_pct": 0.9817,   # 0.9817% per period
        "coupon_annual_pct": 11.7804,   # 0.9817% × 12
        "issue_date": "2026-09-08",
        "maturity_date": "2027-09-10",  # Redemption Date (2 biz days after Final Valuation 08-Sep-2027)
        "first_autocall_date": "2026-12-08",  # COUPON-SCHEDULE ANCHOR ONLY (first coupon 08-Oct-2026); true autocall 08-Mar-2027
        "autocall_freq": "Autocall from Period 6 (08-Mar-2027) to maturity; Periods 1–5 are NON-CALL",
        "ki_type": "European — KI at 60% of initial; checked ONLY at Final Valuation Date (08-Sep-2027); Strike at 70%",
        "underlyings": [
            {"ticker": "GOOGL", "name": "Alphabet Inc Class A", "initial": 349.51, "ki_pct": 60, "strike_pct": 70, "ac_pct": 95, "currency": "USD"},
            {"ticker": "AMZN",  "name": "Amazon.com Inc",       "initial": 262.73, "ki_pct": 60, "strike_pct": 70, "ac_pct": 95, "currency": "USD"},
            {"ticker": "AVGO",  "name": "Broadcom Inc",         "initial": 360.97, "ki_pct": 60, "strike_pct": 70, "ac_pct": 95, "currency": "USD"},
        ],
        "coupons_received": [
            {"date": "2026-10-13", "amount_usd": 981.70, "note": "Period 1 (DIARSC2628084080 — BOS export 16 Oct 2026)"},
            {"date": "2026-11-12", "amount_usd": 981.70, "note": "Period 2 — BOS export 13 Nov 2026"},
        ],
    },

    # ── 16. UBER/SPOT/NFLX Worst-of FCN  (Barclays, XS3478985388) ──
    # Final term sheet 26-Aug-2026 (Barclays Bank PLC, A1/A+/AA-). Basket of 3 shares.
    # Trade/Initial Valuation 26-Aug-2026; issue 09-Sep-2026; Final Valuation 09-Sep-2027; Redemption 13-Sep-2027.
    # Coupon 1.0100% per period ($1,010/month). Autocall (trigger 100%) ONLY from the 6th Interest
    #   Valuation Date (09-Mar-2027); Periods 1–5 are NON-CALL. KI 55% European (Final Val Date only); Strike 65%.
    # NOTE: first_autocall_date set to 2026-12-09 as COUPON-SCHEDULE ANCHOR (first coupon 09-Oct-2026);
    #   TRUE first autocall observation is 09-Mar-2027 (Period 6) — see autocall_freq.
    {
        "id": "uber_spot_nflx",
        "name": "UBER/SPOT/NFLX Worst-of FCN",
        "issuer": "Barclays Bank PLC (ISIN: XS3478985388, A1/A+/AA-)",
        "notional_usd": 100_000,
        "coupon_monthly_pct": 1.0100,   # 1.0100% per period
        "coupon_annual_pct": 12.12,     # 1.0100% × 12
        "issue_date": "2026-09-09",
        "maturity_date": "2027-09-13",  # Redemption Date (2 biz days after Final Valuation 09-Sep-2027)
        "first_autocall_date": "2026-12-09",  # COUPON-SCHEDULE ANCHOR ONLY (first coupon 09-Oct-2026); true autocall 09-Mar-2027
        "autocall_freq": "Autocall from Period 6 (09-Mar-2027) to maturity; Periods 1–5 are NON-CALL",
        "ki_type": "European — KI at 55% of initial; checked ONLY at Final Valuation Date (09-Sep-2027); Strike at 65%",
        "underlyings": [
            {"ticker": "UBER", "name": "Uber Technologies Inc", "initial": 81.56,  "ki_pct": 55, "strike_pct": 65, "ac_pct": 100, "currency": "USD"},
            {"ticker": "SPOT", "name": "Spotify Technology SA", "initial": 550.00, "ki_pct": 55, "strike_pct": 65, "ac_pct": 100, "currency": "USD"},
            {"ticker": "NFLX", "name": "Netflix Inc",           "initial": 81.84,  "ki_pct": 55, "strike_pct": 65, "ac_pct": 100, "currency": "USD"},
        ],
        "coupons_received": [
            {"date": "2026-10-14", "amount_usd": 1010.00, "note": "Period 1 (DIARSC2628146212 — BOS export 16 Oct 2026)"},
            {"date": "2026-11-12", "amount_usd": 1010.00, "note": "Period 2 — BOS export 13 Nov 2026"},
        ],
    },

    # ── 17. Eaton/Vertiv Worst-of FCN  (J.P. Morgan, XS3434031780) ──
    # Term sheet 08-Sep-2026 (JPM Structured Products B.V., guar. JPMorgan Chase Bank N.A. AA-/AA/Aa2).
    # Trade 08-Sep-2026; issue 22-Sep-2026; Final Valuation ~22-Sep-2027; maturity ~24-Sep-2027.
    # Coupon 11.66% p.a. × 1/12 = 0.9717% per period ($971.67/month). Early redemption obs Period 6–11.
    # KI 55% European (Final Val Date only); Strike 60%; autocall trigger (Barrier) 95%.
    # first_autocall_date = coupon-schedule anchor (first coupon 22-Oct-2026); true autocall 22-Mar-2027 (Period 6).
    {
        "id": "etn_vrt",
        "name": "Eaton/Vertiv Worst-of FCN",
        "issuer": "J.P. Morgan (ISIN: XS3434031780, Guarantor JPMorgan Chase Bank N.A. AA-/AA/Aa2)",
        "notional_usd": 100_000,
        "coupon_monthly_pct": 0.9717,   # 11.66% p.a. ÷ 12
        "coupon_annual_pct": 11.66,
        "issue_date": "2026-09-22",
        "maturity_date": "2027-09-24",
        "first_autocall_date": "2026-12-22",  # COUPON-SCHEDULE ANCHOR (first coupon 22-Oct-2026); true autocall 22-Mar-2027 (Period 6)
        "autocall_freq": "Autocall from Period 6 (~22-Mar-2027) to Period 11; Periods 1–5 are NON-CALL",
        "ki_type": "European — KI at 55% of initial; checked ONLY at Final Valuation Date (~22-Sep-2027); Strike at 60%",
        "underlyings": [
            {"ticker": "ETN", "name": "Eaton Corporation plc", "initial": 423.68, "ki_pct": 55, "strike_pct": 60, "ac_pct": 95, "currency": "USD"},
            {"ticker": "VRT", "name": "Vertiv Holdings Co",    "initial": 285.24, "ki_pct": 55, "strike_pct": 60, "ac_pct": 95, "currency": "USD"},
        ],
        "coupons_received": [
            {"date": "2026-10-26", "amount_usd": 971.67, "note": "Period 1 (DIARSC2629360382 — BOS export 28 Oct 2026)"},
            {"date": "2026-11-25", "amount_usd": 971.67, "note": "Period 2 — BOS export 30 Nov 2026"},
        ],
    },

    # ── 18. Palo Alto/CrowdStrike Worst-of FCN  (OCBC, XS3490319905) ──
    # Term sheet 08-Sep-2026 (Oversea-Chinese Banking Corp). 12M monthly-callable, European KI.
    # Trade 08-Sep-2026; issue 22-Sep-2026; Final Valuation ~22-Sep-2027; maturity 24-Sep-2027.
    # Coupon 0.9575% per period ($957.50/month; 11.49% p.a.).
    # Trigger Event (autocall) EXCLUDES Valuation Dates (1)–(5) → Periods 1–5 are NON-CALL;
    #   autocall observed from Valuation Date 6 (~22-Mar-2027) to Final Valuation Date.
    # KI 50% European (Final Val Date only); Strike 55%; autocall trigger 95%.
    # first_autocall_date = coupon-schedule anchor (first coupon 22-Oct-2026); true autocall 22-Mar-2027 (VD 6).
    {
        "id": "panw_crwd",
        "name": "Palo Alto/CrowdStrike Worst-of FCN",
        "issuer": "OCBC (ISIN: XS3490319905)",
        "notional_usd": 100_000,
        "coupon_monthly_pct": 0.9575,   # 0.9575% per period
        "coupon_annual_pct": 11.49,     # 0.9575% × 12
        "issue_date": "2026-09-22",
        "maturity_date": "2027-09-24",
        "first_autocall_date": "2026-12-22",  # COUPON-SCHEDULE ANCHOR (first coupon 22-Oct-2026); true autocall 22-Mar-2027 (VD 6)
        "autocall_freq": "Autocall from Valuation Date 6 (~22-Mar-2027) to maturity; VD 1–5 are NON-CALL",
        "ki_type": "European — KI at 50% of initial; checked ONLY at Final Valuation Date (~22-Sep-2027); Strike at 55%",
        "underlyings": [
            {"ticker": "PANW", "name": "Palo Alto Networks Inc",   "initial": 327.95, "ki_pct": 50, "strike_pct": 55, "ac_pct": 95, "currency": "USD"},
            {"ticker": "CRWD", "name": "CrowdStrike Holdings Inc", "initial": 210.00, "ki_pct": 50, "strike_pct": 55, "ac_pct": 95, "currency": "USD"},
        ],
        "coupons_received": [
            {"date": "2026-10-26", "amount_usd": 957.50, "note": "Period 1 (DIARSC2629312947 — BOS export 28 Oct 2026)"},
            {"date": "2026-11-25", "amount_usd": 957.50, "note": "Period 2 — BOS export 30 Nov 2026"},
        ],
    },

    # ── 19. European Banks Worst-of FCN #2 — HSBA / GLE / UBS  (Goldman Sachs Bank Europe SE, XS3453960984) ──
    # Final terms 09-Sep-2026. 1-year Quanto USD Worst-of Fixed Coupon Note. Issuer GS Bank Europe SE (A1/A+/AA-).
    # Trade 09-Sep-2026; issue 23-Sep-2026; Final Valuation (Expiration) 23-Sep-2027; maturity 27-Sep-2027.
    # Coupon 11.05% p.a. / 12 = 0.9208% per period ($920.83/month). Autocall (Knock-out) trigger 98%.
    # Autocall observed from Observation Date 1 = 23-Mar-2027 (i.e. coupon Periods 1–5, Oct-2026..Feb-2027, are NON-CALL).
    # KI 65% European (Final Valuation Date only); Strike 75%. Quanto (FX hedged to USD).
    # HSBA.L stored in GBp (pence): initial 1550.80 = GBP 15.508. first_autocall_date = coupon anchor (first coupon 27-Oct-2026).
    {
        "id": "hsba_gle_ubs_2",
        "name": "European Banks Worst-of FCN #2",
        "issuer": "Goldman Sachs Bank Europe SE (ISIN: XS3453960984, A1/A+/AA-)",
        "notional_usd": 100_000,
        "coupon_monthly_pct": 0.9208,   # 11.05% p.a. ÷ 12
        "coupon_annual_pct": 11.05,
        "issue_date": "2026-09-23",
        "maturity_date": "2027-09-27",
        "first_autocall_date": "2026-12-27",  # COUPON-SCHEDULE ANCHOR (first coupon 27-Oct-2026); true autocall 23-Mar-2027 (Obs 1)
        "autocall_freq": "Autocall from 23-Mar-2027 to Aug-2027 (6 obs); coupon Periods 1–5 are NON-CALL",
        "ki_type": "European — KI at 65% of initial; checked ONLY at Final Valuation Date (23-Sep-2027); Strike at 75%. Quanto USD.",
        "underlyings": [
            {"ticker": "HSBA.L", "name": "HSBC Holdings plc",  "initial": 1550.80, "ki_pct": 65, "strike_pct": 75, "ac_pct": 98, "currency": "GBP"},
            {"ticker": "GLE.PA", "name": "Société Générale",   "initial": 73.81,   "ki_pct": 65, "strike_pct": 75, "ac_pct": 98, "currency": "EUR"},
            {"ticker": "UBS",    "name": "UBS AG (USD/NYSE)",   "initial": 55.16,   "ki_pct": 65, "strike_pct": 75, "ac_pct": 98, "currency": "USD"},
        ],
        "coupons_received": [
            {"date": "2026-10-27", "amount_usd": 920.83, "note": "Period 1 (DIARSC2629480499 — BOS export 28 Oct 2026)"},
            {"date": "2026-11-25", "amount_usd": 920.83, "note": "Period 2 — BOS export 30 Nov 2026"},
        ],
    },

    # ── 20. Power Utilities Worst-of FCN — CEG / VST  (BNP Paribas, XS3502401105) ──
    # Term sheet 21-Sep-2026 (BNP Paribas, A+/A1). 12M USD Stock Basket, monthly coupon.
    # Trade 21-Sep-2026; issue 05-Oct-2026; Final Valuation ~05-Oct-2027; maturity 07-Oct-2027.
    # Coupon 11.70% p.a. / 12 = 0.975% per period ($975/month). Autocall trigger 95%.
    # Early Redemption observed from Observation Date 6 (05-Apr-2027) → coupon Periods 1–5 are NON-CALL.
    # KI 60% European (Final Valuation Date only); Strike 70%.
    # first_autocall_date = coupon-schedule anchor (first coupon 05-Nov-2026); true autocall 05-Apr-2027 (Obs 6).
    {
        "id": "ceg_vst",
        "name": "Power Utilities Worst-of FCN",
        "issuer": "BNP Paribas (ISIN: XS3502401105, A+/A1)",
        "notional_usd": 100_000,
        "coupon_monthly_pct": 0.975,    # 11.70% p.a. ÷ 12
        "coupon_annual_pct": 11.70,
        "issue_date": "2026-10-05",
        "maturity_date": "2027-10-07",
        "first_autocall_date": "2027-01-05",  # COUPON-SCHEDULE ANCHOR (first coupon 05-Nov-2026); true autocall 05-Apr-2027 (Obs 6)
        "autocall_freq": "Autocall from Observation Date 6 (05-Apr-2027) to maturity; Periods 1–5 are NON-CALL",
        "ki_type": "European — KI at 60% of initial; checked ONLY at Final Valuation Date (~05-Oct-2027); Strike at 70%",
        "underlyings": [
            {"ticker": "CEG", "name": "Constellation Energy Corp", "initial": 255.47, "ki_pct": 60, "strike_pct": 70, "ac_pct": 95, "currency": "USD"},
            {"ticker": "VST", "name": "Vistra Corp",               "initial": 142.00, "ki_pct": 60, "strike_pct": 70, "ac_pct": 95, "currency": "USD"},
        ],
        "coupons_received": [
            {"date": "2026-11-09", "amount_usd": 975.00, "note": "Period 1 (DIARSC2630731438 — BOS export 11 Nov 2026)"},
        ],
    },
    {
        "id": "hdb_ibn_rs",
        "name": "India Banks Worst-of FCN (HDFC / ICICI)",
        "issuer": "Goldman Sachs Bank Europe SE (ISIN: XS3503818133, A+/A1/AA-)",
        "notional_usd": 200_000,          # $200k notional (double size); Denomination USD 10,000
        "coupon_monthly_pct": 0.8333,     # 10.00% p.a. ÷ 12
        "coupon_annual_pct": 10.00,
        "issue_date": "2026-10-09",
        "maturity_date": "2027-10-13",    # Maturity 13-Oct-2027 (Valuation/Expiration 11-Oct-2027)
        "first_autocall_date": "2027-01-12",  # COUPON-SCHEDULE ANCHOR (first coupon 12-Nov-2026); true first autocall Obs 1 = 11-Jan-2027
        "autocall_freq": "Autocall monthly from Observation Date 1 (11-Jan-2027) through Obs 9 (09-Sep-2027); coupon periods 1–2 (Nov/Dec 2026) are NON-CALL. KO at 95% of initial.",
        "ki_type": "European — KI at 65% of initial, checked ONLY at Final Valuation (11-Oct-2027); Put Strike at 75%",
        "underlyings": [
            {"ticker": "HDB", "name": "HDFC Bank ADR",  "initial": 23.27, "ki_pct": 65, "strike_pct": 75, "ac_pct": 95, "currency": "USD"},
            {"ticker": "IBN", "name": "ICICI Bank ADR", "initial": 27.94, "ki_pct": 65, "strike_pct": 75, "ac_pct": 95, "currency": "USD"},
        ],
        "coupons_received": [
            {"date": "2026-11-12", "amount_usd": 1666.67, "note": "Period 1 — BOS export 13 Nov 2026 (confirms 10% p.a. on $200k)"},
        ],
    },
    {
        "id": "c_blk_bx",
        "name": "Financials Worst-of FCN (Citi/BlackRock/Blackstone)",
        "issuer": "OCBC (ISIN: XS3523713942, Aa1/AA-/AA-)",
        "notional_usd": 100_000,
        "coupon_monthly_pct": 1.0083,       # fixed rate 1.0083%/month
        "coupon_annual_pct": 12.10,         # 1.0083% × 12
        "issue_date": "2026-10-22",
        "maturity_date": "2027-10-26",      # Cash Settlement Date (Final Valuation 22-Oct-2027)
        "first_autocall_date": "2027-01-25",  # COUPON-SCHEDULE ANCHOR (first coupon 25-Nov-2026); true first autocall VD6 = 22-Apr-2027
        "autocall_freq": "Autocall from Valuation Date 6 (22-Apr-2027) monthly to maturity; Valuation Dates 1–5 (Nov 2026–Mar 2027) are NON-CALL. Trigger 95% of initial.",
        "ki_type": "European — KI at 70% of initial, checked ONLY at Final Valuation (22-Oct-2027); Put Strike at 75%",
        "underlyings": [
            {"ticker": "C",   "name": "Citigroup Inc",  "initial": 126.73,   "ki_pct": 70, "strike_pct": 75, "ac_pct": 95, "currency": "USD"},
            {"ticker": "BLK", "name": "BlackRock Inc",  "initial": 1055.96,  "ki_pct": 70, "strike_pct": 75, "ac_pct": 95, "currency": "USD"},
            {"ticker": "BX",  "name": "Blackstone Inc", "initial": 110.45,   "ki_pct": 70, "strike_pct": 75, "ac_pct": 95, "currency": "USD"},
        ],
        "coupons_received": [
            {"date": "2026-11-25", "amount_usd": 1008.30, "note": "Period 1 — BOS export 30 Nov 2026"},
        ],
    },
    {
        "id": "asml_mrvl_tsm",
        "name": "Semiconductor Worst-of FCN #2 (ASML/Marvell/TSM)",
        "issuer": "Goldman Sachs Bank Europe SE (ISIN: XS3503484415, A+/A1/AA-)",
        "notional_usd": 100_000,
        "coupon_monthly_pct": 0.9233,       # 11.08% p.a. ÷ 12
        "coupon_annual_pct": 11.08,
        "issue_date": "2026-10-26",
        "maturity_date": "2027-10-28",      # Maturity 28-Oct-2027 (Valuation/Expiration 26-Oct-2027)
        "first_autocall_date": "2027-02-01",  # COUPON-SCHEDULE ANCHOR (first coupon 1-Dec-2026); true first autocall Obs 1 = 26-Apr-2027
        "autocall_freq": "Autocall monthly from Observation Date 1 (26-Apr-2027) through Obs 6 (27-Sep-2027); coupon periods 1–5 are NON-CALL. KO at 95% of initial.",
        "ki_type": "European — KI at 50% of initial, checked ONLY at Final Valuation (26-Oct-2027); Put Strike at 55%",
        "underlyings": [
            {"ticker": "ASML", "name": "ASML Holding NV",          "initial": 1783.55, "ki_pct": 50, "strike_pct": 55, "ac_pct": 95, "currency": "USD"},
            {"ticker": "MRVL", "name": "Marvell Technology",       "initial": 274.71,  "ki_pct": 50, "strike_pct": 55, "ac_pct": 95, "currency": "USD"},
            {"ticker": "TSM",  "name": "Taiwan Semiconductor (ADR)","initial": 454.00,  "ki_pct": 50, "strike_pct": 55, "ac_pct": 95, "currency": "USD"},
        ],
        "coupons_received": [],
    },

    {
        "id": "jnj_lly_tmo_csi",
        "name": "Healthcare Worst-of FCN #2 (JNJ/LLY/TMO)",
        "issuer": "CSI Financial Products / CITIC Securities grtr (ISIN: XS3536160487, A-/BBB+)",
        "notional_usd": 100_000,
        "coupon_monthly_pct": 0.9283,       # 11.14% p.a. ÷ 12 (coupon barrier 0% — unconditional)
        "coupon_annual_pct": 11.14,
        "issue_date": "2026-11-23",
        "maturity_date": "2027-12-08",      # Maturity (Final Valuation 1-Dec-2027)
        "first_autocall_date": "2027-03-04",  # COUPON-SCHEDULE ANCHOR (first coupon 4-Jan-2027); true first autocall KO Obs 1 = 01-Jun-2027
        "autocall_freq": "Autocall (KO) from Observation 1 (01-Jun-2027) monthly through 01-Dec-2027; coupon periods Jan–May 2027 are NON-CALL. KO at 95% of initial.",
        "ki_type": "American — Knock-in at 65% of initial (monitored during term). If KI occurs AND worst-of < 75% strike at Final Valuation → physical delivery of worst share; Put Strike at 75%.",
        "underlyings": [
            {"ticker": "JNJ", "name": "Johnson & Johnson",             "initial": 289.25,   "ki_pct": 65, "strike_pct": 75, "ac_pct": 95, "currency": "USD"},
            {"ticker": "LLY", "name": "Eli Lilly & Co",                "initial": 1455.00,  "ki_pct": 65, "strike_pct": 75, "ac_pct": 95, "currency": "USD"},
            {"ticker": "TMO", "name": "Thermo Fisher Scientific Inc",  "initial": 699.08,   "ki_pct": 65, "strike_pct": 75, "ac_pct": 95, "currency": "USD"},
        ],
        "coupons_received": [],
    },

    {
        "id": "aal_nem_b_2",
        "name": "Gold Miners Worst-of FCN #2 (Anglo/Newmont/Barrick)",
        "issuer": "HSBC Bank plc (ISIN: XS3495027552, A+/A1/AA)",
        "notional_usd": 100_000,
        "coupon_monthly_pct": 0.98,         # 11.76% p.a. × 1/12 (Maxi Autocallable FCN)
        "coupon_annual_pct": 11.76,
        "issue_date": "2026-12-01",
        "maturity_date": "2027-12-03",      # Maturity 3-Dec-2027 (Final Valuation 1-Dec-2027)
        "first_autocall_date": "2027-03-06",  # COUPON-SCHEDULE ANCHOR (first coupon 6-Jan-2027); true first autocall AC Obs 1 = 01-Jun-2027
        "autocall_freq": "Autocall from Autocall Valuation 1 (01-Jun-2027) monthly through 01-Dec-2027; coupon periods Jan–May 2027 are NON-CALL. KO at 95% of initial.",
        "ki_type": "European — KI (Barrier) at 60% of initial; checked at Final Valuation (01-Dec-2027). Strike at 70%. Principal at risk only if worst-of < barrier.",
        "underlyings": [
            {"ticker": "AAL.L", "name": "Anglo American PLC",  "initial": 3725.00, "ki_pct": 60, "strike_pct": 70, "ac_pct": 95, "currency": "GBP"},  # £37.25 in pence (yfinance GBp)
            {"ticker": "NEM",   "name": "Newmont Corporation", "initial": 111.67,  "ki_pct": 60, "strike_pct": 70, "ac_pct": 95, "currency": "USD"},
            {"ticker": "B",     "name": "Barrick Mining Corp", "initial": 37.05,   "ki_pct": 60, "strike_pct": 70, "ac_pct": 95, "currency": "USD"},
        ],
        "coupons_received": [],
    },

    {
        "id": "dia_qqq_spy_csi",
        "name": "US Index Worst-of FCN #2 (DIA/QQQ/SPY)",
        "issuer": "CSI Financial Products / CITIC Securities grtr (ISIN: XS3536146148, A-/BBB+)",
        "notional_usd": 125_000,
        "coupon_monthly_pct": 0.8040,       # 9.648% p.a. ÷ 12 (coupon barrier 0% — unconditional)
        "coupon_annual_pct": 9.648,
        "issue_date": "2026-11-25",
        "maturity_date": "2027-12-10",      # Maturity (Final Valuation 3-Dec-2027)
        "first_autocall_date": "2027-03-04",  # COUPON-SCHEDULE ANCHOR (first coupon 4-Jan-2027); true first autocall KO Obs 1 = 03-Jun-2027
        "autocall_freq": "Autocall (KO) from Observation 1 (03-Jun-2027) monthly through 03-Dec-2027; coupon periods Jan–May 2027 are NON-CALL. KO at 95% of initial.",
        "ki_type": "American — Knock-in at 80% of initial (monitored during term). If KI occurs AND worst-of < 85% strike at Final Valuation → physical delivery of worst share; Put Strike at 85%.",
        "underlyings": [
            {"ticker": "DIA", "name": "SPDR Dow Jones Industrial ETF", "initial": 505.60,  "ki_pct": 80, "strike_pct": 85, "ac_pct": 95, "currency": "USD"},
            {"ticker": "QQQ", "name": "Invesco QQQ Trust",             "initial": 661.03,  "ki_pct": 80, "strike_pct": 85, "ac_pct": 95, "currency": "USD"},
            {"ticker": "SPY", "name": "SPDR S&P 500 ETF Trust",        "initial": 733.35,  "ki_pct": 80, "strike_pct": 85, "ac_pct": 95, "currency": "USD"},
        ],
        "coupons_received": [],
    },

    {
        "id": "dia_qqq_spy_csi_2",
        "name": "US Index Worst-of FCN #3 (DIA/QQQ/SPY)",
        "issuer": "CSI Financial Products / CITIC Securities grtr (ISIN: XS3536113486, A-/BBB+)",
        "notional_usd": 100_000,
        "coupon_monthly_pct": 0.8517,       # 10.22% p.a. ÷ 12 (coupon barrier 0% — unconditional)
        "coupon_annual_pct": 10.22,
        "issue_date": "2026-12-04",
        "maturity_date": "2027-12-20",      # Maturity (Final Valuation 13-Dec-2027)
        "first_autocall_date": "2027-03-11",  # COUPON-SCHEDULE ANCHOR (first coupon 11-Jan-2027); true first autocall KO Obs 1 = 11-Jun-2027
        "autocall_freq": "Autocall (KO) from Observation 1 (11-Jun-2027) monthly through 13-Dec-2027; coupon periods Jan–May 2027 are NON-CALL. KO at 98% of initial.",
        "ki_type": "American — Knock-in at 75% of initial (monitored during term). If KI occurs AND worst-of < 85% strike at Final Valuation → physical delivery; Put Strike at 85%.",
        "underlyings": [
            {"ticker": "DIA", "name": "SPDR Dow Jones Industrial ETF", "initial": 506.66,  "ki_pct": 75, "strike_pct": 85, "ac_pct": 98, "currency": "USD"},
            {"ticker": "QQQ", "name": "Invesco QQQ Trust",             "initial": 645.48,  "ki_pct": 75, "strike_pct": 85, "ac_pct": 98, "currency": "USD"},
            {"ticker": "SPY", "name": "SPDR S&P 500 ETF Trust",        "initial": 725.86,  "ki_pct": 75, "strike_pct": 85, "ac_pct": 98, "currency": "USD"},
        ],
        "coupons_received": [],
    },

    # ── 21. Memory Worst-of FCN — SanDisk / SK Hynix  (Citi, XS3446114244) ──
    # Term sheet 24-Sep-2026 (Citigroup Global Markets). 6-month Fixed Coupon Autocall Note.
    # Trade/Strike 24-Sep-2026; issue 08-Oct-2026; Final Valuation 08-Apr-2027; maturity 12-Apr-2027.
    # Coupon 1.1283% per month = 13.54% p.a. ($1,128.30/month). Autocall barrier 85% (LOW — redeems easily).
    # Autocall observed from 08-Jan-2027 (Obs 3) → Periods 1–2 (Nov, Dec) are NON-CALL.
    # KI 50% European (Final Valuation Date only); Strike 60%. SanDisk = SNDK, SK Hynix = SKHY (ADR).
    {
        "id": "skhy_sndk",
        "name": "Memory Worst-of FCN (SanDisk/SK Hynix)",
        "issuer": "Citi (ISIN: XS3446114244)",
        "notional_usd": 100_000,
        "coupon_monthly_pct": 1.1283,   # 1.1283% per period
        "coupon_annual_pct": 13.54,     # ≈ 1.1283% × 12
        "issue_date": "2026-10-08",
        "maturity_date": "2027-04-12",
        "first_autocall_date": "2027-01-08",  # Obs 3 — first autocall (also coupon anchor: first coupon 08-Nov-2026); Periods 1–2 non-call
        "autocall_freq": "Monthly autocall from 08-Jan-2027 (Obs 3); Periods 1–2 NON-CALL; barrier 85%",
        "ki_type": "European — KI at 50% of initial; checked ONLY at Final Valuation Date (08-Apr-2027); Strike at 60%",
        "underlyings": [
            {"ticker": "SNDK", "name": "SanDisk Corporation", "initial": 223.2125, "ki_pct": 50, "strike_pct": 60, "ac_pct": 85, "currency": "USD"},  # SPLIT-ADJUSTED: term-sheet initial $1,785.70 ÷ 8 (8-for-1 forward split eff. ~20-Nov-2026) to match post-split live price
            {"ticker": "SKHY", "name": "SK Hynix Inc (ADR)",  "initial": 185.60,  "ki_pct": 50, "strike_pct": 60, "ac_pct": 85, "currency": "USD"},
        ],
        "coupons_received": [
            {"date": "2026-11-12", "amount_usd": 1128.33, "note": "Period 1 — BOS export 13 Nov 2026"},
        ],
    },

    # ── 22. China Tech Worst-of FCN — Alibaba / Tencent / BYD  (Barclays, XS3213039608) ──
    # Term sheet 25-Sep-2026 (Barclays Bank PLC). Periodic Callable Fixed Coupon, European KI. HK-listed (HKD).
    # Trade/Initial Valuation 25-Sep-2026; issue 09-Oct-2026; Final Valuation 11-Oct-2027; Redemption 13-Oct-2027.
    # Coupon 0.9592% per period ($959.20/month; 11.51% p.a.). Autocall trigger 85% (LOW).
    # Specified Early Redemption from the 6th Interest Valuation Date (09-Apr-2027) → Periods 1–5 are NON-CALL.
    # KI 60% European (Final Valuation Date only); Strike 70%.
    # first_autocall_date = coupon-schedule anchor (first coupon 09-Nov-2026); true autocall 09-Apr-2027 (Obs 6).
    {
        "id": "baba_tcehy_byd",
        "name": "China Tech Worst-of FCN (Alibaba/Tencent/BYD)",
        "issuer": "Barclays Bank PLC (ISIN: XS3213039608, A1/A+/AA-)",
        "notional_usd": 100_000,
        "coupon_monthly_pct": 0.9592,   # 0.9592% per period
        "coupon_annual_pct": 11.51,     # 0.9592% × 12
        "issue_date": "2026-10-09",
        "maturity_date": "2027-10-13",  # Redemption Date (2 biz days after Final Valuation 11-Oct-2027)
        "first_autocall_date": "2027-01-09",  # COUPON-SCHEDULE ANCHOR (first coupon 09-Nov-2026); true autocall 09-Apr-2027 (Obs 6)
        "autocall_freq": "Autocall from Obs 6 (09-Apr-2027) to maturity; Periods 1–5 NON-CALL; trigger 85%",
        "ki_type": "European — KI at 60% of initial; checked ONLY at Final Valuation Date (11-Oct-2027); Strike at 70%",
        "underlyings": [
            {"ticker": "9988.HK", "name": "Alibaba Group (HK)",    "initial": 107.70, "ki_pct": 60, "strike_pct": 70, "ac_pct": 85, "currency": "HKD"},
            {"ticker": "0700.HK", "name": "Tencent Holdings (HK)", "initial": 434.20, "ki_pct": 60, "strike_pct": 70, "ac_pct": 85, "currency": "HKD"},
            {"ticker": "1211.HK", "name": "BYD Company (HK)",      "initial": 77.50,  "ki_pct": 60, "strike_pct": 70, "ac_pct": 85, "currency": "HKD"},
        ],
        "coupons_received": [
            {"date": "2026-11-12", "amount_usd": 959.20, "note": "Period 1 — BOS export 13 Nov 2026"},
        ],
    },
]

# ─── Bond / AT1 Positions ─────────────────────────────────────────────────────
BOND_POSITIONS = [
    {
        "id": "ubs_at1",
        "name": "UBS AT1 Perpetual Bond",
        "description": "UBSG 7.125 Perp '32 FRN",
        "isin": "CH1522231294",
        "issuer": "UBS Group AG (Aa3 / A+ / AA)",
        "type": "AT1 / Additional Tier 1 (CoCo)",
        "notional": 250_000,
        "currency": "AUD",
        "coupon_annual_pct": 7.125,
        "purchase_price_pct": 99.75,
        "purchase_date": "2026-06-10",
        "first_call_date": "2032-01-01",  # approximate
        "risks": [
            "Coupon can be cancelled at any time without triggering default",
            "Bond can be written down to zero if UBS CET1 falls below regulatory trigger",
            "Perpetual instrument — no guaranteed redemption date",
            "Subordinated: near bottom of capital stack in liquidation",
        ],
        "coupon_freq": "Semi-annual",
        "coupons_received": [
            {"date": "2026-08-13", "amount_aud": 8906.25, "note": "Semi-annual coupon (7.125% × A$250k ÷ 2) — BOS transactions 13 Aug 2026; paid to AUD account"},
        ],
    },
]

# ─── Direct Holdings (ETFs, stocks, bond funds) ──────────────────────────────
# Bond funds use ISIN as ticker — yfinance won't find them, so they always
# fall back to MANUAL_PRICES. Update the NAV there after each BOS statement.
DIRECT_HOLDINGS = [
    {
        "id": "gld",
        "name": "SPDR Gold Shares ETF",
        "ticker": "GLD",
        "isin": "US78463V1070",
        "shares": 57,
        "purchase_price": 434.7778,
        "currency": "USD",
    },
    {
        "id": "avgo_shares",
        "name": "Broadcom Inc (accumulator delivery)",
        "ticker": "AVGO",
        "isin": "US11135F1012",
        "shares": 39,
        "purchase_price": 276.4853,  # accumulator strike; 39 sh total (10 on 30 Oct + 29 at KO 12 Nov) (SYACDC2629200235)
        "currency": "USD",
        "note": "39 sh from Broadcom Accumulator (SYACDC2629200235): 10 delivered 30 Oct + 29 at KO 12 Nov 2026 (ref spot $364.36 vs barrier $355.7715)",
    },
    {
        "id": "hdb_shares",
        "name": "HDFC Bank ADR (accumulator delivery)",
        "ticker": "HDB",
        "isin": "US40415F1012",
        "shares": 780,
        "purchase_price": 20.4617,   # accumulator strike; 780 sh total (200 on 30 Oct + 580 at KO 6 Nov) @ strike $20.4617
        "currency": "USD",
        "note": "780 sh from HDB Accumulator (SYACDC2629200026): 200 delivered 30 Oct + 580 at KO 6 Nov 2026 (ref spot $25.14 vs barrier $24.8955)",
    },
    # NOTE: GLD accumulator (SYACDC2628500014) is still ACTIVE — its delivered shares are valued by the
    # daily accumulator model (_shares_accumulated), NOT listed here, to avoid double-counting. They will
    # be added to Direct Holdings only if/when that accumulator knocks out. Same for AVGO & GOOGL#4 accums.
    {
        "id": "oih",
        "name": "VanEck Oil Services ETF",
        "ticker": "OIH",
        "isin": "US92189H6071",
        "shares": 57,
        "purchase_price": 440.5664,
        "currency": "USD",
    },
    # ── Bond Funds (Man Group) ────────────────────────────────────────────────
    # No exchange listing — NAV updated manually from BOS statements.
    # manual_price_only=True excludes these from yfinance fetch; MANUAL_PRICES
    # is always re-merged into the cache after every live price refresh.
    {
        "id": "man_dyna_inc",
        "name": "Man Dynamic Income Fund (Bond Fund)",
        "ticker": "IE00039W6MB8",   # ISIN used as price-dict key
        "isin": "IE00039W6MB8",
        "shares": 1_480,            # 990 units (26 May) + 490 units (4 Jun) confirmed BOS statement
        "purchase_price": 102.00,   # blended avg: ($101,059.89 + $49,900.77) / 1,480
        "currency": "USD",
        "manual_price_only": True,
        "dividends_received": [
            {"date": "2026-06-10", "amount_usd": 524.70, "note": "Jun distribution (DIARSC2615690480 — BOS ad-hoc statement)"},
            {"date": "2026-07-09", "amount_usd": 888.00, "note": "Jul distribution (DIARSC2618741318 — BOS ad-hoc statement)"},
            {"date": "2026-08-12", "amount_usd": 858.40, "note": "Aug distribution (BOS transactions 12 Aug 2026)"},
            {"date": "2026-09-09", "amount_usd": 784.40, "note": "Sep distribution (BOS export 19 Sep 2026)"},
            {"date": "2026-10-09", "amount_usd": 917.60, "note": "Oct distribution (DIARSC2627997720 — BOS export 16 Oct 2026)"},
        ],
    },
    {
        "id": "man_em_mkt_cor",
        "name": "Man Global InvGrade Opportunities Fund (Bond Fund)",
        "ticker": "IE000KEXCUV1",   # ISIN used as price-dict key
        "isin": "IE000KEXCUV1",
        "shares": 880,
        "purchase_price": 113.0190,
        "currency": "USD",
        "manual_price_only": True,
        "dividends_received": [
            {"date": "2026-06-10", "amount_usd": 457.60, "note": "Jun distribution (DIARSC2615518074 — BOS ad-hoc statement)"},
            {"date": "2026-07-09", "amount_usd": 528.00, "note": "Jul distribution (DIARSC2618794052 — BOS ad-hoc statement)"},
            {"date": "2026-08-12", "amount_usd": 492.80, "note": "Aug distribution (BOS transactions 12 Aug 2026)"},
            {"date": "2026-09-09", "amount_usd": 466.40, "note": "Sep distribution (BOS export 19 Sep 2026)"},
            {"date": "2026-10-09", "amount_usd": 545.60, "note": "Oct distribution (DIARSC2627918979 — BOS export 16 Oct 2026)"},
        ],
    },
    {
        "id": "shld",
        "name": "Global X Defense Tech ETF",
        "ticker": "SHLD",
        "isin": "US37960A5294",
        "shares": 390,
        "purchase_price": 62.0746,  # $24,209.09 total settled / 390 sh (incl. $239.69 commission; matches BOS unit cost)
        "currency": "USD",
        "dividends_received": [
            {"date": "2026-07-07", "amount_usd": 50.95, "note": "Dividend (DIARSC2618009010 — BOS 10 Jul report)"},
        ],
    },
    {
        "id": "msft",
        "name": "Microsoft Corporation",
        "ticker": "MSFT",
        "isin": "US5949181045",
        "shares": 65,
        "purchase_price": 380.0125,  # net $24,700.81 / 65 shares (incl. $244.56 commission); trade 29 Jun 2026
        "currency": "USD",
        "dividends_received": [
            {"date": "2026-09-10", "amount_usd": 41.40, "note": "Q1 dividend — 65 sh (BOS export 19 Sep 2026)"},
        ],
    },
    {
        "id": "smci",
        "name": "Super Micro Computer Inc",
        "ticker": "SMCI",
        "isin": "US86800U3023",
        "shares": 135,
        "purchase_price": 41.1615,   # net $5,556.80 / 135 sh (trade $39.68 + $200 commission); trade 08 Sep 2026
        "currency": "USD",
    },
    # ── Accumulator Deliveries (equity received from KO'd accumulators) ──────
    {
        "id": "googl_shares",
        "name": "Alphabet Inc Class A (accumulator deliveries)",
        "ticker": "GOOGL",
        "isin": "US02079K3059",
        "shares": 76,
        "purchase_price": 289.2097,  # blended: 38@$298.1035 (#1) + 18@$285.2599 (#2) + 20@$275.8665 (#3: 10 on 8 Oct + 10 KO 13 Oct) = $21,979.94 / 76
        "currency": "USD",
        "note": "38 sh GOOGL Accu #1 (KO 20 Jun) + 18 sh Accu #2 (KO 29 Jun) + 20 sh Accu #3 (10 on 8 Oct + 10 KO 13 Oct 2026, SYACDC2626800017)",
        "dividends_received": [
            {"date": "2026-09-14", "amount_usd": 8.62, "note": "Q3 dividend — 56 sh (BOS export 19 Sep 2026)"},
        ],
    },
    {
        "id": "lly_shares",
        "name": "Eli Lilly and Company (accumulator delivery)",
        "ticker": "LLY",
        "isin": "US5324571083",
        "shares": 39,
        "purchase_price": 919.7458,  # full guaranteed period (24 Jun–17 Aug) delivered in one batch on KO date; $35,870.09 total
        "currency": "USD",
        "note": "Guaranteed period delivery from LLY Accu (KO 24 Jun 2026); confirmed BOS 30 Jun statement",
        "dividends_received": [
            {"date": "2026-09-10", "amount_usd": 47.23, "note": "Q3 dividend — 39 sh (BOS export 19 Sep 2026)"},
        ],
    },
    {
        "id": "meta_shares",
        "name": "Meta Platforms Class A (accumulator delivery)",
        "ticker": "META",
        "isin": "US30303M1027",
        "shares": 38,
        "purchase_price": 464.0166,  # strike price = cost basis; total $17,632.63 (SCTRSC2618361926)
        "currency": "USD",
        "note": "38 sh from META Accu (KO 1 Jul 2026, close $612.91 vs barrier $590.0458); guaranteed period 18 Jun–13 Aug 2026",
        "dividends_received": [
            {"date": "2026-09-28", "amount_usd": 28.30, "note": "Q3 dividend — 77 sh total (BOS export 29 Sep 2026)"},
        ],
    },
    {
        "id": "meta_shares_2",
        "name": "Meta Platforms Class A (accumulator #2 delivery)",
        "ticker": "META",
        "isin": "US30303M1027",
        "shares": 39,
        "purchase_price": 454.8199,  # strike = cost basis; 39 guaranteed-period sh total $17,737.98 (value 27 Aug)
        "currency": "USD",
        "note": "39 sh from META Accu #2 (KO 26 Aug 2026, close $578.77 vs barrier $574.1295); guaranteed period 21 Aug–16 Oct 2026",
    },
    # SPY Accumulator KO'd 4 Aug 2026 (close $771.33 vs barrier $765.261) → shares settled to equity here.
    {
        "id": "spy_shares",
        "name": "SPDR S&P 500 ETF (accumulator delivery)",
        "ticker": "SPY",
        "isin": "US78462F1030",
        "shares": 35,
        "purchase_price": 621.8289,  # avg strike; 35 sh total $21,764.01 (9@25Jun + 9@9Jul + 10@23Jul + 7@4Aug)
        "currency": "USD",
        "note": "35 sh from SPY Accu (KO 4 Aug 2026, close $771.33 vs barrier $765.261); guaranteed period ended 9 Jul 2026",
        "dividends_received": [
            {"date": "2026-10-30", "amount_usd": 46.28, "note": "Q dividend — 35 sh (DIARSC2626485020 — BOS export 11 Nov 2026)"},
        ],
    },
    # QQQ Accumulator KO'd 5 Oct 2026 (close $756.20 vs barrier $753.816) → shares settled to equity here.
    {
        "id": "qqq_shares",
        "name": "Invesco QQQ Trust (accumulator delivery)",
        "ticker": "QQQ",
        "isin": "US46090E1038",
        "shares": 81,
        "purchase_price": 573.977,   # strike; 81 sh total $46,492.13 (9@22Jun +9@6Jul +10@20Jul +10@3Aug +10@17Aug +10@31Aug +9@14Sep +10@28Sep +4@5Oct)
        "currency": "USD",
        "note": "81 sh from QQQ Accu (KO 5 Oct 2026, close $756.20 vs barrier $753.816); guaranteed period ended 3 Aug 2026",
    },
    {
        "id": "polar_cap_tech",
        "name": "Polar Capital Global Technology Fund (Dist - Cash)",
        "ticker": "IE00B433M743",   # ISIN used as price-dict key
        "isin": "IE00B433M743",
        "shares": 172.066,          # units purchased 30 Jun 2026 (value date 2 Jul 2026)
        "purchase_price": 290.5861, # $50,000 total settled / 172.066 units (incl. $248.76 commission; matches BOS unit cost)
        "currency": "USD",
        "manual_price_only": True,  # OTC fund — no yfinance listing; update NAV from BOS statements
    },
]

# ─── Accumulator Positions ────────────────────────────────────────────────────
ACCUMULATOR_POSITIONS = [
    # QQQ Accumulator — HSBC, trade date 8 Jun 2026 (RFQ 177315642). 24M, bi-weekly, 501 days, leverage.
    # Exec spot 717.92; Strike 573.977 (79.95%); KO 753.816 (105% of initial). Daily shares 1.
    {
        "id": "qqq_accumulator",
        "name": "QQQ Accumulator",
        "issuer": "HSBC (RFQ: 177315642)",
        "underlying_ticker": "QQQ",
        "underlying_name": "Invesco QQQ Trust Series 1",
        "start_date": "2026-06-08",
        "end_date": "2028-06-05",           # 24M tenor (501 days)
        "strike_price": 573.977,            # 79.95% of exec spot 717.92
        "knockout_price": 753.816,          # 105% of exec spot 717.92
        "guaranteed_end": "2026-08-03",     # 8 weeks guaranteed
        "shares_per_day": 1,
        "leverage_below_strike": 2,
        "settled": True,   # KNOCKED OUT 5 Oct 2026 (QQQ close 756.20 >= barrier 753.816); 81 sh delivered -> qqq_shares in DIRECT_HOLDINGS
        "event_acked": True,  # 81 shares settled to Direct Holdings — clear from dashboard banner
    },
    # SPY Accumulator — HSBC, trade date 11 Jun 2026
    # KO'd 4 Aug 2026 — SPY closed $771.33 vs KO barrier $765.261 (guaranteed period already ended 9 Jul).
    # SETTLED: 35 shares accumulated @ strike $621.829 delivered; now in DIRECT_HOLDINGS as spy_shares.
    {
        "id": "spy_accumulator",
        "name": "SPY Accumulator",
        "issuer": "HSBC (RFQ: 178043082)",
        "underlying_ticker": "SPY",
        "underlying_name": "SPDR S&P 500 ETF Trust",
        "start_date": "2026-06-11",
        "end_date": "2028-05-11",           # confirmed from BOS statement (SYACDC2616300154)
        "strike_price": 621.8292,           # 85.32% of spot 728.82
        "knockout_price": 765.2610,         # 105.00% of spot 728.82
        "guaranteed_end": "2026-07-09",     # 4 weeks guaranteed
        "shares_per_day": 1,
        "leverage_below_strike": 2,
        "settled": True,                    # KO'd 4 Aug 2026; 35 shares delivered, tracked in DIRECT_HOLDINGS
        "shares_delivered": 35,             # 9 (25 Jun) + 9 (9 Jul) + 10 (23 Jul) + 7 (4 Aug); confirm final count vs BOS closure statement
    },
    # GOOGL Accumulator — MS, trade date 11 Jun 2026
    # SETTLED: 38 shares delivered (lump sum on KO date); now in DIRECT_HOLDINGS as part of 56 GOOGL shares
    {
        "id": "googl_accumulator",
        "name": "GOOGL Accumulator",
        "issuer": "Morgan Stanley (RFQ: 178043904)",
        "underlying_ticker": "GOOGL",
        "underlying_name": "Alphabet Inc",
        "start_date": "2026-06-11",
        "end_date": "2028-05-11",           # confirmed from BOS statement (SYACDC2616300192)
        "strike_price": 298.1035,           # 83.65% of spot 356.37
        "knockout_price": 367.0611,         # 103.00% of spot 356.37
        "guaranteed_end": "2026-08-06",     # 8 weeks guaranteed
        "shares_per_day": 1,
        "leverage_below_strike": 2,
        "settled": True,                    # all 38 shares delivered; tracked in DIRECT_HOLDINGS
        "shares_delivered": 38,             # confirmed BOS 30 Jun 2026 statement
    },
    # META Accumulator — Bank of Singapore, trade date 18 Jun 2026 (SYACDC2617000116)
    # SETTLED: 38 shares delivered (lump sum on KO date 1 Jul); now in DIRECT_HOLDINGS as meta_shares
    # KO'd at $612.91 vs barrier $590.0458 on 1 Jul 2026
    {
        "id": "meta_accumulator",
        "name": "META Accumulator",
        "issuer": "Bank of Singapore (SYACDC2617000116)",
        "underlying_ticker": "META",
        "underlying_name": "Meta Platforms Ord Shs Class A",
        "start_date": "2026-06-22",         # effective date
        "end_date": "2028-05-18",           # last period end date (482 fixing dates)
        "strike_price": 464.0166,           # 81% of spot 572.86
        "knockout_price": 590.0458,         # 103% of spot 572.86
        "guaranteed_end": "2026-08-13",     # guaranteed period: 18 Jun – 13 Aug 2026
        "shares_per_day": 1,
        "leverage_below_strike": 2,
        "settled": True,                    # all 38 shares delivered; tracked in DIRECT_HOLDINGS
        "shares_delivered": 38,             # confirmed BOS transaction report 3 Jul 2026 (SCTRSC2618361926)
    },
    # GOOGL Accumulator #2 — Bank of Singapore, trade date 29 Jun 2026 (SYACDC2618100004)
    # KO'd on trade date itself — GOOGL closed $353.65 vs KO barrier $352.7647
    # SETTLED: 18 guaranteed shares delivered in lump sum on 29 Jun; now in DIRECT_HOLDINGS as part of 56 GOOGL shares
    {
        "id": "googl_accumulator_2",
        "name": "GOOGL Accumulator #2",
        "issuer": "Bank of Singapore (SYACDC2618100004)",
        "underlying_ticker": "GOOGL",
        "underlying_name": "Alphabet Inc Class A",
        "start_date": "2026-06-30",         # effective date
        "end_date": "2027-06-28",           # 250 fixing dates from derivative closure doc (KO'd day 1, moot)
        "strike_price": 285.2599,           # 83.29% of spot $342.49
        "knockout_price": 352.7647,         # 103% of spot $342.49
        "guaranteed_end": "2026-07-13",     # guaranteed period: 29 Jun – 13 Jul 2026
        "shares_per_day": 2,
        "leverage_below_strike": 2,
        "settled": True,                    # all 18 shares delivered in one lump sum; tracked in DIRECT_HOLDINGS
        "shares_delivered": 18,             # confirmed BOS 30 Jun 2026 statement ($5,134.68 debit)
    },
    # LLY Accumulator — Bank of Singapore, trade date 22 Jun 2026 (SYACDC2617400100)
    # SETTLED: 39 shares (full guaranteed period 24 Jun–17 Aug) delivered as lump sum on KO date; now in DIRECT_HOLDINGS
    {
        "id": "lly_accumulator",
        "name": "LLY Accumulator",
        "issuer": "Bank of Singapore (SYACDC2617400100)",
        "underlying_ticker": "LLY",
        "underlying_name": "Eli Lilly and Co",
        "start_date": "2026-06-23",         # effective date
        "end_date": "2028-05-22",           # period 50 end date (483 fixing dates)
        "strike_price": 919.746,            # 82.86% of spot $1,110
        "knockout_price": 1143.30,          # 103% of spot $1,110
        "guaranteed_end": "2026-08-17",     # guaranteed period: 22 Jun – 17 Aug 2026
        "shares_per_day": 1,
        "leverage_below_strike": 2,
        "settled": True,                    # all 39 shares delivered in one lump sum; tracked in DIRECT_HOLDINGS
        "shares_delivered": 39,             # confirmed BOS 30 Jun 2026 statement ($35,870.09 total)
    },
    # META Accumulator #2 — Bank of Singapore, trade date 21 Aug 2026 (SYACDC2623600208)
    # Boosted Knock-Out Discount Accumulator (Guaranteed Period). 318 fixing dates over 33 periods.
    # Notional $173,879.22 (boosted $347,758.44). 1 share/fixing, 2 boosted (below strike). ACTIVE.
    {
        "id": "meta_accumulator_2",
        "name": "META Accumulator #2",
        "issuer": "Bank of Singapore (SYACDC2623600208)",
        "underlying_ticker": "META",
        "underlying_name": "Meta Platforms Ord Shs Class A",
        "start_date": "2026-08-24",         # effective date (trade 21 Aug 2026)
        "end_date": "2027-11-26",           # period 33 end date (318 fixing dates)
        "strike_price": 454.8199,           # 83.18% of spot 546.79
        "knockout_price": 574.1295,         # 105% of spot 546.79
        "guaranteed_end": "2026-10-16",     # guaranteed period: 21 Aug – 16 Oct 2026
        "shares_per_day": 1,
        "leverage_below_strike": 2,
        "settled": True,                    # KO'd 26 Aug 2026 (META close $578.77 >= $574.1295); 39 guaranteed-period shares delivered
        "shares_delivered": 39,             # full guaranteed-period delivery at strike $454.82 ($17,737.98, value 27 Aug)
    },
    # GOOGL Accumulator #3 — Bank of Singapore, trade date 24 Sep 2026 (SYACDC2626800017)
    # Boosted Knock-Out Discount Accumulator (Guaranteed Period). 376 fixing dates over 39 periods.
    # Notional $126,602.96 (boosted $253,205.92). 1 share/fixing, 2 boosted (below strike). ACTIVE.
    {
        "id": "googl_accumulator_3",
        "name": "GOOGL Accumulator #3",
        "issuer": "Bank of Singapore (SYACDC2626800017)",
        "underlying_ticker": "GOOGL",
        "underlying_name": "Alphabet Inc-CL A",
        "start_date": "2026-09-25",         # effective date (trade 24 Sep 2026)
        "end_date": "2028-03-24",           # period 39 settlement date (376 fixing dates)
        "strike_price": 275.8665,           # 81.93% of spot 336.71
        "knockout_price": 353.5455,         # 105% of spot 336.71
        "guaranteed_end": "2026-10-22",     # guaranteed period: 24 Sep – 22 Oct 2026
        "shares_per_day": 1,
        "leverage_below_strike": 2,
        "settled": True,       # KNOCKED OUT 13 Oct 2026 (ref spot 353.78 >= barrier 353.5455); 20 sh total (10 on 8 Oct + 10 at KO) -> googl_shares
        "shares_delivered": 20,
        "event_acked": True,   # 10 shares settled to Direct Holdings — clear from dashboard banner
    },
    # GLD Accumulator — Bank of Singapore, trade date 9 Oct 2026 (SYACDC2628500014)
    # Boosted Knock-Out Discount Accumulator (Guaranteed Period). 250 fixing dates over 26 periods.
    # Notional $191,990 (boosted $383,980). 2 sh/fixing, 4 boosted (below strike). ACTIVE.
    {
        "id": "gld_accumulator",
        "name": "GLD Accumulator",
        "issuer": "Bank of Singapore (SYACDC2628500014)",
        "underlying_ticker": "GLD",
        "underlying_name": "SPDR Gold Shares ETF",
        "start_date": "2026-10-12",         # effective date (trade 9 Oct 2026)
        "end_date": "2027-10-12",           # period 26 settlement date (250 fixing dates)
        "strike_price": 355.1815,           # 92.5% of spot 383.98
        "knockout_price": 403.179,          # 105% of spot 383.98
        "guaranteed_end": "2026-11-06",     # guaranteed period: 9 Oct – 6 Nov 2026
        "shares_per_day": 2,
        "leverage_below_strike": 2,
    },
    # HDB (HDFC Bank ADR) Accumulator — Bank of Singapore, trade 16 Oct 2026 (SYACDC2629200026)
    # Notional $118,550 (boosted $237,100). 20 sh/fixing, 40 boosted. 250 fixings. ACTIVE.
    {
        "id": "hdb_accumulator",
        "name": "HDFC Bank ADR Accumulator",
        "issuer": "Bank of Singapore (SYACDC2629200026)",
        "underlying_ticker": "HDB",
        "underlying_name": "HDFC Bank Ltd ADR",
        "start_date": "2026-10-19",         # effective date (trade 16 Oct 2026)
        "end_date": "2027-10-19",           # ~250 fixing dates (12M)
        "strike_price": 20.4617,            # 86.3% of spot 23.71
        "knockout_price": 24.8955,          # 105% of spot 23.71
        "guaranteed_end": "2026-12-11",     # guaranteed period: 16 Oct – 11 Dec 2026
        "shares_per_day": 20,
        "leverage_below_strike": 2,
        "settled": True,       # KNOCKED OUT 6 Nov 2026 (ref spot 25.14 >= barrier 24.8955); 580 sh accrued -> hdb_shares
        "shares_delivered": 580,
        "event_acked": True,   # 580 shares settled to Direct Holdings — clear from dashboard banner
    },
    # AVGO (Broadcom) Accumulator — Bank of Singapore, trade 16 Oct 2026 (SYACDC2629200235)
    # Notional $120,623.48 (boosted $241,246.96). 1 sh/fixing, 2 boosted. 356 fixings. ACTIVE.
    {
        "id": "avgo_accumulator",
        "name": "Broadcom Accumulator",
        "issuer": "Bank of Singapore (SYACDC2629200235)",
        "underlying_ticker": "AVGO",
        "underlying_name": "Broadcom Inc",
        "start_date": "2026-10-19",         # effective date (trade 16 Oct 2026)
        "end_date": "2028-04-19",           # ~356 fixing dates (~18M)
        "strike_price": 276.4853,           # 81.6% of spot 338.83
        "knockout_price": 355.7715,         # 105% of spot 338.83
        "guaranteed_end": "2026-12-11",     # guaranteed period: 16 Oct – 11 Dec 2026
        "shares_per_day": 1,
        "leverage_below_strike": 2,
        "settled": True,       # KNOCKED OUT 12 Nov 2026 (ref spot 364.36 >= barrier 355.7715); 39 sh total (10 on 30 Oct + 29 at KO) -> avgo_shares
        "shares_delivered": 39,
        "event_acked": True,   # 39 shares settled to Direct Holdings — clear from dashboard banner
    },
    # NVDA (NVIDIA) Accumulator — Bank of Singapore, trade 17 Nov 2026 (SYACDC2632200052)
    # Notional $138,849.88 (boosted $277,699.76). 2 sh/fixing, 4 boosted. 442 fixings. KO at 107%. ACTIVE.
    {
        "id": "nvda_accumulator",
        "name": "NVIDIA Accumulator",
        "issuer": "Bank of Singapore (SYACDC2632200052)",
        "underlying_ticker": "NVDA",
        "underlying_name": "NVIDIA Corporation",
        "start_date": "2026-11-18",         # effective date (trade 17 Nov 2026)
        "end_date": "2028-11-17",           # ~442 fixing dates (~24M)
        "strike_price": 112.9962,           # 71.94% of spot 157.07
        "knockout_price": 168.0649,         # 107% of spot 157.07
        "guaranteed_end": "2027-01-12",     # guaranteed period: 17 Nov 2026 – 12 Jan 2027
        "shares_per_day": 2,
        "leverage_below_strike": 2,
    },
    # GOOGL Accumulator #4 — Bank of Singapore, trade 23 Oct 2026 (SYACDC2629900060)
    # Notional $120,375 (boosted $240,750). 1 sh/fixing, 2 boosted. 375 fixings. ACTIVE.
    {
        "id": "googl_accumulator_4",
        "name": "GOOGL Accumulator #4",
        "issuer": "Bank of Singapore (SYACDC2629900060)",
        "underlying_ticker": "GOOGL",
        "underlying_name": "Alphabet Inc-CL A",
        "start_date": "2026-10-26",         # effective date (trade 23 Oct 2026)
        "end_date": "2028-04-26",           # ~375 fixing dates (~18M)
        "strike_price": 267.0078,           # 83.18% of spot 321.00
        "knockout_price": 337.05,           # 105% of spot 321.00
        "guaranteed_end": "2026-12-18",     # guaranteed period: 23 Oct – 18 Dec 2026
        "shares_per_day": 1,
        "leverage_below_strike": 2,
    },
]

# ═════════════════════════════════════════════════════════════════════════════
#  MANUAL PRICE FALLBACK  (updated 15 Jul 2026 from BOS ad-hoc statement)
#  These are used automatically if yfinance cannot connect.
# ═════════════════════════════════════════════════════════════════════════════

MANUAL_PRICES = {
    # USD ETFs (15 Jul 2026 prices from BOS ad-hoc statement; SPY updated 5 Aug post-KO)
    "SPY":   769.79,    # 5 Aug 2026 close (accumulator KO'd 4 Aug at $771.33)
    "QQQ":   756.20,    # QQQ close 5 Oct 2026 (KO day); yfinance fetches live
    "LLY":   1255.40,
    "DIA":   500.25,    # no update in this statement
    # US Tech
    "META":  578.77,    # 26 Aug 2026 close (META Accu #2 KO day)
    "GOOGL": 348.83,    # 15 Jul 2026
    "NVDA":  150.96,    # NVIDIA close 18 Nov 2026 (yfinance fetches live)
    "MSFT":  486.10,    # 15 Jul 2026
    # Semiconductors
    "INTC":  107.04,    # no update in this statement
    "TSM":   454.00,    # TSM initial 12 Oct 2026 (GS XS3503484415; yfinance fetches live)
    "ASML":  1783.55,   # ASML initial 12 Oct 2026 (GS XS3503484415; yfinance fetches live)
    "MRVL":  274.71,    # Marvell initial 12 Oct 2026 (yfinance fetches live)
    # Industrials (USD)
    "HON":   205.88,    # no update in this statement
    # US Banks
    "GS":    1001.29,   # no update in this statement
    "JPM":   309.14,    # no update in this statement
    "MS":    206.66,    # no update in this statement
    # Asia ETFs
    "EWY":   179.00,    # no update in this statement
    "EWJ":   90.98,     # no update in this statement
    "CQQQ":  54.00,     # no update in this statement
    # Direct ETF holdings (15 Jul 2026 from BOS statement)
    "GLD":   423.09,    # 23 Aug 2026 (was 372.35 on 15 Jul; gold rallied)
    "OIH":   382.06,
    "SHLD":  60.26,     # Global X Defense Tech ETF (BOS 15 Jul 2026)
    "SMCI":  39.68,     # Super Micro Computer — trade price 08 Sep 2026 (yfinance fetches live)
    # New FCN underlyings (JPM XS3434031780 ETN/VRT; OCBC XS3490319905 PANW/CRWD) — fallback = initial
    "ETN":   423.68,    # Eaton Corp initial 08 Sep 2026
    "VRT":   285.24,    # Vertiv Holdings initial 08 Sep 2026
    "PANW":  327.95,    # Palo Alto Networks initial 08 Sep 2026
    "CRWD":  210.00,    # CrowdStrike initial 08 Sep 2026
    "CEG":   255.47,    # Constellation Energy initial 21 Sep 2026 (BNP XS3502401105; yfinance fetches live)
    "VST":   142.00,    # Vistra Corp initial 21 Sep 2026 (yfinance fetches live)
    "HDB":    23.27,    # HDFC Bank ADR initial 25 Sep 2026 (GS XS3503818133; yfinance fetches live)
    "IBN":    27.94,    # ICICI Bank ADR initial 25 Sep 2026 (yfinance fetches live)
    "C":     126.73,    # Citigroup initial 8 Oct 2026 (OCBC XS3523713942; yfinance fetches live)
    "BLK":  1055.96,    # BlackRock initial 8 Oct 2026 (yfinance fetches live)
    "BX":    110.45,    # Blackstone initial 8 Oct 2026 (yfinance fetches live)
    # New FCN underlyings (Citi XS3446114244; Barclays XS3213039608) — placeholders pending term sheets
    "SKHY":  185.60,    # SK Hynix ADR initial 24 Sep 2026 (Citi XS3446114244)
    "SNDK":  79.24,     # SanDisk post-split (8-for-1 ~20-Nov-2026) fallback; yfinance fetches live
    "9988.HK": 107.70,  # Alibaba HK initial 25 Sep 2026 (Barclays XS3213039608)
    "0700.HK": 434.20,  # Tencent HK initial 25 Sep 2026
    "1211.HK": 77.50,   # BYD HK initial 25 Sep 2026
    # Bond funds (Man Group) — updated from BOS ad-hoc statement 15 Jul 2026
    "IE00039W6MB8": 100.85,   # Man Dynamic Income — NAV USD (BOS 15 Jul 2026)
    "IE000KEXCUV1": 112.29,   # Man Global InvGrade Opps — NAV USD (BOS 15 Jul 2026)
    # European (local currency)
    "HSBA.L":  1550.80,   # GBp — no update in this statement
    "GLE.PA":  73.81,     # EUR — no update in this statement
    "UBS":     55.16,     # USD (NYSE) — no update in this statement
    "SU.PA":   261.50,    # EUR — no update in this statement
    "SIE.DE":  279.10,    # EUR — no update in this statement
    # Aerospace FCN underlyings (HSBC XS3377025971)
    "AIR.PA":  193.28,    # EUR — Airbus SE initial price (no update)
    "GE":      356.84,    # USD — General Electric initial price (no update)
    "SAF.PA":  336.20,    # EUR — Safran SA initial price (no update)
    # OTC fund — updated from BOS ad-hoc statement 15 Jul 2026
    "IE00B433M743": 263.34,  # Polar Capital Global Technology Fund — NAV USD (BOS 15 Jul 2026)
    # Roundhill DRAM Memory ETF (MS FCN XS3427736569) — yfinance ticker "DRAM"; fallback = initial price
    "DRAM": 54.29,   # Bats Z-exchange; initial price 20 Jul 2026 (fallback if live fetch fails)
    # Gold Miners FCN underlyings (BNP XS3433078295) — fallback = initial price 22 Jul 2026
    "AAL.L": 3524.00,   # GBp (pence) — Anglo American PLC (London); GBP 35.24 initial
    "NEM":   94.65,     # USD — Newmont Corporation initial
    "B":     37.29,     # USD — Barrick Mining Corp initial
    # AAPL/TSLA FCN underlyings (JPM XS3407131419) — fallback = initial price 27 Jul 2026
    "AAPL":  335.00,    # USD — Apple Inc. initial
    "TSLA":  312.73,    # USD — Tesla, Inc. initial
    # Corning FCN underlying (Barclays XS3457845785) — yfinance ticker "GLW"; fallback = initial price
    "GLW":   152.96,    # USD — Corning Inc initial price 6 Aug 2026 (yfinance fetches GLW live)
    # New Barclays FCN underlyings (XS3473397845 GOOGL/AMZN/AVGO, XS3478985388 UBER/SPOT/NFLX)
    # yfinance fetches these live; placeholders pending term sheets
    "AVGO":  334.59,    # Broadcom close 19 Oct 2026 (yfinance fetches live)
    "AMZN":  262.73,    # Amazon initial 25 Aug 2026 (fallback; yfinance fetches live)
    "UBER":  81.56,   # initial 26 Aug 2026 (Barclays XS3478985388; yfinance live)
    "SPOT":  550.00,   # initial 26 Aug 2026 (Barclays XS3478985388; yfinance live)
    "NFLX":  81.84,   # initial 26 Aug 2026 (Barclays XS3478985388; yfinance live)
}
MANUAL_PRICES_DATE = "2026-07-15"

# ═════════════════════════════════════════════════════════════════════════════
#  PRICE FETCHING
# ═════════════════════════════════════════════════════════════════════════════

def _fetch_man_fund_navs() -> dict:
    """Fetch live NAVs for OTC funds (Man Group + Polar Capital) via FT.com."""
    import urllib.request, re
    navs = {}

    # All manual_price_only holdings keyed by ISIN → display name
    FUNDS = {
        "IE00039W6MB8": "Man Dynamic Income",
        "IE000KEXCUV1": "Man Global InvGrade",
        "IE00B433M743": "Polar Capital Global Tech",
    }

    hdrs = {
        "User-Agent": ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                       "AppleWebKit/537.36 (KHTML, like Gecko) "
                       "Chrome/124.0.0.0 Safari/537.36"),
        "Accept": "text/html, */*",
        "Accept-Language": "en-US,en;q=0.9",
        "Referer": "https://markets.ft.com/",
    }

    for isin, name in FUNDS.items():
        try:
            url = f"https://markets.ft.com/data/funds/tearsheet/summary?s={isin}"
            req = urllib.request.Request(url, headers=hdrs)
            with urllib.request.urlopen(req, timeout=8) as r:
                html = r.read().decode(errors="replace")
            m = re.search(r'"price"\s*:\s*\{\s*"value"\s*:\s*"?([\d.]+)"?', html)
            if not m:
                m = re.search(r'class="mod-ui-data-list__value"[^>]*>([\d.]+)<', html)
            if not m:
                m = re.search(r'"lastPrice"\s*:\s*([\d.]+)', html)
            if m:
                price = float(m.group(1))
                if price > 0:
                    navs[isin] = round(price, 4)
                    print(f"  📊 {name}: ${navs[isin]} (FT.com)")
            else:
                print(f"  ⚠ Fund {name}: price not found on FT.com")
        except Exception as e:
            print(f"  ⚠ Fund {name} FT.com: {e}")

    return navs

def fetch_prices(tickers: list) -> tuple:
    """Returns (prices, prev_closes) dicts.
    prev_closes maps ticker → previous session's closing price (for intraday % change)."""
    prices      = {}
    prev_closes = {}
    if not tickers:
        return prices, prev_closes
    print(f"📡 Fetching live prices: {', '.join(tickers)}")
    for t in tickers:
        try:
            obj  = yf.Ticker(t)
            fi   = obj.fast_info
            p    = fi.last_price
            if p and float(p) > 0:
                prices[t] = round(float(p), 4)
            else:
                hist = obj.history(period="2d")
                if not hist.empty:
                    prices[t] = round(float(hist["Close"].iloc[-1]), 4)
                else:
                    print(f"  ⚠ {t}: no price data")
            # Collect previous close for intraday % change on holding cards
            pc = getattr(fi, "previous_close", None)
            if pc and float(pc) > 0:
                prev_closes[t] = round(float(pc), 4)
        except Exception as e:
            print(f"  ⚠ {t}: {e}")
    return prices, prev_closes

def _nyse_is_closed():
    """Return True if NYSE is currently closed (before 9:30am ET, after 4:00pm ET, or weekend).
    Uses zoneinfo (Python 3.9+) with UTC-4 fallback."""
    import datetime as _dt
    try:
        from zoneinfo import ZoneInfo
        et = ZoneInfo("America/New_York")
    except Exception:
        et = _dt.timezone(_dt.timedelta(hours=-4))   # EDT approximation
    now = _dt.datetime.now(et)
    if now.weekday() >= 5:   # Saturday / Sunday
        return True
    open_  = now.replace(hour=9,  minute=30, second=0, microsecond=0)
    close_ = now.replace(hour=16, minute=0,  second=0, microsecond=0)
    return now < open_ or now >= close_

def fetch_close_prices(tickers: list):
    """Fetch last CONFIRMED daily closing prices for KO checks.
    - During market hours (9:30–16:00 ET): exclude today's bar — it's incomplete/intraday.
    - After market close / weekend: include today's bar — it's the official confirmed close.
    Returns (prices_dict, dates_dict) — dates_dict maps ticker → YYYY-MM-DD of that close."""
    closes        = {}
    dates         = {}
    today         = date.today()
    mkt_closed    = _nyse_is_closed()
    for t in tickers:
        try:
            hist = yf.Ticker(t).history(period="5d", interval="1d")
            if not hist.empty:
                if mkt_closed:
                    # Market closed — today's bar (if present) IS the confirmed official close
                    row = hist
                else:
                    # Market open — drop today's incomplete intraday bar
                    prior = hist[hist.index.date < today]
                    row   = prior if not prior.empty else hist
                closes[t] = round(float(row["Close"].iloc[-1]), 4)
                dates[t]  = row.index[-1].date().isoformat()
                print(f"  📅 {t} close: ${closes[t]} ({dates[t]}) [mkt {'closed' if mkt_closed else 'open'}]")
        except Exception as e:
            print(f"  ⚠ close price {t}: {e}")
    return closes, dates

# ── Double-up day logging ──────────────────────────────────────────────────────
# Persists to accumulator_double_up_log.json in the same directory as the script.
# Records every date a confirmed closing price was BELOW strike for each accumulator.
# These extra shares are permanent — even if price recovers, the 2× obligation remains.

import json as _json

_DU_LOG_FILE = Path(__file__).parent / "accumulator_double_up_log.json"
_KO_LOG_FILE = Path(__file__).parent / "accumulator_ko_log.json"

def _load_du_log():
    try:
        if _DU_LOG_FILE.exists():
            return _json.loads(_DU_LOG_FILE.read_text())
    except Exception:
        pass
    return {}

def _save_du_log(log):
    try:
        _DU_LOG_FILE.write_text(_json.dumps(log, indent=2))
    except Exception as e:
        print(f"  ⚠ Could not save double-up log: {e}")

def _load_ko_log():
    """Load KO log: hardcoded KNOWN_KO_EVENTS (works everywhere) merged with
    the local file log (auto-updated on Mac/local, not available on Render)."""
    log = dict(KNOWN_KO_EVENTS)   # start from hardcoded config
    try:
        if _KO_LOG_FILE.exists():
            file_log = _json.loads(_KO_LOG_FILE.read_text())
            log.update(file_log)  # file entries override/extend hardcoded ones
    except Exception:
        pass
    return log

def _save_ko_log(log):
    try:
        _KO_LOG_FILE.write_text(_json.dumps(log, indent=2))
    except Exception as e:
        print(f"  ⚠ Could not save KO log: {e}")

def _update_ko_log(closes, close_dates):
    """Permanently record KO events. Once closing price >= KO barrier, always KO — even if
    price later recovers. Returns the current KO log dict."""
    log     = _load_ko_log()
    changed = False
    for acc in ACCUMULATOR_POSITIONS:
        aid   = acc["id"]
        if aid in log:
            continue  # already permanently knocked out
        t     = acc.get("underlying_ticker", "")
        ko    = acc.get("knockout_price")
        close = closes.get(t)
        cdate = close_dates.get(t, date.today().isoformat())
        if not (ko and close and cdate):
            continue
        if float(close) >= float(ko):
            log[aid] = {
                "ko_date":          cdate,
                "ko_price":         round(float(close), 4),
                "ticker":           t,
                "knockout_barrier": ko,
            }
            print(f"  🔴 KO CONFIRMED: {acc.get('name')} @ ${close:.2f} on {cdate} (barrier ${ko:.4f})")
            changed = True
    if changed:
        _save_ko_log(log)
    return log

def _update_du_log(closes, close_dates):
    """Log any new dates where a confirmed close was below strike (2× leverage day).
    Does not log once the accumulator is permanently KO'd."""
    ko_log  = _load_ko_log()
    log     = _load_du_log()
    changed = False
    for acc in ACCUMULATOR_POSITIONS:
        aid    = acc["id"]
        if aid in ko_log:
            continue  # KO'd — accumulation stopped, no more 2× days
        t      = acc.get("underlying_ticker", "")
        strike = acc.get("strike_price")
        close  = closes.get(t)
        cdate  = close_dates.get(t)
        if not (strike and close and cdate):
            continue
        # Only log within the accumulator's active period
        start = acc.get("start_date", "")
        end   = acc.get("end_date", "9999-12-31")
        if not (start <= cdate <= end):
            continue
        if aid not in log:
            log[aid] = {"double_up_dates": []}
        if close < strike and cdate not in log[aid]["double_up_dates"]:
            log[aid]["double_up_dates"].append(cdate)
            print(f"  📝 Logged 2× day for {aid}: {cdate} (close {close:.2f} < strike {strike:.2f})")
            changed = True
    if changed:
        _save_du_log(log)

# ═════════════════════════════════════════════════════════════════════════════
#  STATUS COMPUTATION
# ═════════════════════════════════════════════════════════════════════════════

def _note_ki_flags(f: dict):
    """(ki_european, near_final) for a note: European KI only tested at final valuation, so being below
    KI mid-life is a risk (WATCH), not a breach — until within ~45 days of maturity."""
    euro = "European" in (f.get("ki_type", "") or "")
    try:
        nf = (date.fromisoformat(f.get("maturity_date", "")) - date.today()).days <= 45
    except Exception:
        nf = False
    return euro, nf

def underlying_status(u: dict, prices: dict, ki_european: bool = False, near_final: bool = False) -> dict:
    ticker     = u["ticker"]
    init       = u.get("initial")
    ki_pct     = u.get("ki_pct")
    strike_pct = u.get("strike_pct")
    ac_pct     = u.get("ac_pct")
    current    = prices.get(ticker)

    ki_lvl  = round(init * ki_pct     / 100, 4) if (init and ki_pct)     else None
    str_lvl = round(init * strike_pct / 100, 4) if (init and strike_pct) else None
    ac_lvl  = round(init * ac_pct     / 100, 4) if (init and ac_pct)     else None
    curr_pct_of_init = round(current / init * 100, 2) if (current and init) else None

    status = "UNKNOWN"
    if curr_pct_of_init is not None and ki_pct is not None:
        if curr_pct_of_init < ki_pct:
            # European KI is only tested at the Final Valuation Date — being below the KI mid-life is a
            # RISK, not a breach (the underlying can recover). Only call it BREACH at/near final valuation.
            status = "BREACH" if (not ki_european or near_final) else "WATCH"
        elif curr_pct_of_init < ki_pct * 1.20:
            status = "WATCH"
        else:
            status = "SAFE"

    pct_above_ki = round((current / ki_lvl  - 1) * 100, 2) if (current and ki_lvl)  else None
    pct_above_ac = round((current / ac_lvl  - 1) * 100, 2) if (current and ac_lvl)  else None

    return {
        "ticker": ticker, "name": u["name"],
        "initial": init, "current": current,
        "ki_lvl": ki_lvl, "str_lvl": str_lvl, "ac_lvl": ac_lvl,
        "ki_pct": ki_pct, "strike_pct": strike_pct, "ac_pct": ac_pct,
        "curr_pct": curr_pct_of_init,
        "pct_above_ki": pct_above_ki,
        "pct_above_ac": pct_above_ac,
        "status": status,
        "currency": u.get("currency", "USD"),
        "missing_data": (init is None or ki_pct is None),
    }

def accumulator_status(acc: dict, prices: dict, closes=None) -> dict:
    t       = acc.get("underlying_ticker", "")
    current = prices.get(t)
    close   = (closes or {}).get(t)   # last confirmed daily close
    strike  = acc.get("strike_price")
    ko      = acc.get("knockout_price")
    g_end   = acc.get("guaranteed_end")
    today   = date.today().isoformat()

    # Settled: shares fully delivered and moved to DIRECT_HOLDINGS — no longer an open position
    if acc.get("settled"):
        ko_log    = _load_ko_log()
        ko_record = ko_log.get(acc.get("id", ""))
        return {**acc, "current": current, "close": close, "status": "SETTLED",
                "knocked_out": True, "near_ko": False,
                "in_guaranteed": False, "below_strike": False,
                "ko_record": ko_record}

    # Permanent KO: once logged, always KO — even if price later recovers
    ko_log    = _load_ko_log()
    ko_record = ko_log.get(acc.get("id", ""))
    knocked_out   = bool(ko_record)
    # Also check current close in case today is the first KO day (log updated separately)
    if not knocked_out:
        knocked_out = bool(close and ko and close >= ko)
    near_ko       = bool(not knocked_out and current and ko and current >= ko)  # intraday warning
    in_guaranteed = bool(g_end and today <= g_end)
    below_strike  = bool(not knocked_out and current and strike and current < strike)

    if knocked_out:          status = "KNOCKED_OUT"
    elif near_ko:            status = "NEAR_KO"
    elif in_guaranteed:      status = "GUARANTEED"
    elif below_strike:       status = "DOUBLE_UP"
    elif current:            status = "ACCUMULATING"
    else:                    status = "UNKNOWN"

    return {**acc, "current": current, "close": close, "status": status,
            "knocked_out": knocked_out, "near_ko": near_ko,
            "in_guaranteed": in_guaranteed, "below_strike": below_strike,
            "ko_record": ko_record}

# ═════════════════════════════════════════════════════════════════════════════
#  HTML DASHBOARD
# ═════════════════════════════════════════════════════════════════════════════

CSS = """
*{box-sizing:border-box;margin:0;padding:0}
body{font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,sans-serif;
     background:#f1f5f9;color:#1e293b;font-size:14px}
.hdr{background:linear-gradient(135deg,#1e3a5f,#2563eb);color:#fff;
     padding:20px 32px;display:flex;justify-content:space-between;align-items:center}
.hdr h1{font-size:18px;font-weight:700}
.hdr .sub{opacity:.7;font-size:12px;margin-top:3px}
.hdr .ts{text-align:right;font-size:12px;opacity:.8;line-height:1.6}
.wrap{max-width:1080px;margin:24px auto;padding:0 16px}
.sec{font-size:11px;font-weight:700;color:#64748b;text-transform:uppercase;
     letter-spacing:.1em;margin:28px 0 10px}
.card{background:#fff;border-radius:12px;padding:20px 24px;margin-bottom:14px;
      box-shadow:0 1px 3px rgba(0,0,0,.07)}
.ch{display:flex;justify-content:space-between;align-items:flex-start;margin-bottom:14px}
.ct{font-size:15px;font-weight:700}
.cm{font-size:12px;color:#64748b;margin-top:3px;line-height:1.7}
.badge{display:inline-block;padding:2px 9px;border-radius:20px;color:#fff;
       font-size:11px;font-weight:700;letter-spacing:.03em}
.ab{border-radius:9px;padding:11px 15px;margin-bottom:12px;font-weight:600;font-size:13px}
.ab-e{background:#fef2f2;border:1px solid #fecaca;color:#dc2626}
.ab-w{background:#fffbeb;border:1px solid #fde68a;color:#b45309}
.ab-g{background:#f0fdf4;border:1px solid #bbf7d0;color:#15803d}
.urow{border:1px solid #f1f5f9;border-radius:8px;padding:12px 16px;margin-bottom:8px}
.urow.worst{border-color:#bfdbfe;background:#eff6ff}
.utop{display:flex;justify-content:space-between;align-items:center;margin-bottom:10px;gap:8px}
.tick{font-weight:700;font-size:15px;color:#1e3a8a}
.uname{color:#64748b;font-size:12px;margin-left:6px}
.cprice{font-size:18px;font-weight:700;text-align:right}
.cpct{font-size:12px;color:#64748b}
.wtag{font-size:10px;background:#1e3a8a;color:#fff;border-radius:4px;padding:1px 6px;margin-left:6px;vertical-align:middle}
/* Gauge */
.gw{position:relative;height:36px;margin:6px 0 22px}
.gt{position:absolute;top:10px;left:0;right:0;height:12px;border-radius:6px;
    background:#e2e8f0;overflow:visible}
.zn{position:absolute;top:0;height:100%}
.zn-r{background:#fca5a5;border-radius:6px 0 0 6px}
.zn-o{background:#fed7aa}
.zn-y{background:#fef08a}
.zn-g{background:#86efac;border-radius:0 6px 6px 0}
.mk{position:absolute;top:-5px;width:2px;height:22px}
.mk-ki{background:#dc2626}
.mk-st{background:#f59e0b}
.mk-ac{background:#22c55e}
.mlb{position:absolute;top:19px;font-size:9px;font-weight:700;color:#475569;
     transform:translateX(-50%);white-space:nowrap}
.dot{position:absolute;top:2px;width:10px;height:10px;border-radius:50%;
     border:2px solid #fff;transform:translateX(-50%);z-index:10;box-shadow:0 1px 3px rgba(0,0,0,.3)}
.glvl{display:flex;gap:14px;flex-wrap:wrap;margin-top:2px}
.li{display:flex;align-items:center;gap:4px;font-size:11px;color:#475569}
.ld{width:8px;height:8px;border-radius:2px;flex-shrink:0}
.buf{margin-left:auto;font-weight:600;font-size:12px;color:#334155}
/* Income */
.is{margin-top:14px;border-top:1px solid #f1f5f9;padding-top:14px}
.ig{display:grid;grid-template-columns:repeat(3,1fr);gap:12px;margin-bottom:12px}
.il{font-size:10px;color:#94a3b8;text-transform:uppercase;letter-spacing:.05em}
.iv{font-size:16px;font-weight:700;margin-top:2px}
.ct2{width:100%;border-collapse:collapse;font-size:12px}
.ct2 th{text-align:left;color:#94a3b8;font-weight:600;padding:4px 8px;border-bottom:1px solid #f1f5f9}
.ct2 td{padding:5px 8px;border-bottom:1px solid #f8fafc}
.ec{color:#94a3b8;font-size:12px;font-style:italic;padding:6px 0}
.cpay-grid{display:flex;flex-wrap:wrap;gap:6px;margin-top:8px}
.cpay{border-radius:8px;padding:6px 10px;min-width:62px;text-align:center;font-size:11px;cursor:default}
.cpay-m{font-weight:700;margin-bottom:2px;font-size:11px}
.cpay-a{font-size:10px;opacity:0.9}
.cpaid{background:#dcfce7;color:#15803d;border:1px solid #86efac}
.cpend{background:#f8fafc;color:#94a3b8;border:1px solid #e2e8f0}
.cnext{background:#fef9c3;color:#854d0e;border:1px solid #fde68a}
.cmiss{background:#fee2e2;color:#b91c1c;border:1px solid #fca5a5}
.miss{background:#fafafa;border:1px dashed #cbd5e1;border-radius:7px;padding:11px 14px;
      color:#94a3b8;font-size:12px}
.miss strong{color:#f59e0b}
/* Summary */
.sg{display:grid;grid-template-columns:repeat(4,1fr);gap:14px;margin-bottom:4px}
.sc{background:#fff;border-radius:10px;padding:16px 18px;box-shadow:0 1px 3px rgba(0,0,0,.07)}
.sl{font-size:10px;color:#94a3b8;text-transform:uppercase;letter-spacing:.05em}
.sv{font-size:22px;font-weight:700;margin-top:3px}
.ss{font-size:11px;color:#64748b;margin-top:2px}
.rk{list-style:none;padding:0}
.rk li{font-size:12px;color:#64748b;padding:3px 0}
.rk li::before{content:"⚠ ";color:#f59e0b}
footer{text-align:center;padding:24px;color:#94a3b8;font-size:11px}
"""

def gauge(curr_pct, ki_pct, strike_pct, ac_pct):
    if curr_pct is None:
        return '<div style="color:#94a3b8;font-size:12px;padding:4px 0">Live price unavailable</div>'
    MAX = 130.0
    def p(v): return f"{min(v/MAX*100,99.8):.1f}%"
    ki  = ki_pct or 0
    st  = strike_pct or ki
    ac  = ac_pct or 100
    zones = (f'<div class="zn zn-r" style="width:{p(ki)}"></div>'
             f'<div class="zn zn-o" style="left:{p(ki)};width:{p(max(st-ki,0))}"></div>'
             f'<div class="zn zn-y" style="left:{p(st)};width:{p(max(ac-st,0))}"></div>'
             f'<div class="zn zn-g" style="left:{p(ac)};width:{p(max(MAX-ac,0))}"></div>')
    marks = ""
    if ki_pct and strike_pct and ki_pct == strike_pct:
        marks += f'<div class="mk mk-ki" style="left:{p(ki_pct)}"><div class="mlb">KI=Str {ki_pct}%</div></div>'
    else:
        if ki_pct:     marks += f'<div class="mk mk-ki" style="left:{p(ki_pct)}"><div class="mlb">KI {ki_pct}%</div></div>'
        if strike_pct: marks += f'<div class="mk mk-st" style="left:{p(strike_pct)}"><div class="mlb">Str {strike_pct}%</div></div>'
    if ac_pct:     marks += f'<div class="mk mk-ac" style="left:{p(ac_pct)}"><div class="mlb">AC {ac_pct}%</div></div>'
    dot_clr = ("#ef4444" if (ki_pct and curr_pct < ki_pct) else
               "#f59e0b" if (ki_pct and curr_pct < ki_pct * 1.20) else "#3b82f6")
    marks += f'<div class="dot" style="left:{p(curr_pct)};background:{dot_clr}"></div>'
    return f'<div class="gw"><div class="gt">{zones}{marks}</div></div>'

STATUS_COLOR = {"SAFE":"#22c55e","WATCH":"#f59e0b","BREACH":"#ef4444","UNKNOWN":"#94a3b8"}
STATUS_LABEL = {"SAFE":"✓ SAFE","WATCH":"⚠ WATCH","BREACH":"✖ KI BREACHED","UNKNOWN":"Details needed"}

def _expected_coupon_dates(fcn):
    """
    Return list of expected coupon observation dates for a monthly-pay FCN.
    Formula: first coupon = first_autocall_date − 2 months (covers 3-month first-AC structure);
    then monthly until maturity.
    """
    import calendar as _cal
    first_ac_str = fcn.get("first_autocall_date", "")
    maturity_str = fcn.get("maturity_date", "")
    if not first_ac_str or not maturity_str:
        return []
    try:
        first_ac = date.fromisoformat(first_ac_str)
        maturity = date.fromisoformat(maturity_str)
        # Step back 2 months to get first coupon date
        m, y = first_ac.month - 2, first_ac.year
        if m <= 0:
            m += 12; y -= 1
        d   = min(first_ac.day, _cal.monthrange(y, m)[1])
        cur = date(y, m, d)
        dates = []
        while cur <= maturity:
            dates.append(cur)
            m, y = cur.month + 1, cur.year
            if m > 12:
                m = 1; y += 1
            d   = min(cur.day, _cal.monthrange(y, m)[1])
            cur = date(y, m, d)
        return dates
    except Exception:
        return []

def _match_coupons_to_schedule(received, expected_dates):
    """
    Match each received coupon to its nearest expected date (within 10 calendar days).
    Returns dict: expected_date → coupon record.
    """
    matched = {}
    pool    = list(received)
    for exp in expected_dates:
        best_i, best_delta = None, 999
        for i, c in enumerate(pool):
            try:
                rec_d = date.fromisoformat(str(c["date"]))
                delta = abs((rec_d - exp).days)
                if delta <= 10 and delta < best_delta:
                    best_i, best_delta = i, delta
            except Exception:
                pass
        if best_i is not None:
            matched[exp] = pool.pop(best_i)
    return matched

def fcn_card(fcn, prices):
    _euro, _nf = _note_ki_flags(fcn)
    us = [underlying_status(u, prices, _euro, _nf) for u in fcn.get("underlyings", [])]
    with_curr = [u for u in us if u["curr_pct"] is not None]
    worst_tick = min(with_curr, key=lambda u: u["curr_pct"])["ticker"] if with_curr else None
    statuses   = [u["status"] for u in us]
    overall    = "BREACH" if "BREACH" in statuses else "WATCH" if "WATCH" in statuses else "SAFE" if "SAFE" in statuses else "UNKNOWN"

    notional   = fcn.get("notional_usd") or 0
    m_pct      = fcn.get("coupon_monthly_pct") or 0
    a_pct      = fcn.get("coupon_annual_pct") or (m_pct * 12)
    m_inc      = notional * m_pct / 100 if (notional and m_pct) else None
    a_inc      = notional * a_pct / 100 if (notional and a_pct) else None
    received   = fcn.get("coupons_received", [])
    total_rcvd = sum(c.get("amount_usd", 0) for c in received)

    # Underlying rows
    rows = ""
    for u in us:
        is_worst = (u["ticker"] == worst_tick)
        wtag = '<span class="wtag">WORST</span>' if is_worst else ""
        worst_cls = " worst" if is_worst else ""
        ccy     = u.get("currency", "USD")
        sym     = {"USD": "$", "GBP": "£", "EUR": "€", "CHF": "CHF "}.get(ccy, "$")
        if u["missing_data"]:
            body = ('<div class="miss"><strong>⚠ Term sheet details needed.</strong> '
                    'Add initial price, ki_pct, strike_pct, ac_pct to the config above.</div>')
        else:
            g = gauge(u["curr_pct"], u["ki_pct"], u["strike_pct"], u["ac_pct"])
            buf_txt = (f'+{u["pct_above_ki"]:.1f}% above KI' if (u["pct_above_ki"] and u["pct_above_ki"] > 0)
                       else f'<span style="color:#dc2626">{u["pct_above_ki"]:.1f}% — KI BREACHED</span>' if u["pct_above_ki"] is not None
                       else "—")
            ac_txt  = ('✓ Autocall range' if (u["pct_above_ac"] is not None and u["pct_above_ac"] >= 0)
                       else f'Needs +{abs(u["pct_above_ac"]):.1f}% for autocall' if u["pct_above_ac"] is not None else "—")
            lvls    = (f'<div class="li"><div class="ld" style="background:#fca5a5"></div> KI: {sym}{u["ki_lvl"]:,.2f} ({u["ki_pct"]}%)</div>'
                       f'<div class="li"><div class="ld" style="background:#fed7aa"></div> Strike: {sym}{u["str_lvl"]:,.2f} ({u["strike_pct"]}%)</div>'
                       f'<div class="li"><div class="ld" style="background:#86efac"></div> Autocall: {sym}{u["ac_lvl"]:,.2f} ({u["ac_pct"]}%)</div>'
                       f'<div class="buf">{buf_txt} &nbsp;|&nbsp; {ac_txt}</div>')
            body = f'{g}<div class="glvl">{lvls}</div>'
        pr_str  = f'{sym}{u["current"]:,.2f}' if u["current"] else "—"
        pct_str = f'{u["curr_pct"]:.1f}% of initial' if u["curr_pct"] else ""
        b_clr   = STATUS_COLOR.get(u["status"], "#94a3b8")
        b_lbl   = STATUS_LABEL.get(u["status"], u["status"])
        rows += (f'<div class="urow{worst_cls}">'
                 f'<div class="utop">'
                 f'<div><span class="tick">{u["ticker"]}</span><span class="uname">{u["name"]}</span>{wtag}</div>'
                 f'<div><div class="cprice">{pr_str}</div><div class="cpct">{pct_str}</div></div>'
                 f'<span class="badge" style="background:{b_clr}">{b_lbl}</span>'
                 f'</div>{body}</div>')

    # Coupon payment schedule
    today_d       = date.today()
    expected_dates = _expected_coupon_dates(fcn)
    matched        = _match_coupons_to_schedule(received, expected_dates)
    n_exp          = len(expected_dates)
    n_rcvd         = len(matched)

    if expected_dates:
        # Build chip grid — one chip per expected coupon period
        chips = ""
        for i, exp in enumerate(expected_dates):
            rec       = matched.get(exp)
            period_no = i + 1
            label     = exp.strftime("%b '%y")
            if rec:
                amt_str  = f"${rec.get('amount_usd', 0):,.0f}"
                note_tip = rec.get("note", f"Period {period_no}")
                chips += (f'<div class="cpay cpaid" title="{note_tip}">'
                          f'<div class="cpay-m">✓ {label}</div>'
                          f'<div class="cpay-a">{amt_str}</div>'
                          f'</div>')
            elif exp <= today_d:
                # Past — not yet in system (shouldn't normally occur)
                chips += (f'<div class="cpay cmiss" title="Period {period_no} — not yet logged">'
                          f'<div class="cpay-m">{label}</div>'
                          f'<div class="cpay-a">—</div>'
                          f'</div>')
            elif (exp - today_d).days <= 30:
                # Due within ~1 month — highlight
                exp_amt  = f"${m_inc:,.0f}" if m_inc else "~"
                due_str  = exp.strftime("%d %b %Y")
                chips += (f'<div class="cpay cnext" title="Period {period_no} — due {due_str}">'
                          f'<div class="cpay-m">{label}</div>'
                          f'<div class="cpay-a">{exp_amt}</div>'
                          f'</div>')
            else:
                exp_amt  = f"${m_inc:,.0f}" if m_inc else "~"
                due_str  = exp.strftime("%d %b %Y")
                chips += (f'<div class="cpay cpend" title="Period {period_no} — due {due_str}">'
                          f'<div class="cpay-m">{label}</div>'
                          f'<div class="cpay-a">{exp_amt}</div>'
                          f'</div>')

        total_expected = (m_inc or 0) * n_exp
        summary = (f'<div style="font-size:12px;color:#64748b;margin-bottom:6px">'
                   f'<span style="color:#15803d;font-weight:600">{n_rcvd} paid</span>'
                   f' · {n_exp - n_rcvd} pending'
                   f' · <span style="font-weight:600">${total_rcvd:,.2f} received</span>'
                   f' of ${total_expected:,.2f} total'
                   f'</div>')
        coupon_html = summary + f'<div class="cpay-grid">{chips}</div>'
    else:
        if received:
            trows = "".join(f"<tr><td>{c['date']}</td><td>${c.get('amount_usd',0):,.2f}</td><td>{c.get('note','')}</td></tr>" for c in received)
            trows += f'<tr style="font-weight:700"><td>Total</td><td>${total_rcvd:,.2f}</td><td></td></tr>'
            coupon_html = f'<table class="ct2"><tr><th>Date</th><th>Amount (USD)</th><th>Note</th></tr>{trows}</table>'
        else:
            coupon_html = '<div class="ec">No coupons logged yet.</div>'

    m_str   = f'${m_inc:,.2f}/month' if m_inc else "—"
    a_str   = f'${a_inc:,.2f}/year ({a_pct:.2f}% p.a.)' if a_inc else f'{a_pct:.2f}% p.a. (notional TBD)' if a_pct else "—"
    n_str   = f'${notional:,.0f}' if notional else "—"
    b_clr   = STATUS_COLOR.get(overall, "#94a3b8")
    b_lbl   = STATUS_LABEL.get(overall, overall)

    # ── Autocalled (redeemed) notes: show a clear REDEEMED badge + banner, dim the card ──
    autocalled = fcn.get("autocalled")
    if autocalled:
        b_clr = "#0ea5e9"
        b_lbl = "AUTOCALLED · REDEEMED"
        ac_banner = (f'<div style="background:#e0f2fe;border:1px solid #7dd3fc;border-radius:8px;'
                     f'padding:9px 12px;margin:10px 0;font-size:12px;color:#075985">'
                     f'✓ <strong>Autocalled {fcn.get("autocall_date","")}</strong> — redeemed early at par '
                     f'(${notional:,.0f} returned to cash) plus final coupon. No longer an active position; '
                     f'coupons received are retained in totals below.</div>')
        card_style = ' style="opacity:.72"'
    else:
        ac_banner = ""
        card_style = ""

    return (f'<div class="card"{card_style}>'
            f'<div class="ch"><div>'
            f'<div class="ct">{fcn["name"]} &nbsp;<span class="badge" style="background:{b_clr}">{b_lbl}</span></div>'
            f'<div class="cm">{fcn["issuer"]} · Notional: {n_str} · Coupon: {a_pct:.2f}% p.a. ({m_str})</div>'
            f'<div class="cm">Maturity: {fcn.get("maturity_date","—")} · First autocall: {fcn.get("first_autocall_date","—")} · {fcn.get("autocall_freq","—")}</div>'
            f'<div class="cm">KI type: {fcn.get("ki_type","—")}</div>'
            f'</div></div>'
            f'{ac_banner}'
            f'{rows}'
            f'<div class="is"><div style="font-weight:700;font-size:13px;margin-bottom:10px">Coupon Income</div>'
            f'<div class="ig">'
            f'<div><div class="il">Monthly income</div><div class="iv">{"— (redeemed)" if autocalled else m_str}</div></div>'
            f'<div><div class="il">Annual income</div><div class="iv">{"— (redeemed)" if autocalled else a_str}</div></div>'
            f'<div><div class="il">Total received</div><div class="iv">${total_rcvd:,.2f}</div></div>'
            f'</div>{coupon_html}</div></div>')

def bond_card(b):
    notional  = b["notional"]
    currency  = b["currency"]
    a_pct     = b["coupon_annual_pct"]
    a_inc     = notional * a_pct / 100
    a_usd     = a_inc * AUDUSD if currency == "AUD" else a_inc
    received  = b.get("coupons_received", [])
    total_rcvd = sum(c.get(f'amount_{currency.lower()}', c.get("amount_usd", 0)) for c in received)
    risks_html = "".join(f"<li>{r}</li>" for r in b.get("risks", []))
    if received:
        trows = "".join(f"<tr><td>{c['date']}</td><td>{currency} {c.get(f'amount_{currency.lower()}',0):,.2f}</td><td>{c.get('note','')}</td></tr>" for c in received)
        trows += f'<tr style="font-weight:700"><td>Total</td><td>{currency} {total_rcvd:,.2f}</td><td></td></tr>'
        coupon_html = f'<table class="ct2"><tr><th>Date</th><th>Amount</th><th>Note</th></tr>{trows}</table>'
    else:
        coupon_html = '<div class="ec">No coupons logged yet.</div>'

    return (f'<div class="card">'
            f'<div class="ch"><div>'
            f'<div class="ct">{b["name"]} &nbsp;<span class="badge" style="background:#7c3aed">AT1 BOND</span></div>'
            f'<div class="cm">{b["description"]} · ISIN: {b.get("isin","—")} · {b["issuer"]}</div>'
            f'<div class="cm">Type: {b.get("type","—")} · First call: {b["first_call_date"]} · Purchased: {b["purchase_date"]} @ {b["purchase_price_pct"]}%</div>'
            f'</div></div>'
            f'<div style="display:grid;grid-template-columns:repeat(3,1fr);gap:14px;margin-bottom:14px">'
            f'<div><div class="il">Notional</div><div class="iv">{currency} {notional:,.0f}</div></div>'
            f'<div><div class="il">Annual coupon</div><div class="iv">{a_pct}% = {currency} {a_inc:,.0f}</div></div>'
            f'<div><div class="il">Annual income (≈ USD)</div><div class="iv" style="color:#16a34a">${a_usd:,.0f}</div></div>'
            f'</div>'
            f'<div style="margin-bottom:12px"><div style="font-size:11px;font-weight:700;color:#94a3b8;text-transform:uppercase;margin-bottom:6px">AT1 Risk Reminders</div>'
            f'<ul class="rk">{risks_html}</ul></div>'
            f'<div class="is"><div style="font-weight:700;font-size:13px;margin-bottom:8px">Coupon Income</div>{coupon_html}</div>'
            f'</div>')

# NYSE market holidays 2025-2027 (Mon-Fri only; observed dates when holiday falls on weekend)
_NYSE_HOLIDAYS = {
    # 2025
    date(2025,  1,  1),  # New Year's Day
    date(2025,  1, 20),  # MLK Day
    date(2025,  2, 17),  # Presidents' Day
    date(2025,  4, 18),  # Good Friday
    date(2025,  5, 26),  # Memorial Day
    date(2025,  6, 19),  # Juneteenth
    date(2025,  7,  4),  # Independence Day
    date(2025,  9,  1),  # Labor Day
    date(2025, 11, 27),  # Thanksgiving
    date(2025, 12, 25),  # Christmas
    # 2026
    date(2026,  1,  1),  # New Year's Day
    date(2026,  1, 19),  # MLK Day
    date(2026,  2, 16),  # Presidents' Day
    date(2026,  4,  3),  # Good Friday
    date(2026,  5, 25),  # Memorial Day
    date(2026,  6, 19),  # Juneteenth
    date(2026,  7,  3),  # Independence Day (observed; Jul 4 is Saturday)
    date(2026,  9,  7),  # Labor Day
    date(2026, 11, 26),  # Thanksgiving
    date(2026, 12, 25),  # Christmas
    # 2027
    date(2027,  1,  1),  # New Year's Day
    date(2027,  1, 18),  # MLK Day
    date(2027,  2, 15),  # Presidents' Day
    date(2027,  3, 26),  # Good Friday
    date(2027,  5, 31),  # Memorial Day
    date(2027,  6, 18),  # Juneteenth (observed; Jun 19 is Saturday)
    date(2027,  7,  5),  # Independence Day (observed; Jul 4 is Sunday)
    date(2027,  9,  6),  # Labor Day
    date(2027, 11, 25),  # Thanksgiving
    date(2027, 12, 24),  # Christmas (observed; Dec 25 is Saturday)
}

def _is_trading_day(d):
    return d.weekday() < 5 and d not in _NYSE_HOLIDAYS

def _business_days_to_date(start_str, end_str):
    """Count NYSE trading days from start_str up to end_str (or today if earlier)."""
    from datetime import timedelta
    s = date.fromisoformat(start_str)
    e = min(date.fromisoformat(end_str), date.today())
    if e < s:
        return 0
    total = 0
    d = s
    while d <= e:
        if _is_trading_day(d):
            total += 1
        d += timedelta(days=1)
    return total

def _business_days_between(start_str, end_str):
    """Count NYSE trading days between two dates inclusive, NO today cap (for future periods)."""
    from datetime import timedelta
    s = date.fromisoformat(start_str)
    e = date.fromisoformat(end_str)
    if e < s:
        return 0
    total = 0
    d = s
    while d <= e:
        if _is_trading_day(d):
            total += 1
        d += timedelta(days=1)
    return total

def _shares_accumulated(acc):
    """Shares accumulated from start_date to today (capped at end_date).
    If KO'd: accumulation stops at max(ko_date, guaranteed_end) — guaranteed shares still received.
    Returns (total_shares, base_shares, extra_shares, double_up_days_count)."""
    start = acc.get("start_date", "")
    end   = acc.get("end_date", date.today().isoformat())
    g_end = acc.get("guaranteed_end", "")
    spd   = acc.get("shares_per_day", 1)
    if not start:
        return 0, 0, 0, 0
    # If KO'd, cap accumulation at max(ko_date, guaranteed_end)
    ko_log    = _load_ko_log()
    ko_record = ko_log.get(acc.get("id", ""))
    if ko_record:
        ko_date      = ko_record["ko_date"]
        # Still receive guaranteed-period shares even if KO happened before g_end
        effective_end = max(ko_date, g_end) if g_end else ko_date
        end = effective_end
    base      = _business_days_to_date(start, end) * spd
    log       = _load_du_log()
    du_dates  = log.get(acc["id"], {}).get("double_up_dates", [])
    # Only count 2× days within the effective accumulation window
    if ko_record:
        du_dates = [d for d in du_dates if d <= end]
    extra     = len(du_dates) * spd
    return base + extra, base, extra, len(du_dates)

def accum_card(acc, prices, closes=None):
    a  = accumulator_status(acc, prices, closes)
    t  = acc.get("underlying_ticker", "?")

    # ── SETTLED: fully delivered, shares moved to Direct Holdings ────────────
    if a["status"] == "SETTLED":
        ko_record  = a.get("ko_record") or {}
        ko_date    = ko_record.get("ko_date") or KNOWN_KO_EVENTS.get(acc.get("id",""), {}).get("ko_date", "—")
        ko_px      = ko_record.get("ko_price") or KNOWN_KO_EVENTS.get(acc.get("id",""), {}).get("ko_price")
        ko_px_str  = f'${ko_px:,.2f}' if ko_px else "—"
        ko_bar     = acc.get("knockout_price")
        ko_bar_str = f'${ko_bar:,.4f}' if ko_bar else "—"
        sh_del     = acc.get("shares_delivered", "—")
        st_str     = f'${acc.get("strike_price",0):,.4f}' if acc.get("strike_price") else "—"
        cost       = (acc.get("shares_delivered", 0) * acc.get("strike_price", 0)) if acc.get("shares_delivered") else None
        cost_str   = f'${cost:,.2f}' if cost else "—"
        return (f'<div class="card" style="opacity:0.65;border-left:4px solid #94a3b8">'
                f'<div class="ch"><div>'
                f'<div class="ct">{acc.get("name","Accumulator")} &nbsp;'
                f'<span class="badge" style="background:#64748b">✓ SETTLED — shares in Direct Holdings</span></div>'
                f'<div class="cm">{acc.get("underlying_name","—")} ({t}) · {acc.get("issuer","")}</div>'
                f'<div class="cm">{acc.get("start_date","—")} → KO {ko_date} · Strike {st_str} · KO barrier {ko_bar_str}</div>'
                f'</div></div>'
                f'<div style="display:grid;grid-template-columns:repeat(4,1fr);gap:14px;font-size:12px;color:#64748b">'
                f'<div><div class="il">KO price</div><div class="iv" style="font-size:13px">{ko_px_str}</div></div>'
                f'<div><div class="il">Shares delivered</div><div class="iv" style="font-size:13px">{sh_del}</div></div>'
                f'<div><div class="il">Delivery cost basis</div><div class="iv" style="font-size:13px">{cost_str}</div></div>'
                f'<div><div class="il">Now tracked as</div><div class="iv" style="font-size:13px;color:#2563eb">Direct Holding ({t})</div></div>'
                f'</div></div>')

    STATUS_AC = {
        "KNOCKED_OUT":  ("#22c55e",  "✓ KNOCKED OUT — accumulation stopped"),
        "NEAR_KO":      ("#f97316",  "⚠ ABOVE KO INTRADAY — watch closing price"),
        "GUARANTEED":   ("#3b82f6",  "📅 In guaranteed period"),
        "DOUBLE_UP":    ("#ef4444",  "✖ BELOW STRIKE — 2× leverage active"),
        "ACCUMULATING": ("#f59e0b",  "Accumulating (above strike)"),
        "UNKNOWN":      ("#94a3b8",  "Unknown"),
    }
    sc, sl   = STATUS_AC.get(a["status"], ("#94a3b8","—"))
    pr       = f'${a["current"]:,.2f}' if a["current"] else "—"
    ko_str   = f'${acc.get("knockout_price",0):,.2f}' if acc.get("knockout_price") else "—"
    st_str   = f'${acc.get("strike_price",0):,.2f}'   if acc.get("strike_price")   else "—"
    pko      = (f'{a["current"]/acc["knockout_price"]*100:.1f}% of KO' if (a["current"] and acc.get("knockout_price")) else "—")

    # ── Equity / accumulated position ────────────────────────────────────────
    total_sh, base_sh, extra_sh, du_days = _shares_accumulated(acc)
    strike_px  = acc.get("strike_price")
    current_px = a["current"]
    cost_basis = total_sh * strike_px   if strike_px  else None
    mkt_val    = total_sh * current_px  if current_px else None
    pl         = mkt_val - cost_basis   if (mkt_val is not None and cost_basis is not None) else None
    pl_pct     = pl / cost_basis * 100  if (pl is not None and cost_basis) else None
    pl_clr     = "#16a34a" if (pl is not None and pl >= 0) else "#dc2626"
    pl_str     = (f'{"+" if pl >= 0 else ""}${pl:,.0f} ({pl_pct:+.1f}%)' if (pl is not None and pl_pct is not None) else "—")
    mv_str     = f'${mkt_val:,.0f}' if mkt_val is not None else "—"
    cb_str     = f'${cost_basis:,.0f}' if cost_basis is not None else "—"
    du_note    = (f' <span style="color:#ef4444;font-size:11px">(incl. {extra_sh} extra from {du_days} below-strike day{"s" if du_days!=1 else ""})</span>'
                  if du_days > 0 else "")

    # Label changes based on status
    ko_record  = a.get("ko_record") or {}
    ko_date    = ko_record.get("ko_date", "—")
    ko_px      = ko_record.get("ko_price")
    ko_px_str  = f'${ko_px:,.2f}' if ko_px else "—"
    g_end_acc  = acc.get("guaranteed_end", "")
    today_str  = date.today().isoformat()
    still_in_g = bool(g_end_acc and today_str <= g_end_acc)

    if a["status"] == "KNOCKED_OUT":
        ko_info = (f'<div style="margin-bottom:10px;padding:8px 12px;background:#f0fdf4;'
                   f'border:1px solid #bbf7d0;border-radius:7px;font-size:12px;color:#15803d">'
                   f'🔴 Knocked out on <strong>{ko_date}</strong> at <strong>{ko_px_str}</strong> '
                   f'(barrier {ko_str})'
                   + (f' · Still accumulating through guaranteed period until <strong>{g_end_acc}</strong>'
                      if still_in_g else '') +
                   f'</div>')
        row2 = (f'<div style="margin-top:14px;padding-top:14px;border-top:1px solid #e2e8f0">'
                f'<div style="font-weight:700;font-size:13px;margin-bottom:10px;color:#22c55e">Equity Position</div>'
                f'{ko_info}'
                f'<div style="display:grid;grid-template-columns:repeat(4,1fr);gap:14px">'
                f'<div><div class="il">Shares owned</div><div class="iv">{total_sh:,}{du_note}</div></div>'
                f'<div><div class="il">Avg cost (strike)</div><div class="iv">{st_str}</div></div>'
                f'<div><div class="il">Cost basis</div><div class="iv">{cb_str}</div></div>'
                f'<div><div class="il">Market value</div><div class="iv">{mv_str}</div></div>'
                f'</div>'
                f'<div style="margin-top:10px;font-size:15px;font-weight:700;color:{pl_clr}">P&amp;L: {pl_str} &nbsp;<span style="font-size:12px;font-weight:400;color:#64748b">@ {pr} live</span></div>'
                f'</div>')
    else:
        row2 = (f'<div style="margin-top:14px;padding-top:14px;border-top:1px solid #e2e8f0">'
                f'<div style="font-weight:700;font-size:13px;margin-bottom:10px;color:#64748b">Accumulated so far</div>'
                f'<div style="display:grid;grid-template-columns:repeat(4,1fr);gap:14px">'
                f'<div><div class="il">Shares so far</div><div class="iv">{total_sh:,}{du_note}</div></div>'
                f'<div><div class="il">Avg cost (strike)</div><div class="iv">{st_str}</div></div>'
                f'<div><div class="il">Cost basis</div><div class="iv">{cb_str}</div></div>'
                f'<div><div class="il">Mkt value</div><div class="iv">{mv_str}</div></div>'
                f'</div>'
                f'<div style="margin-top:10px;font-size:15px;font-weight:700;color:{pl_clr}">Unrealised P&amp;L: {pl_str} &nbsp;<span style="font-size:12px;font-weight:400;color:#64748b">@ {pr} live</span></div>'
                f'</div>')

    return (f'<div class="card">'
            f'<div class="ch"><div>'
            f'<div class="ct">{acc.get("name","Accumulator")} &nbsp;<span class="badge" style="background:{sc}">{sl}</span></div>'
            f'<div class="cm">{acc.get("underlying_name","—")} ({t}) · Strike: {st_str} · Knockout: {ko_str}</div>'
            f'<div class="cm">{acc.get("start_date","—")} → {acc.get("end_date","—")} · Guaranteed until: {acc.get("guaranteed_end","—")}</div>'
            f'</div></div>'
            f'<div style="display:grid;grid-template-columns:repeat(3,1fr);gap:14px">'
            f'<div><div class="il">Current price</div><div class="iv">{pr}</div></div>'
            f'<div><div class="il">vs. KO (close only)</div><div class="iv">{pko}</div></div>'
            f'<div><div class="il">2× leverage below</div><div class="iv" style="color:#dc2626">{st_str}</div></div>'
            f'</div>'
            f'{row2}'
            f'</div>')

def consolidated_holdings():
    """Merge DIRECT_HOLDINGS that share a ticker into one line: total shares,
    weighted-average cost, combined dividends. Single-holding tickers pass through."""
    import re as _re
    groups, order = {}, []
    for h in DIRECT_HOLDINGS:
        t = h.get("ticker", "")
        if t not in groups:
            groups[t] = []; order.append(t)
        groups[t].append(h)
    out = []
    for t in order:
        hs = groups[t]
        if len(hs) == 1:
            out.append(hs[0]); continue
        shares = sum(x.get("shares", 0) for x in hs)
        cost   = sum(x.get("shares", 0) * x.get("purchase_price", 0) for x in hs)
        avg    = cost / shares if shares else 0
        divs   = [d for x in hs for d in x.get("dividends_received", [])]
        base   = _re.sub(r'\s*\(accumulator[^)]*\)', '', hs[0].get("name", "")).strip()
        parts  = ["%g@$%.2f" % (x.get("shares", 0), x.get("purchase_price", 0)) for x in hs]
        merged = dict(hs[0])
        merged.update({
            "shares": shares, "purchase_price": avg, "dividends_received": divs,
            "name": f"{base} (combined accumulator deliveries)",
            "note": "Consolidated " + " + ".join(parts),
        })
        out.append(merged)
    return out

def holding_card(h, prices, prev_closes=None):
    ticker   = h.get("ticker", "")
    current  = prices.get(ticker)
    shares   = h.get("shares", 0)
    purchase = h.get("purchase_price", 0)
    cost     = shares * purchase
    mkt_val  = shares * current if current else None
    pl       = mkt_val - cost if mkt_val is not None else None
    pl_pct   = pl / cost * 100 if (pl is not None and cost) else None
    pl_clr   = "#16a34a" if (pl and pl >= 0) else "#dc2626"
    pr_str   = f'${current:,.2f}' if current else "—"
    mv_str   = f'${mkt_val:,.0f}' if mkt_val is not None else "—"
    pl_str   = (f'{"+" if pl >= 0 else ""}${pl:,.0f} ({pl_pct:+.1f}%)' if pl is not None else "—")

    # ── Intraday % change vs previous session close ──────────────────────────
    prev_c  = (prev_closes or {}).get(ticker)
    if current and prev_c and prev_c > 0:
        intra_pct = (current - prev_c) / prev_c * 100
        intra_clr = "#16a34a" if intra_pct >= 0 else "#dc2626"
        intra_arr = "▲" if intra_pct >= 0 else "▼"
        intra_str = f'{intra_arr} {intra_pct:+.2f}% today'
        intra_html = (f'<span style="display:inline-block;margin-left:8px;padding:2px 8px;'
                      f'border-radius:12px;background:{"#f0fdf4" if intra_pct>=0 else "#fef2f2"};'
                      f'color:{intra_clr};font-size:12px;font-weight:700">{intra_str}</span>')
    else:
        intra_html = '<span style="font-size:11px;color:#94a3b8;margin-left:8px">intraday —</span>'

    # ── Dividends received ───────────────────────────────────────────────────────
    divs = h.get("dividends_received", [])
    total_divs = sum(d.get("amount_usd", 0) for d in divs)
    if divs:
        div_chips = ""
        for d in divs:
            dt = d.get("date", "")
            amt = d.get("amount_usd", 0)
            note = d.get("note", "")
            lbl = dt[5:] if len(dt) >= 7 else dt  # show MM-DD
            div_chips += (f'<span title="{note}" style="display:inline-block;margin:2px 3px;padding:3px 9px;'
                          f'border-radius:12px;background:#f0fdf4;color:#16a34a;font-size:11px;'
                          f'font-weight:700;border:1px solid #bbf7d0">'
                          f'{lbl} +${amt:,.2f}</span>')
        div_section = (f'<div style="margin-top:12px;padding-top:10px;border-top:1px solid #f1f5f9">'
                       f'<div style="font-size:11px;color:#64748b;font-weight:600;margin-bottom:4px">'
                       f'DIVIDENDS RECEIVED — Total: <span style="color:#16a34a">${total_divs:,.2f}</span></div>'
                       f'<div>{div_chips}</div></div>')
    else:
        div_section = ""

    return (f'<div class="card">'
            f'<div class="ch"><div>'
            f'<div class="ct"><span class="tick">{ticker}</span>'
            f'<span class="uname">{h.get("name","")}</span>'
            f'{intra_html}</div>'
            f'<div class="cm">ISIN: {h.get("isin","—")} · {shares:g} shares · Purchased @ ${purchase:,.2f}</div>'
            f'</div>'
            f'<div style="text-align:right"><div class="cprice">{pr_str}</div>'
            f'<div class="cpct" style="color:{pl_clr};font-weight:600">{pl_str}</div></div>'
            f'</div>'
            f'<div style="display:grid;grid-template-columns:repeat(4,1fr);gap:14px">'
            f'<div><div class="il">Shares / Units</div><div class="iv">{shares:g}</div></div>'
            f'<div><div class="il">Prev close</div><div class="iv">{f"${prev_c:,.2f}" if prev_c else "—"}</div></div>'
            f'<div><div class="il">Cost basis</div><div class="iv">${cost:,.0f}</div></div>'
            f'<div><div class="il">Market value</div><div class="iv">{mv_str}</div></div>'
            f'</div>'
            f'{div_section}'
            f'</div>')

def build_html(prices, fcn_stats, alerts, live_mode=False, closes=None, prev_closes=None):
    now = datetime.now().strftime("%d %b %Y, %H:%M")

    # Live FCNs in the main section; autocalled/redeemed FCNs moved to a section at the very bottom
    active_fcns     = [f for f in FCN_POSITIONS if not f.get("autocalled")]
    autocalled_fcns = [f for f in FCN_POSITIONS if f.get("autocalled")]
    fcn_cards            = "".join(fcn_card(f, prices) for f in active_fcns)
    autocalled_fcn_cards = "".join(fcn_card(f, prices) for f in autocalled_fcns)
    redeemed_fcn_sec = (f'<div class="sec" style="color:#94a3b8">Redeemed / Autocalled FCNs (capital returned to cash)</div>{autocalled_fcn_cards}'
                        if autocalled_fcns else "")
    bond_cards  = "".join(bond_card(b) for b in BOND_POSITIONS)
    active_accums  = [a for a in ACCUMULATOR_POSITIONS if not a.get("settled")]
    settled_accums = [a for a in ACCUMULATOR_POSITIONS if a.get("settled")]
    accum_cards        = "".join(accum_card(a, prices, closes) for a in active_accums)
    settled_accum_cards= "".join(accum_card(a, prices, closes) for a in settled_accums)
    accum_sec     = (f'<div class="sec">Accumulator Positions</div>{accum_cards}' if active_accums else "")
    settled_sec   = (f'<div class="sec" style="color:#94a3b8">Completed Accumulators (shares in Direct Holdings)</div>{settled_accum_cards}'
                     if settled_accums else "")
    merged_holdings = consolidated_holdings()
    holding_cards = "".join(holding_card(h, prices, prev_closes) for h in merged_holdings)
    holding_sec   = (f'<div class="sec">Direct Holdings (ETFs &amp; Bond Funds)</div>{holding_cards}' if DIRECT_HOLDINGS else "")

    alert_html = ""
    for level, msg in alerts:
        cls = "ab-e" if level == "error" else "ab-w" if level == "warn" else "ab-g"
        alert_html += f'<div class="ab {cls}">{msg}</div>'

    # ── AUTOCALL / KNOCK-OUT EVENT banner ────────────────────────────────────────
    # Fires ONLY on CONFIRMED events (never proximity, never stale-price guesses):
    #   • FCN autocalls that have been confirmed & flagged (autocalled=True) — shown for 30 days after.
    #   • Accumulator knock-outs — either newly detected on a CONFIRMED daily close >= barrier
    #     (accumulator_status.knocked_out, which uses fetched closes, not intraday/fallback),
    #     or a logged KO within the last 30 days.
    # NOTE: live-price FCN autocall detection is intentionally NOT done here — when the yfinance
    # fetch fails the fallback prices equal each note's initial (100%), which sits above the
    # autocall trigger and would fire false alarms. New FCN autocalls are caught by the upload
    # reconciliation / EOD sweep and then flagged, at which point they appear here.
    from datetime import date as _dtdate
    _today = _dtdate.today()
    def _recent(iso, days=30):
        try:
            return (_today - _dtdate.fromisoformat(iso)).days <= days and _today >= _dtdate.fromisoformat(iso)
        except Exception:
            return False
    # Banner shows an event only until it has been fully booked. Set "event_acked": True on a
    # note/accumulator once its redemption/settlement is recorded, and it drops off the banner.
    _events = []
    for f in FCN_POSITIONS:
        if f.get("event_acked"):
            continue
        if f.get("autocalled") and _recent(f.get("autocall_date", "")):
            _events.append(("AUTOCALLED", f["name"], f.get("notional_usd", 0),
                            f'redeemed early at par on {f.get("autocall_date","")}'))
    for acc in ACCUMULATOR_POSITIONS:
        if acc.get("event_acked"):
            continue
        a_st = accumulator_status(acc, prices, closes)
        kr = a_st.get("ko_record") or {}
        if a_st.get("knocked_out") and _recent(kr.get("ko_date", "")):
            _events.append(("KNOCKED OUT", acc["name"], 0,
                            f'{acc.get("underlying_ticker","")} closed {kr.get("ko_price","?")} ≥ KO barrier '
                            f'{acc.get("knockout_price",0):.2f} on {kr.get("ko_date","")}'))
        elif a_st.get("knocked_out") and not acc.get("settled") and not kr:
            # newly detected on today's confirmed close, not yet logged/processed
            _events.append(("KNOCK-OUT DETECTED", acc["name"], 0,
                            f'{acc.get("underlying_ticker","")} close ≥ KO barrier {acc.get("knockout_price",0):.2f} — confirm & settle'))
    if _events:
        _rows = "".join(
            f'<div style="margin-top:6px;font-size:13px"><strong>{typ}: {name}</strong>'
            + (f' (${notl:,.0f})' if notl else '')
            + f' — {det}</div>' for typ, name, notl, det in _events)
        alert_html = (
            '<div class="ab ab-e" style="border:2px solid #b91c1c;background:#fef2f2">'
            '<div style="font-size:15px;font-weight:800;color:#b91c1c">🔔 AUTOCALL / KNOCK-OUT</div>'
            f'{_rows}'
            '<div style="margin-top:8px;font-size:12px;color:#7f1d1d">Upload the BOS statement so Claude can book the redemption / settle the shares.</div>'
            '</div>' + alert_html)

    # ── Advisory: active FCN that looks AUTOCALLED. Autocall only happens ON a monthly observation
    #    date, so fire ONLY within a few days AFTER an observation date (when today's live prices are a
    #    fair proxy for that date's close) AND all underlyings are at/above the autocall trigger. This
    #    avoids false "likely autocalled" between observations (e.g. a laggard below-trigger on the
    #    observation day that recovers mid-month). Soft amber "verify", live prices only.
    import re as _re2, calendar as _cal2
    _MON = {m: i for i, m in enumerate(
        ["jan","feb","mar","apr","may","jun","jul","aug","sep","oct","nov","dec"], 1)}
    def _true_first_autocall(f):
        # The TRUE first callable date is the first DD-Mon-YYYY token in autocall_freq
        # (e.g. "Autocall from Period 6 (08-Mar-2027)"); fall back to the coupon anchor.
        mm = _re2.search(r'(\d{1,2})[- ]([A-Za-z]{3})[a-z]*[- ](\d{4})', f.get("autocall_freq", ""))
        if mm:
            try:
                return _dtdate(int(mm.group(3)), _MON[mm.group(2).lower()], int(mm.group(1)))
            except Exception:
                pass
        fa = f.get("first_autocall_date", "")
        try:
            return _dtdate.fromisoformat(fa)
        except Exception:
            return None
    def _last_monthly_obs(start, today, n=40):
        # latest monthly observation date (same day-of-month as `start`) that is <= today
        if not start or today < start:
            return None
        y, mo, d, last = start.year, start.month, start.day, None
        for i in range(n):
            mm = mo + i; yy = y + (mm - 1) // 12; mm2 = (mm - 1) % 12 + 1
            od = _dtdate(yy, mm2, min(d, _cal2.monthrange(yy, mm2)[1]))
            if od <= today:
                last = od
            else:
                break
        return last
    _watch = []
    if live_mode:
        for f in FCN_POSITIONS:
            if f.get("autocalled") or f.get("event_acked"):
                continue
            tfa = _true_first_autocall(f)
            if not tfa or _today < tfa:
                continue
            last_obs = _last_monthly_obs(tfa, _today)
            # Only flag in the window just after an observation date (obs close ≈ current price).
            if not last_obs or (_today - last_obs).days > 5:
                continue
            us = [underlying_status(u, prices) for u in f.get("underlyings", [])]
            if not us or any(u.get("current") is None or u.get("ac_lvl") is None for u in us):
                continue
            if all(u["current"] >= u["ac_lvl"] for u in us):   # worst-of: ALL at/above trigger
                det = " · ".join(f'{u["ticker"]} {u["current"]:.2f} ≥ {u["ac_lvl"]:.2f}' for u in us)
                _watch.append((f["name"], f.get("notional_usd", 0), last_obs.isoformat(), det))
    if _watch:
        _wrows = "".join(
            f'<div style="margin-top:6px;font-size:13px"><strong>{name}</strong> (${notl:,.0f}) — obs {obs} · {det}</div>'
            for name, notl, obs, det in _watch)
        alert_html = (
            '<div class="ab" style="border:2px solid #d97706;background:#fffbeb;border-radius:12px;padding:14px 18px;margin-bottom:14px">'
            '<div style="font-size:15px;font-weight:800;color:#b45309">⚠ LIKELY AUTOCALLED — VERIFY</div>'
            '<div style="margin-top:4px;font-size:12px;color:#92400e">A monthly observation date just passed with ALL underlyings at/above the autocall trigger. '
            'Confirm the official closing prices on that observation date — if all held above, the note has autocalled and Claude can book the redemption.</div>'
            f'{_wrows}'
            '</div>' + alert_html)

    # ── Income summary ──────────────────────────────────────────────────────────
    total_monthly_usd = 0.0
    total_annual_usd  = 0.0
    for f in FCN_POSITIONS:
        if f.get("autocalled"):          # redeemed — no forward income
            continue
        n = f.get("notional_usd") or 0
        m = f.get("coupon_monthly_pct") or 0
        a = f.get("coupon_annual_pct") or (m * 12)
        total_monthly_usd += n * m / 100
        total_annual_usd  += n * a / 100
    for b in BOND_POSITIONS:
        inc = b["notional"] * b["coupon_annual_pct"] / 100
        usd = inc * AUDUSD if b["currency"] == "AUD" else inc
        total_annual_usd  += usd
        total_monthly_usd += usd / 12

    total_fcn_rcvd  = sum(c.get("amount_usd", 0) for f in FCN_POSITIONS for c in f.get("coupons_received", []))
    # Bond/AT1 coupons — may be paid in AUD; convert to USD.
    total_bond_aud  = sum(c.get("amount_aud", 0) for b in BOND_POSITIONS for c in b.get("coupons_received", []))
    total_bond_rcvd = (sum(c.get("amount_usd", 0) for b in BOND_POSITIONS for c in b.get("coupons_received", []))
                       + total_bond_aud * AUDUSD)
    total_rcvd      = total_fcn_rcvd + total_bond_rcvd            # all coupons (FCN + bond), USD
    total_divs_rcvd = sum(d.get("amount_usd", 0) for h in DIRECT_HOLDINGS for d in h.get("dividends_received", []))
    total_income_rcvd = total_rcvd + total_divs_rcvd             # coupons + dividends, USD
    n_safe   = sum(1 for s in fcn_stats if s == "SAFE")
    n_watch  = sum(1 for s in fcn_stats if s == "WATCH")
    n_breach = sum(1 for s in fcn_stats if s == "BREACH")

    # ── Portfolio value & P&L ───────────────────────────────────────────────────
    # FCNs & bonds: held at par (no secondary market price available)
    # Autocalled notes are excluded — their par has been redeemed to cash (in TRADES_SINCE_STATEMENT).
    total_fcn_notional = sum((f.get("notional_usd") or 0) for f in FCN_POSITIONS if not f.get("autocalled"))
    total_bond_usd = 0.0
    for b in BOND_POSITIONS:
        n   = b.get("notional", 0)
        usd = n * AUDUSD if b.get("currency") == "AUD" else n
        total_bond_usd += usd

    # Accumulators: cost basis = shares × strike; market value = shares × live price
    # NOTE: settled accumulators are excluded here — their shares are already in DIRECT_HOLDINGS
    total_accum_cost = 0.0
    total_accum_mkt  = 0.0
    accum_pl_computable = True
    for acc in ACCUMULATOR_POSITIONS:
        if acc.get("settled"):
            continue  # shares already counted in DIRECT_HOLDINGS — skip to avoid double-count
        a_st = accumulator_status(acc, prices, closes)
        tot_sh, _, _, _ = _shares_accumulated(acc)
        sp   = acc.get("strike_price") or 0
        cp   = a_st.get("current") or 0
        total_accum_cost += tot_sh * sp
        if cp:
            total_accum_mkt += tot_sh * cp
        else:
            accum_pl_computable = False
    total_accum_pl = total_accum_mkt - total_accum_cost if accum_pl_computable else None

    # Direct holdings: cost basis = shares × purchase price; market value = shares × live price
    total_hold_cost = 0.0
    total_hold_mkt  = 0.0
    hold_pl_computable = True
    for h in DIRECT_HOLDINGS:
        cur = prices.get(h.get("ticker", "")) or 0
        sh  = h.get("shares", 0)
        pp  = h.get("purchase_price", 0)
        total_hold_cost += sh * pp
        if cur:
            total_hold_mkt += sh * cur
        else:
            hold_pl_computable = False
    total_hold_pl = total_hold_mkt - total_hold_cost if hold_pl_computable else None

    # Totals
    # Portfolio value = FCN notional (at par) + bond notional (at par) + accum mkt + holdings mkt
    portfolio_value = (total_fcn_notional + total_bond_usd
                       + total_accum_mkt + total_hold_mkt)
    # Unrealised P&L only on the positions we can price (accumulators + direct holdings)
    priceable_cost  = total_accum_cost + total_hold_cost
    priceable_mkt   = total_accum_mkt  + total_hold_mkt
    unrealised_pl   = priceable_mkt - priceable_cost if (accum_pl_computable and hold_pl_computable) else None
    unrealised_pct  = unrealised_pl / priceable_cost * 100 if (unrealised_pl is not None and priceable_cost) else None

    pv_str  = f'${portfolio_value:,.0f}'
    pl_sign = "+" if (unrealised_pl is not None and unrealised_pl >= 0) else ""
    pl_str_portfolio = (f'{pl_sign}${unrealised_pl:,.0f} ({unrealised_pct:+.1f}%)'
                        if unrealised_pl is not None else '—')
    pl_clr_portfolio = "#16a34a" if (unrealised_pl is not None and unrealised_pl >= 0) else "#dc2626"

    # ── Cash position ───────────────────────────────────────────────────────────
    # Deployed = FCN notionals + bond purchase cost (notional × purchase_price_pct/100, USD equiv)
    #            + direct holdings cost basis
    # Accumulators are forward obligations (not upfront cash) — shown separately
    bond_deployed_usd = 0.0
    for b in BOND_POSITIONS:
        n       = b.get("notional", 0)
        pct     = b.get("purchase_price_pct", 100) / 100
        cost    = n * pct
        usd     = cost * AUDUSD if b.get("currency") == "AUD" else cost
        bond_deployed_usd += usd
    # cash_deployed includes:
    #   • FCN notionals (static)
    #   • Bond purchase cost (static)
    #   • Direct holdings cost basis (static — updates when you add/change positions)
    #   • Accumulator shares purchased so far (auto-updates daily; freezes on KO)
    cash_deployed   = total_fcn_notional + bond_deployed_usd + total_hold_cost + total_accum_cost
    available_cash  = CASH_BALANCE_BOS + CASH_SINCE_STATEMENT
    cash_pct_used   = (TOTAL_CASH_DEPOSITED - available_cash) / TOTAL_CASH_DEPOSITED * 100 if TOTAL_CASH_DEPOSITED else 0
    # Remaining accumulator obligation = shares still to be purchased at strike (if no KO)
    # Use _business_days_between for total (no today cap), minus days already done up to today
    from datetime import timedelta as _timedelta
    _tomorrow = (date.today() + _timedelta(days=1)).isoformat()
    accum_future_obligation = sum(
        (
            _business_days_between(_tomorrow, a["end_date"])
            * a.get("shares_per_day", 1) * a.get("strike_price", 0)
        )
        for a in ACCUMULATOR_POSITIONS
        if accumulator_status(a, prices, closes).get("status") not in ("KNOCKED_OUT", "SETTLED")
    )
    cash_clr = "#16a34a" if available_cash >= 0 else "#dc2626"

    # ── Swissquote account (separate) ────────────────────────────────────────────
    sq_cash = SWISSQUOTE_CASH_BASE + sum(t.get("cost_usd", 0) for t in SWISSQUOTE_TRADES)
    sq_hold_mkt = sq_hold_cost = 0.0
    sq_hold_priceable = True
    for h in SWISSQUOTE_HOLDINGS:
        sh = h.get("shares", 0); pp = h.get("purchase_price", 0); cur = prices.get(h.get("ticker"))
        sq_hold_cost += sh * pp
        if cur: sq_hold_mkt += sh * cur
        else:   sq_hold_priceable = False
    sq_total = sq_cash + sq_hold_mkt
    sq_pl = (sq_hold_mkt - sq_hold_cost) if (sq_hold_priceable and SWISSQUOTE_HOLDINGS) else None

    # ── Combined net worth (BOS + Swissquote) ────────────────────────────────────
    bos_net_worth = portfolio_value + available_cash
    combined_net_worth = bos_net_worth + sq_total
    sq_cash_clr = "#16a34a" if sq_cash >= 0 else "#dc2626"

    # Swissquote section HTML
    sq_holding_cards = "".join(holding_card(h, prices, prev_closes) for h in SWISSQUOTE_HOLDINGS)
    sq_holdings_block = (sq_holding_cards if SWISSQUOTE_HOLDINGS else
        '<div style="background:#fff;border-radius:12px;padding:20px 24px;color:#94a3b8;font-size:13px">'
        'No positions yet — cash only. Send Swissquote trade confirmations and they\'ll appear here.</div>')
    swissquote_section = f"""
  <div class="sec" style="margin-top:28px;border-top:3px solid #e11d48;padding-top:14px">Swissquote Account <span style="font-size:12px;color:#94a3b8;font-weight:400">· 3389202 · via Three Comma Capital · separate from BOS</span></div>
  <div style="background:#fff;border-radius:14px;padding:20px 26px;margin-bottom:16px;box-shadow:0 1px 4px rgba(0,0,0,.09)">
    <div style="display:grid;grid-template-columns:repeat(3,1fr);gap:20px">
      <div><div style="font-size:11px;color:#94a3b8;text-transform:uppercase;letter-spacing:.05em">Account value</div>
        <div style="font-size:24px;font-weight:700;margin-top:4px">${sq_total:,.0f}</div>
        <div style="font-size:11px;color:#64748b;margin-top:3px">Cash + holdings</div></div>
      <div><div style="font-size:11px;color:#94a3b8;text-transform:uppercase;letter-spacing:.05em">Available cash</div>
        <div style="font-size:24px;font-weight:700;margin-top:4px;color:{sq_cash_clr}">${sq_cash:,.0f}</div>
        <div style="font-size:11px;color:#64748b;margin-top:3px">{len(SWISSQUOTE_DEPOSITS)} deposit(s){f" · {len(SWISSQUOTE_TRADES)} trade(s)" if SWISSQUOTE_TRADES else ""}</div></div>
      <div><div style="font-size:11px;color:#94a3b8;text-transform:uppercase;letter-spacing:.05em">Holdings P&amp;L</div>
        <div style="font-size:24px;font-weight:700;margin-top:4px;color:{'#16a34a' if (sq_pl is None or sq_pl>=0) else '#dc2626'}">{('+' if sq_pl>=0 else '')+f'${sq_pl:,.0f}' if sq_pl is not None else '—'}</div>
        <div style="font-size:11px;color:#64748b;margin-top:3px">Unrealised on positions</div></div>
    </div>
  </div>
  {sq_holdings_block}"""

    return f"""<!DOCTYPE html>
<html lang="en">
<head><meta charset="UTF-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Investment Tracker – {OWNER}</title>
<style>{CSS}</style></head>
<body>
<div class="hdr">
  <div><h1>{OWNER} — Investment Tracker</h1><div class="sub">{BANK} Portfolio</div></div>
  <div class="ts">Last updated<br><strong>{now}</strong><br>{"<span id='cd' style='opacity:.7;font-size:11px'>Refreshing in <b id='cds'>30</b>s &nbsp;<button onclick='location.reload()' style='font-size:10px;padding:2px 8px;cursor:pointer;border-radius:4px;border:1px solid #aaa;background:#fff'>↻ Now</button></span>" if live_mode else "<span style='opacity:.6;font-size:10px'>Re-run script to refresh prices</span>"}</div>
</div>
<div class="wrap">
  {alert_html}
  <!-- Combined net worth banner (BOS + Swissquote) -->
  <div style="background:linear-gradient(135deg,#0f172a,#1e293b);border-radius:14px;padding:22px 28px;margin-bottom:18px;box-shadow:0 2px 8px rgba(0,0,0,.18)">
    <div style="font-size:11px;font-weight:700;color:#94a3b8;text-transform:uppercase;letter-spacing:.08em;margin-bottom:10px">Combined Net Worth</div>
    <div style="display:grid;grid-template-columns:repeat(3,1fr);gap:20px;align-items:end">
      <div><div style="font-size:34px;font-weight:800;color:#fff">${combined_net_worth:,.0f}</div>
        <div style="font-size:11px;color:#94a3b8;margin-top:3px">Bank of Singapore + Swissquote</div></div>
      <div><div style="font-size:11px;color:#94a3b8;text-transform:uppercase;letter-spacing:.05em">Bank of Singapore</div>
        <div style="font-size:22px;font-weight:700;color:#e2e8f0;margin-top:3px">${bos_net_worth:,.0f}</div></div>
      <div><div style="font-size:11px;color:#94a3b8;text-transform:uppercase;letter-spacing:.05em">Swissquote</div>
        <div style="font-size:22px;font-weight:700;color:#e2e8f0;margin-top:3px">${sq_total:,.0f}</div></div>
    </div>
  </div>
  <!-- BOS portfolio overview banner -->
  <div style="background:#fff;border-radius:14px;padding:22px 28px;margin-bottom:18px;box-shadow:0 1px 4px rgba(0,0,0,.09)">
    <div style="font-size:11px;font-weight:700;color:#94a3b8;text-transform:uppercase;letter-spacing:.08em;margin-bottom:14px">Bank of Singapore — Portfolio Overview</div>
    <div style="display:grid;grid-template-columns:repeat(4,1fr);gap:20px">
      <div>
        <div style="font-size:11px;color:#94a3b8;text-transform:uppercase;letter-spacing:.05em">Total Value</div>
        <div style="font-size:26px;font-weight:700;margin-top:4px">{pv_str}</div>
        <div style="font-size:11px;color:#64748b;margin-top:3px">FCNs+Bonds at par · Accum+Holdings live</div>
      </div>
      <div>
        <div style="font-size:11px;color:#94a3b8;text-transform:uppercase;letter-spacing:.05em">Unrealised P&amp;L</div>
        <div style="font-size:26px;font-weight:700;margin-top:4px;color:{pl_clr_portfolio}">{pl_str_portfolio}</div>
        <div style="font-size:11px;color:#64748b;margin-top:3px">Accumulators + direct holdings</div>
      </div>
      <div>
        <div style="font-size:11px;color:#94a3b8;text-transform:uppercase;letter-spacing:.05em">Annual income (est.)</div>
        <div style="font-size:26px;font-weight:700;margin-top:4px;color:#16a34a">${total_annual_usd:,.0f}</div>
        <div style="font-size:11px;color:#64748b;margin-top:3px">${total_monthly_usd:,.0f}/month · FCNs &amp; bonds</div>
      </div>
      <div>
        <div style="font-size:11px;color:#94a3b8;text-transform:uppercase;letter-spacing:.05em">FCN coupons received</div>
        <div style="font-size:26px;font-weight:700;margin-top:4px">${total_fcn_rcvd:,.0f}</div>
        <div style="font-size:11px;color:#64748b;margin-top:3px">FCN coupons logged to date</div>
      </div>
      <div>
        <div style="font-size:11px;color:#94a3b8;text-transform:uppercase;letter-spacing:.05em">AT1 bond coupons</div>
        <div style="font-size:26px;font-weight:700;margin-top:4px">${total_bond_rcvd:,.0f}</div>
        <div style="font-size:11px;color:#64748b;margin-top:3px">A${total_bond_aud:,.0f} AUD → USD @ {AUDUSD:.4f}</div>
      </div>
      <div>
        <div style="font-size:11px;color:#94a3b8;text-transform:uppercase;letter-spacing:.05em">Dividends received</div>
        <div style="font-size:26px;font-weight:700;margin-top:4px;color:#16a34a">${total_divs_rcvd:,.0f}</div>
        <div style="font-size:11px;color:#64748b;margin-top:3px">ETF &amp; fund distributions to date</div>
      </div>
      <div>
        <div style="font-size:11px;color:#94a3b8;text-transform:uppercase;letter-spacing:.05em">Total income received</div>
        <div style="font-size:26px;font-weight:700;margin-top:4px;color:#16a34a">${total_income_rcvd:,.0f}</div>
        <div style="font-size:11px;color:#64748b;margin-top:3px">Coupons + AT1 + dividends to date</div>
      </div>
    </div>
    <!-- Cash position row -->
    <div style="margin-top:18px;padding-top:16px;border-top:1px solid #f1f5f9">
      <div style="font-size:11px;font-weight:700;color:#94a3b8;text-transform:uppercase;letter-spacing:.08em;margin-bottom:12px">Cash Position</div>
      <div style="display:grid;grid-template-columns:repeat(4,1fr);gap:20px">
        <div>
          <div style="font-size:11px;color:#94a3b8;text-transform:uppercase;letter-spacing:.05em">Total deposited</div>
          <div style="font-size:20px;font-weight:700;margin-top:3px">${TOTAL_CASH_DEPOSITED:,.0f}</div>
          <div style="font-size:11px;color:#64748b;margin-top:2px">{len(CASH_TRANSFERS)} SWIFT transfers</div>
        </div>
        <div>
          <div style="font-size:11px;color:#94a3b8;text-transform:uppercase;letter-spacing:.05em">Deployed in positions</div>
          <div style="font-size:20px;font-weight:700;margin-top:3px">${cash_deployed:,.0f}</div>
          <div style="font-size:11px;color:#64748b;margin-top:2px">FCNs · AT1 · ETFs &amp; funds ({cash_pct_used:.0f}% of deposits)</div>
        </div>
        <div>
          <div style="font-size:11px;color:#94a3b8;text-transform:uppercase;letter-spacing:.05em">Available cash</div>
          <div style="font-size:20px;font-weight:700;margin-top:3px;color:{cash_clr}">${available_cash:,.0f}</div>
          <div style="font-size:11px;color:#64748b;margin-top:2px">BOS {CASH_BALANCE_DATE}{f" · {len(TRADES_SINCE_STATEMENT)} trade(s) since" if TRADES_SINCE_STATEMENT else ""}</div>
        </div>
        <div>
          <div style="font-size:11px;color:#94a3b8;text-transform:uppercase;letter-spacing:.05em">Remaining accum. obligation</div>
          <div style="font-size:20px;font-weight:700;margin-top:3px;color:#f59e0b">${accum_future_obligation:,.0f}</div>
          <div style="font-size:11px;color:#64748b;margin-top:2px">Shares still to buy at strike · excl. KO'd</div>
        </div>
      </div>
      <!-- Cash bar -->
      <div style="margin-top:14px;background:#f1f5f9;border-radius:6px;height:8px;overflow:hidden">
        <div style="height:100%;width:{min(cash_pct_used,100):.1f}%;background:#3b82f6;border-radius:6px"></div>
      </div>
      <div style="display:flex;justify-content:space-between;font-size:10px;color:#94a3b8;margin-top:4px">
        <span>Deployed {cash_pct_used:.0f}%</span><span>Available {100-cash_pct_used:.0f}%</span>
      </div>
    </div>
    <!-- Asset breakdown -->
    <div style="margin-top:14px;padding-top:14px;border-top:1px solid #f1f5f9;display:grid;grid-template-columns:repeat(4,1fr);gap:12px;font-size:12px;color:#64748b">
      <div><span style="font-weight:600;color:#334155">FCNs</span> &nbsp;${total_fcn_notional:,.0f} notional</div>
      <div><span style="font-weight:600;color:#334155">Bonds/AT1</span> &nbsp;${bond_deployed_usd:,.0f} deployed</div>
      <div><span style="font-weight:600;color:#334155">Accumulators</span> &nbsp;deployed ${total_accum_cost:,.0f} (shares×strike) → mkt ${total_accum_mkt:,.0f}</div>
      <div><span style="font-weight:600;color:#334155">Direct holdings</span> &nbsp;cost ${total_hold_cost:,.0f} → mkt ${total_hold_mkt:,.0f}</div>
    </div>
  </div>
  <!-- FCN stats row -->
  <div class="sg">
    <div class="sc"><div class="sl">FCN Positions</div>
      <div class="sv">{sum(1 for f in FCN_POSITIONS if not f.get("autocalled"))}</div>
      <div class="ss">{n_safe} safe · {n_watch} watch · {n_breach} breach · {sum(1 for f in FCN_POSITIONS if f.get("autocalled"))} autocalled</div></div>
    <div class="sc"><div class="sl">Accumulator positions</div>
      <div class="sv">{len(active_accums)}</div>
      <div class="ss">Active · {len(settled_accums)} settled</div></div>
    <div class="sc"><div class="sl">Bond / AT1 positions</div>
      <div class="sv">{len(BOND_POSITIONS)}</div>
      <div class="ss">Fixed income</div></div>
    <div class="sc"><div class="sl">Direct holdings</div>
      <div class="sv">{len(merged_holdings)}</div>
      <div class="ss">ETFs &amp; bond funds</div></div>
  </div>
  <div class="sec">Fixed Coupon Note (FCN) Positions</div>
  {fcn_cards}
  <div class="sec">Bond & AT1 Positions</div>
  {bond_cards}
  {accum_sec}
  {holding_sec}
  {swissquote_section}
  {redeemed_fcn_sec}
  {settled_sec}
</div>
<footer>Generated {now} · Live prices via Yahoo Finance{"" if not live_mode else " · Auto-refreshing every 30s"}</footer>
{"<script>(function(){{var m=location.hash.match(/#sy=([0-9]+)/);if(m){{var sy=+m[1];history.replaceState(null,'',location.pathname);setTimeout(function(){{window.scrollTo(0,sy);}},80);}}var s=30,el=document.getElementById('cds');var iv=setInterval(function(){{s--;if(!el)el=document.getElementById('cds');if(el)el.textContent=s;if(s<=0){{clearInterval(iv);history.replaceState(null,'','#sy='+Math.round(window.scrollY));location.reload();}}}},1000);}})();</script>" if live_mode else ""}
</body></html>"""

# ═════════════════════════════════════════════════════════════════════════════
#  SHARED HELPERS
# ═════════════════════════════════════════════════════════════════════════════

def _all_tickers():
    """Return tickers for live yfinance fetch. Skips manual_price_only holdings."""
    tickers = []
    for f in FCN_POSITIONS:
        tickers.extend(u["ticker"] for u in f.get("underlyings", []))
    for a in ACCUMULATOR_POSITIONS:
        if a.get("underlying_ticker"):
            tickers.append(a["underlying_ticker"])
    for h in DIRECT_HOLDINGS:
        if h.get("ticker") and not h.get("manual_price_only"):
            tickers.append(h["ticker"])
    return list(dict.fromkeys(tickers))

def _merge_manual_prices(prices: dict) -> dict:
    """Re-inject any MANUAL_PRICES entries not in the live-fetched dict.
    This ensures manual_price_only holdings (e.g. bond fund NAVs keyed by
    ISIN) survive every cache refresh and are never dropped."""
    for k, v in MANUAL_PRICES.items():
        if k not in prices:
            prices[k] = v
    return prices

def _fetch_with_fallback(tickers):
    """Returns (prices, prev_closes) — prev_closes maps ticker → previous session close."""
    try:
        prices, prev_closes = fetch_prices(tickers)
    except Exception as e:
        print(f"  ⚠ yfinance error ({e}), falling back to manual prices")
        prices, prev_closes = {}, {}
    missing = [t for t in tickers if t not in prices]
    if missing:
        filled = {t: MANUAL_PRICES[t] for t in missing if t in MANUAL_PRICES}
        if filled:
            src = "manual prices" if not prices else f"manual fallback for {', '.join(filled)}"
            print(f"  📋 Using {src} (as of {MANUAL_PRICES_DATE})")
        prices.update(filled)
    # Try live fund NAVs (Man Group + Polar Capital) — overwrite manual prices if successful
    fund_navs = _fetch_man_fund_navs()
    if fund_navs:
        prices.update(fund_navs)
    else:
        # Always re-merge manual-only prices (bond funds etc.) after every fetch
        _merge_manual_prices(prices)
    return prices, prev_closes

def _compute_alerts(prices, closes=None):
    from datetime import date as _d
    _today = _d.today()
    alerts    = []
    fcn_stats = []
    for f in FCN_POSITIONS:
        if f.get("autocalled"):
            continue  # redeemed — no barrier alerts or status
        _euro, _nf = _note_ki_flags(f)
        us = [underlying_status(u, prices, _euro, _nf) for u in f.get("underlyings", [])]
        statuses = [u["status"] for u in us]
        st = ("BREACH" if "BREACH" in statuses else
              "WATCH"  if "WATCH"  in statuses else
              "SAFE"   if "SAFE"   in statuses else "UNKNOWN")
        fcn_stats.append(st)
        # KI here is EUROPEAN — only evaluated at the Final Valuation Date. An underlying dipping toward
        # (or below) the KI mid-life has NO effect; it can recover before final valuation. So only surface
        # KI alerts within ~45 days of maturity (the final-valuation window); suppress the rest as noise.
        try:
            near_final = (_d.fromisoformat(f.get("maturity_date", "")) - _today).days <= 45
        except Exception:
            near_final = False
        if near_final and st == "BREACH":
            alerts.append(("error", f"🔴 KI BREACH (near final valuation): {f['name']} — an underlying is below knock-in."))
        elif near_final and st == "WATCH":
            alerts.append(("warn", f"⚠ APPROACHING KI (near final valuation): {f['name']} — an underlying within 20% of knock-in."))
    for a in ACCUMULATOR_POSITIONS:
        s = accumulator_status(a, prices, closes)
        if s["status"] == "DOUBLE_UP":
            alerts.append(("error", f'🔴 2× LEVERAGE: {a.get("name","Accumulator")} — {a.get("underlying_ticker")} is BELOW strike price!'))
        elif s["status"] == "KNOCKED_OUT":
            alerts.append(("info", f'✓ KNOCKED OUT: {a.get("name","Accumulator")} — closing price confirmed KO barrier breached.'))
        elif s["status"] == "NEAR_KO":
            alerts.append(("warn", f'⚠ ABOVE KO INTRADAY: {a.get("name","Accumulator")} — {a.get("underlying_ticker")} is above KO barrier intraday. KO confirmed only at market close.'))
    if not alerts:
        alerts.append(("info", "✓ All clear — no barrier breaches detected across all positions."))
    return fcn_stats, alerts

# ═════════════════════════════════════════════════════════════════════════════
#  LIVE SERVER  (default mode)
# ═════════════════════════════════════════════════════════════════════════════

_price_cache      = {"prices": {}, "ts": 0.0}
_close_cache      = {"closes": {}, "ts": 0.0}   # last confirmed daily closes (for KO check)
_prev_close_cache = {"closes": {}, "ts": 0.0}   # previous session close (for intraday % change)
_cache_lock       = threading.Lock()
CACHE_TTL_SEC = 30
CLOSE_TTL_SEC = 300  # refresh closing prices every 5 min (they only change at market close)

_accum_tickers = list({a["underlying_ticker"] for a in ACCUMULATOR_POSITIONS})

def _background_refresh(tickers, interval=30):
    """Silently refresh prices every `interval` seconds in a background thread.
    HTTP requests always return from cache instantly — no browser timeouts.
    Uses .update() (merge) not full replacement so manual-only entries
    (e.g. bond fund ISINs) seeded at startup are never evicted."""
    close_last = 0.0
    while True:
        try:
            time.sleep(interval)
            print(f"📡 [{datetime.now().strftime('%H:%M:%S')}] Refreshing prices...")
            p, pc = _fetch_with_fallback(tickers)
            with _cache_lock:
                _price_cache["prices"].update(p)    # merge, not replace
                _price_cache["ts"]      = time.time()
                _prev_close_cache["closes"].update(pc)
                _prev_close_cache["ts"] = time.time()
            print(f"   ✓ Done")
            # Refresh closing prices every 5 min (used for accumulator KO checks)
            if time.time() - close_last > CLOSE_TTL_SEC:
                c, cdates = fetch_close_prices(_accum_tickers)
                with _cache_lock:
                    _close_cache["closes"].update(c)
                    _close_cache["ts"] = time.time()
                _update_ko_log(c, cdates)   # permanent KO check first
                _update_du_log(c, cdates)   # then log any new 2× days
                close_last = time.time()
        except Exception as e:
            print(f"  ⚠ Background refresh error: {e}")

def _cached_prices():
    """Return cached prices instantly (never blocks on network)."""
    with _cache_lock:
        return dict(_price_cache["prices"])

def _cached_closes():
    """Return cached daily closing prices (for accumulator KO checks)."""
    with _cache_lock:
        return dict(_close_cache["closes"])

def _cached_prev_closes():
    """Return cached previous-session closes (for intraday % change on holding cards)."""
    with _cache_lock:
        return dict(_prev_close_cache["closes"])

class _Handler(BaseHTTPRequestHandler):
    def _check_auth(self):
        """Return True if request has valid Basic Auth credentials."""
        import base64
        auth = self.headers.get("Authorization", "")
        if not auth.startswith("Basic "):
            return False
        try:
            decoded = base64.b64decode(auth[6:]).decode("utf-8")
            user, _, pwd = decoded.partition(":")
            return user == DASHBOARD_USER and pwd == DASHBOARD_PASSWORD
        except Exception:
            return False

    def _require_auth(self):
        """Send 401 and return False so caller can bail out."""
        self.send_response(401)
        self.send_header("WWW-Authenticate", 'Basic realm="ALPA Portfolio"')
        self.send_header("Content-Type", "text/plain")
        self.end_headers()
        self.wfile.write(b"Unauthorised")
        return False

    def do_GET(self):
        if not self._check_auth():
            self._require_auth(); return

        if self.path == "/favicon.ico":
            self.send_response(204); self.end_headers(); return

        # /debug — dump live price cache as JSON (diagnostic endpoint)
        if self.path == "/debug":
            import json as _json
            prices = _cached_prices()
            body = _json.dumps({"ts": _price_cache["ts"], "prices": prices}, indent=2).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)
            return

        if self.path != "/":
            self.send_response(404); self.end_headers(); return

        prices            = _cached_prices()
        closes            = _cached_closes()
        prev_closes       = _cached_prev_closes()
        fcn_stats, alerts = _compute_alerts(prices, closes)
        html              = build_html(prices, fcn_stats, alerts, live_mode=True, closes=closes, prev_closes=prev_closes)

        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(html.encode("utf-8"))

    def log_message(self, fmt, *args):
        pass  # silence request logs

def serve(port=None, open_browser=True):
    port = port or int(os.environ.get("PORT", 8765))
    print(f"\n{'═'*52}")
    print(f"  Investment Tracker — {OWNER}  [LIVE MODE]")
    print(f"{'═'*52}")
    print(f"  🌐  http://0.0.0.0:{port}")
    print(f"  📡  Prices refresh every {CACHE_TTL_SEC}s automatically")
    print(f"  ⌨   Press Ctrl+C to stop\n")

    # Seed cache with manual prices instantly so server is responsive immediately
    with _cache_lock:
        _price_cache["prices"] = dict(MANUAL_PRICES)
        _price_cache["ts"]     = time.time()
    print(f"   ✓ Server starting (manual prices loaded, live fetch in background)\n")

    tickers = _all_tickers()

    # Fetch live prices AND closing prices in a background thread
    def _initial_live_fetch():
        print(f"📡 [{datetime.now().strftime('%H:%M:%S')}] Fetching live prices...")
        p, pc = _fetch_with_fallback(tickers)
        with _cache_lock:
            _price_cache["prices"].update(p)        # merge into manual-seeded cache
            _price_cache["ts"]      = time.time()
            _prev_close_cache["closes"].update(pc)
            _prev_close_cache["ts"] = time.time()
        print(f"   ✓ Live prices loaded — {len(p)} tickers")
        # Also fetch closing prices for accumulator KO checks + 2× logging
        c, cdates = fetch_close_prices(_accum_tickers)
        with _cache_lock:
            _close_cache["closes"].update(c)
            _close_cache["ts"] = time.time()
        _update_ko_log(c, cdates)
        _update_du_log(c, cdates)
        print(f"   ✓ Close prices loaded — {c}")

    init_t = threading.Thread(target=_initial_live_fetch, daemon=True)
    init_t.start()

    # Background refresh every 30s
    bg = threading.Thread(target=_background_refresh, args=(tickers, CACHE_TTL_SEC), daemon=True)
    bg.start()

    if open_browser:
        webbrowser.open(f"http://localhost:{port}")
    server = HTTPServer(("0.0.0.0", port), _Handler)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n🛑 Server stopped.")

# ═════════════════════════════════════════════════════════════════════════════
#  ONCE MODE  (--once flag: generate static HTML file and exit)
# ═════════════════════════════════════════════════════════════════════════════

def main():
    print(f"\n{'═'*52}")
    print(f"  Investment Tracker — {OWNER}  [FILE MODE]")
    print(f"{'═'*52}\n")

    prices, prev_closes = _fetch_with_fallback(_all_tickers())
    closes, cdates      = fetch_close_prices(_accum_tickers)
    _update_ko_log(closes, cdates)
    _update_du_log(closes, cdates)
    fcn_stats, alerts   = _compute_alerts(prices, closes)
    print(f"\n  Prices: {prices}\n")

    html = build_html(prices, fcn_stats, alerts, live_mode=False, closes=closes, prev_closes=prev_closes)
    out  = Path(__file__).parent / "investment_dashboard.html"
    out.write_text(html, encoding="utf-8")
    print(f"✅ Dashboard saved: {out}")
    webbrowser.open(out.as_uri())

if __name__ == "__main__":
    if "--once" in sys.argv:
        main()                              # generate static file and open it
    elif "--background" in sys.argv:
        serve(open_browser=False)           # silent background service (no auto-open)
    else:
        # Don't try to open a browser when running on a remote server (Render sets PORT)
        on_server = "PORT" in os.environ
        serve(open_browser=not on_server)   # start live web server
