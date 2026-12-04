#!/usr/bin/env python3
"""Token Due-Diligence Agent — v1 (CLI).

Usage:
    python3 src/report.py DezXAZ8z7PnrnRJjz3wXBoRgixCa6xjnB7YaB1pPB263   # BONK by mint
    python3 src/report.py bonk                                            # by CoinGecko id
    python3 src/report.py JUP                                             # by ticker
    python3 src/report.py bonk --output examples/sample-report.md

Data sources (no API key required for the base report):
  - CoinGecko public API      /coins/markets, /coins/{id},
                              /coins/{id}/market_chart
                              (if COINGECKO_API_KEY is set, the Pro base URL
                              https://pro-api.coingecko.com/api/v3 and the
                              x-cg-pro-api-key header are used instead)
  - GeckoTerminal API         /networks/solana/tokens/{mint} (+ /pools)
                              — CoinGecko's on-chain API, network = solana
  - Solana JSON RPC           getAccountInfo (mint authority / freeze
                              authority / supply), getTokenLargestAccounts

Holder concentration is sourced in this order:
  1. CoinGecko Pro on-chain top_holders (only when COINGECKO_API_KEY is
     set): GET pro-api.coingecko.com/api/v3/onchain/networks/solana/
     tokens/{mint}/top_holders — percentages come straight from the API.
  2. Solana RPC getTokenLargestAccounts (multi-endpoint fallback in
     onchain.py), shares derived from the mint's total supply.
  3. If both fail, concentration is reported as a data gap — never
     estimated or invented.

Every figure in the memo names the endpoint it came from. Anything no
source could provide is reported as "not available" — never guessed.
The risk rating is a transparent, rule-based score: every signal, its
threshold and its point value are printed in the report.
"""
import argparse
import json
import os
import re
import statistics
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import onchain  # noqa: E402  (GeckoTerminal + Solana RPC helpers)

CG_PUBLIC = "https://api.coingecko.com/api/v3"
CG_PRO = "https://pro-api.coingecko.com/api/v3"
UA = {"User-Agent": "token-diligence-agent/1.0", "Accept": "application/json"}

TICKER_MAP = {
    "SOL": "solana", "BONK": "bonk", "JUP": "jupiter-exchange-solana",
    "WIF": "dogwifcoin", "POPCAT": "popcat", "RAY": "raydium",
    "ORCA": "orca", "PYTH": "pyth-network", "JTO": "jito-governance-token",
    "RENDER": "render-token", "USDC": "usd-coin", "USDT": "tether",
    "MEW": "cat-in-a-dogs-world", "BOME": "book-of-meme",
}
BASE58_RE = re.compile(r"^[1-9A-HJ-NP-Za-km-z]{32,44}$")


# --------------------------------------------------------------------------
# HTTP helpers
# --------------------------------------------------------------------------
def cg_base_and_headers():
    key = os.environ.get("COINGECKO_API_KEY", "").strip()
    if key:
        return CG_PRO, {"x-cg-pro-api-key": key}
    return CG_PUBLIC, {}


def get_json(url, headers=None, retries=3):
    last = None
    for attempt in range(retries):
        try:
            req = urllib.request.Request(url, headers={**UA, **(headers or {})})
            with urllib.request.urlopen(req, timeout=25) as resp:
                return json.load(resp)
        except urllib.error.HTTPError as e:
            last = e
            if e.code in (429, 500, 502, 503) and attempt < retries - 1:
                time.sleep(3 * (attempt + 1))
                continue
            raise
        except Exception as e:
            last = e
            if attempt < retries - 1:
                time.sleep(2 * (attempt + 1))
                continue
            raise
    raise last


class Sources:
    """Tracks every endpoint call so the report can cite what worked."""

    def __init__(self):
        self.rows = []  # (label, url_or_method, status)

    def ok(self, label, ref):
        self.rows.append((label, ref, "OK"))

    def fail(self, label, ref, err):
        self.rows.append((label, ref, f"FAILED ({err})"))


# --------------------------------------------------------------------------
# Formatting helpers
# --------------------------------------------------------------------------
def fnum(v, digits=0):
    if v is None:
        return "n/a"
    try:
        return f"{float(v):,.{digits}f}"
    except (TypeError, ValueError):
        return "n/a"


def fprice(v):
    if v is None:
        return "n/a"
    v = float(v)
    if v >= 1:
        return f"${v:,.4f}".rstrip("0").rstrip(".")
    return f"${v:.10f}".rstrip("0").rstrip(".")


def fpct(v, signed=True):
    if v is None:
        return "n/a"
    return f"{float(v):+.2f}%" if signed else f"{float(v):.2f}%"


def fshare(part, whole):
    if not part or not whole:
        return None
    return float(part) / float(whole) * 100


# --------------------------------------------------------------------------
# Risk model — transparent rules, printed verbatim in the report
# --------------------------------------------------------------------------
def risk_signals(ctx):
    """Returns (score, [(signal, points, evidence), ...]).

    Thresholds are deliberately simple and conservative; they are a
    screening heuristic, not investment advice.
    """
    sig = []

    def add(name, points, evidence):
        if points:
            sig.append((name, points, evidence))

    liq = ctx.get("total_pool_reserve_usd")
    if liq is not None:
        if liq < 100_000:
            add("Very thin on-chain liquidity", 3,
                f"top pools hold ${fnum(liq)} total reserve (GeckoTerminal pools)")
        elif liq < 1_000_000:
            add("Thin on-chain liquidity", 2,
                f"top pools hold ${fnum(liq)} total reserve (GeckoTerminal pools)")
        elif liq < 10_000_000:
            add("Modest on-chain liquidity", 1,
                f"top pools hold ${fnum(liq)} total reserve (GeckoTerminal pools)")

    share = ctx.get("top_pool_share_pct")
    if share is not None and share > 80:
        add("Liquidity concentrated in a single pool", 1,
            f"largest pool = {share:.1f}% of top-pool reserve")

    # Holder concentration — thresholds (transparent, screening only):
    #   top 10 holders > 50% of supply -> +2 ; > 30% -> +1
    #   single largest holder > 20% of supply -> +2 ; > 10% -> +1
    # The two signals can stack (max +4 from concentration). The evidence
    # string names whichever source actually supplied the data on this
    # run: CoinGecko Pro top_holders, or Solana RPC largest accounts.
    holder_src = ctx.get("holder_source") or "holder data"
    top10 = ctx.get("top10_share_pct")
    if top10 is not None:
        if top10 > 50:
            add("Top 10 holders hold >50% of supply", 2,
                f"top 10 holders = {top10:.1f}% of supply ({holder_src})")
        elif top10 > 30:
            add("Top 10 holders hold >30% of supply", 1,
                f"top 10 holders = {top10:.1f}% of supply ({holder_src})")
    top1 = ctx.get("top1_share_pct")
    if top1 is not None:
        if top1 > 20:
            add("Single largest holder holds >20% of supply", 2,
                f"largest holder = {top1:.1f}% of supply ({holder_src})")
        elif top1 > 10:
            add("Single largest holder holds >10% of supply", 1,
                f"largest holder = {top1:.1f}% of supply ({holder_src})")

    if ctx.get("mint_authority_set"):
        add("Mint authority still set (supply can be increased)", 2,
            "Solana RPC getAccountInfo: mintAuthority is not null")
    if ctx.get("freeze_authority_set"):
        add("Freeze authority still set (accounts can be frozen)", 2,
            "Solana RPC getAccountInfo: freezeAuthority is not null")

    vol = ctx.get("volatility_pct")
    if vol is not None:
        if vol > 10:
            add("Very high 7-day price volatility", 2,
                f"7-day stdev/mean = {vol:.2f}% (CoinGecko market_chart)")
        elif vol > 5:
            add("High 7-day price volatility", 1,
                f"7-day stdev/mean = {vol:.2f}% (CoinGecko market_chart)")

    chg7 = ctx.get("change_7d_pct")
    if chg7 is not None and abs(chg7) >= 20:
        add("Large 7-day price move", 1, f"7-day change {fpct(chg7)}")

    vm = ctx.get("volume_mcap_ratio")
    if vm is not None:
        if vm < 0.02:
            add("Very low turnover vs market cap", 1,
                f"24h volume / market cap = {vm:.3f} (CoinGecko markets)")
        elif vm > 1.0:
            add("24h volume exceeds market cap (heavy churn)", 1,
                f"24h volume / market cap = {vm:.3f} (CoinGecko markets)")

    mcap = ctx.get("market_cap_usd")
    if mcap is not None and mcap < 10_000_000:
        add("Micro market cap (<$10M)", 1, f"market cap ${fnum(mcap)}")

    dd = ctx.get("ath_drawdown_pct")
    if dd is not None and dd <= -90:
        add("Price >90% below all-time high", 1,
            f"ATH change {fpct(dd)} (CoinGecko markets)")

    score = sum(p for _, p, _ in sig)
    if score <= 1:
        level = "LOW"
    elif score <= 4:
        level = "MEDIUM"
    elif score <= 7:
        level = "HIGH"
    else:
        level = "VERY HIGH"
    return score, level, sig


# --------------------------------------------------------------------------
# Main
# --------------------------------------------------------------------------
def resolve(token_input, src):
    """Returns (coin_id, mint_address). Either may be None."""
    token_input = token_input.strip()
    if BASE58_RE.match(token_input) and token_input not in TICKER_MAP.values():
        # Looks like a Solana mint address.
        mint = token_input
        coin_id = None
        try:
            gt = onchain.gt_token(mint)
            attrs = (gt.get("data") or {}).get("attributes") or {}
            coin_id = attrs.get("coingecko_coin_id")
            src.ok("GeckoTerminal token (resolve mint -> CoinGecko id)",
                   f"GET api.geckoterminal.com/api/v2/networks/solana/tokens/{mint}")
        except Exception as e:
            src.fail("GeckoTerminal token (resolve)", mint, e)
        return coin_id, mint
    # Ticker or CoinGecko id.
    coin_id = TICKER_MAP.get(token_input.upper(), token_input.lower())
    return coin_id, None


def main(argv=None):
    ap = argparse.ArgumentParser(description="Token Due-Diligence Agent (v1)")
    ap.add_argument("token", help="Solana mint address, CoinGecko coin id, or ticker (BONK, JUP, ...)")
    ap.add_argument("--output", "-o", help="Also write the memo to this Markdown file")
    ap.add_argument("--days", type=int, default=7, help="Price-history window for volatility (default 7)")
    args = ap.parse_args(argv)

    src = Sources()
    fetched_at = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    base, cg_headers = cg_base_and_headers()
    key_mode = "Pro (COINGECKO_API_KEY set)" if cg_headers else "public free tier (no key)"

    coin_id, mint = resolve(args.token, src)

    # --- CoinGecko coin detail (platforms -> mint, categories) -------------
    coin_detail = {}
    if coin_id:
        try:
            coin_detail = get_json(
                f"{base}/coins/{coin_id}?localization=false&tickers=false"
                "&market_data=false&community_data=false&developer_data=false",
                cg_headers)
            src.ok("CoinGecko coin detail (platforms, categories)",
                   f"GET {base}/coins/{coin_id}")
            if not mint:
                mint = ((coin_detail.get("platforms") or {}).get("solana") or None)
        except Exception as e:
            src.fail("CoinGecko coin detail", f"GET {base}/coins/{coin_id}", e)
        time.sleep(1)

    if not coin_id and not mint:
        print(f"Could not resolve '{args.token}' to a Solana token.", file=sys.stderr)
        return 2

    # --- CoinGecko markets snapshot ----------------------------------------
    market = {}
    if coin_id:
        try:
            rows = get_json(
                f"{base}/coins/markets?vs_currency=usd&ids={coin_id}"
                "&price_change_percentage=24h,7d", cg_headers)
            if rows:
                market = rows[0]
                src.ok("CoinGecko markets (price, mcap, FDV, volume, ATH)",
                       f"GET {base}/coins/markets?ids={coin_id}")
            else:
                src.fail("CoinGecko markets", coin_id, "empty result")
        except Exception as e:
            src.fail("CoinGecko markets", coin_id, e)
        time.sleep(1)

    # --- CoinGecko price history -------------------------------------------
    prices = []
    if coin_id:
        try:
            chart = get_json(
                f"{base}/coins/{coin_id}/market_chart?vs_currency=usd&days={args.days}",
                cg_headers)
            prices = [p[1] for p in chart.get("prices", [])]
            src.ok(f"CoinGecko market_chart ({args.days}d prices)",
                   f"GET {base}/coins/{coin_id}/market_chart?days={args.days}")
        except Exception as e:
            src.fail("CoinGecko market_chart", coin_id, e)
        time.sleep(1)

    # --- GeckoTerminal token + pools ---------------------------------------
    gt_attrs, pools = {}, []
    if mint:
        try:
            gt = onchain.gt_token(mint)
            gt_attrs = (gt.get("data") or {}).get("attributes") or {}
            src.ok("GeckoTerminal token (on-chain price, FDV, supply)",
                   f"GET api.geckoterminal.com/api/v2/networks/solana/tokens/{mint}")
        except Exception as e:
            src.fail("GeckoTerminal token", mint, e)
        try:
            gp = onchain.gt_top_pools(mint)
            for p in gp.get("data", []):
                a = p.get("attributes") or {}
                dex = (((p.get("relationships") or {}).get("dex") or {})
                       .get("data") or {}).get("id", "")
                pools.append({
                    "name": a.get("name"), "dex": dex,
                    "reserve": float(a.get("reserve_in_usd") or 0),
                    "vol24": float(((a.get("volume_usd") or {}).get("h24")) or 0),
                    "chg24": ((a.get("price_change_percentage") or {}).get("h24")),
                    "created": a.get("pool_created_at"),
                })
            pools.sort(key=lambda p: p["reserve"], reverse=True)
            src.ok("GeckoTerminal top pools (liquidity / reserve)",
                   f"GET api.geckoterminal.com/api/v2/networks/solana/tokens/{mint}/pools")
        except Exception as e:
            src.fail("GeckoTerminal top pools", mint, e)

    # --- Solana RPC: mint controls -------------------------------------------
    mint_info = {}
    if mint:
        try:
            mint_info = onchain.solana_mint_info(mint)
            src.ok("Solana RPC getAccountInfo (mint/freeze authority, supply)",
                   "POST Solana RPC getAccountInfo (jsonParsed), multi-endpoint fallback")
        except Exception as e:
            src.fail("Solana RPC getAccountInfo",
                     "POST Solana RPC getAccountInfo (jsonParsed)", e)

    # --- Holder concentration: CoinGecko Pro top_holders first, RPC fallback -
    # Priority: (1) CoinGecko Pro top_holders — only when COINGECKO_API_KEY
    # is set; (2) Solana RPC getTokenLargestAccounts (multi-endpoint
    # fallback in onchain.py); (3) both failed -> data gap in the report.
    pro_holders = None
    largest = []
    cg_key = os.environ.get("COINGECKO_API_KEY", "").strip()
    if mint and cg_key:
        try:
            pro_holders = onchain.cg_pro_top_holders(mint, cg_key)
            src.ok("CoinGecko Pro top_holders (holder concentration, primary)",
                   f"GET {CG_PRO}/onchain/networks/solana/tokens/{mint}/top_holders")
        except Exception as e:
            src.fail("CoinGecko Pro top_holders (holder concentration, primary)",
                     f"GET {CG_PRO}/onchain/networks/solana/tokens/{mint}/top_holders", e)
            pro_holders = None
    if mint and pro_holders is None:
        time.sleep(3)  # public RPC is rate-limited; space the calls out
        try:
            largest = onchain.solana_largest_accounts(mint)
            src.ok("Solana RPC getTokenLargestAccounts (concentration, fallback)",
                   "POST Solana RPC getTokenLargestAccounts, multi-endpoint fallback")
        except Exception as e:
            src.fail("Solana RPC getTokenLargestAccounts (concentration, fallback)",
                     "POST Solana RPC getTokenLargestAccounts", e)

    # --- Comparables: market-cap rank neighbours (top-250 page) -------------
    peers = []
    rank = market.get("market_cap_rank")
    if rank and rank <= 250:
        try:
            top = get_json(
                f"{base}/coins/markets?vs_currency=usd&order=market_cap_desc"
                "&per_page=250&page=1", cg_headers)
            idx = next((i for i, r in enumerate(top) if r.get("id") == coin_id), None)
            if idx is not None:
                peers = [r for r in top[max(0, idx - 2): idx + 3] if r.get("id") != coin_id]
                src.ok("CoinGecko markets top-250 (rank-neighbour comparables)",
                       f"GET {base}/coins/markets?order=market_cap_desc&per_page=250")
            else:
                src.fail("CoinGecko comparables", coin_id, "not found in top-250 page")
        except Exception as e:
            src.fail("CoinGecko comparables", coin_id, e)
    elif rank:
        src.fail("CoinGecko comparables", coin_id,
                 f"market-cap rank #{rank} is outside the free top-250 page")

    # --- Derived numbers -----------------------------------------------------
    ctx = {}
    name = market.get("name") or gt_attrs.get("name") or coin_id or "Unknown token"
    symbol = (market.get("symbol") or gt_attrs.get("symbol") or "?").upper()
    price = market.get("current_price")
    if price is None and gt_attrs.get("price_usd"):
        price = float(gt_attrs["price_usd"])
    mcap = market.get("market_cap") or (float(gt_attrs["market_cap_usd"]) if gt_attrs.get("market_cap_usd") else None)
    fdv = market.get("fully_diluted_valuation") or (float(gt_attrs["fdv_usd"]) if gt_attrs.get("fdv_usd") else None)
    vol24 = market.get("total_volume")
    ctx["market_cap_usd"] = mcap
    ctx["volume_mcap_ratio"] = (vol24 / mcap) if (vol24 and mcap) else None
    ctx["ath_drawdown_pct"] = market.get("ath_change_percentage")

    if len(prices) > 1:
        ctx["change_7d_pct"] = (prices[-1] / prices[0] - 1) * 100
        mean = statistics.mean(prices)
        ctx["volatility_pct"] = statistics.pstdev(prices) / mean * 100 if mean else None

    total_reserve = sum(p["reserve"] for p in pools) if pools else None
    ctx["total_pool_reserve_usd"] = total_reserve
    if pools and total_reserve:
        ctx["top_pool_share_pct"] = max(p["reserve"] for p in pools) / total_reserve * 100

    # Holder concentration: largest token accounts vs total supply.
    supply_ui = None
    if mint_info.get("supply") and mint_info.get("decimals") is not None:
        supply_ui = int(mint_info["supply"]) / (10 ** int(mint_info["decimals"]))
    elif gt_attrs.get("normalized_total_supply"):
        supply_ui = float(gt_attrs["normalized_total_supply"])
    # Holder concentration shares, from whichever source succeeded.
    # holder_source is printed in the report and in the risk evidence.
    top_shares = {}
    holder_source = None
    holder_count = None
    if pro_holders:
        holder_source = "CoinGecko Pro onchain top_holders"
        holder_count = pro_holders.get("count")
        for n, key in ((1, "top1_pct"), (5, "top5_pct"), (10, "top10_pct")):
            if pro_holders.get(key) is not None:
                top_shares[n] = pro_holders[key]
    elif largest and supply_ui:
        holder_source = "Solana RPC getTokenLargestAccounts"
        amounts = sorted((a.get("uiAmount") or 0 for a in largest), reverse=True)
        for n in (1, 5, 10, 20):
            top_shares[n] = sum(amounts[:n]) / supply_ui * 100
    ctx["top10_share_pct"] = top_shares.get(10)
    ctx["top1_share_pct"] = top_shares.get(1)
    ctx["holder_source"] = holder_source

    ctx["mint_authority_set"] = bool(mint_info.get("mintAuthority")) if mint_info else None
    ctx["freeze_authority_set"] = bool(mint_info.get("freezeAuthority")) if mint_info else None
    if not mint_info:
        ctx["mint_authority_set"] = None
        ctx["freeze_authority_set"] = None

    score, level, signals = risk_signals(ctx)
    unavailable = [label for label, _, st in src.rows if st.startswith("FAILED")]

    # --- Render the memo ------------------------------------------------------
    L = []
    L.append(f"# Token Due-Diligence Report — {name} ({symbol})")
    L.append("")
    L.append(f"*Generated by the Token Due-Diligence Agent (v1) at {fetched_at}. "
             f"CoinGecko mode: {key_mode}. Every figure below names its source; "
             "figures no source could provide are marked “not available”.*")
    L.append("")
    L.append(f"- **CoinGecko coin id:** {coin_id or 'not available'}")
    L.append(f"- **Solana mint address:** {mint or 'not available'}")
    cats = coin_detail.get("categories") or []
    L.append(f"- **Categories (CoinGecko /coins/{{id}}):** {', '.join([c for c in cats if c]) or 'not available'}")
    L.append("")
    L.append("## Snapshot")
    L.append("")
    L.append("| Metric | Value | Source |")
    L.append("|---|---|---|")
    L.append(f"| Price | {fprice(price)} | CoinGecko /coins/markets (or GeckoTerminal token) |")
    L.append(f"| 24h change | {fpct(market.get('price_change_percentage_24h'))} | CoinGecko /coins/markets |")
    L.append(f"| 24h range | {fprice(market.get('low_24h'))} – {fprice(market.get('high_24h'))} | CoinGecko /coins/markets |")
    L.append(f"| {args.days}-day change | {fpct(ctx.get('change_7d_pct'))} | CoinGecko /coins/{{id}}/market_chart |")
    L.append(f"| {args.days}-day volatility (stdev/mean) | {fpct(ctx.get('volatility_pct'), signed=False) if ctx.get('volatility_pct') is not None else 'n/a'} | CoinGecko /coins/{{id}}/market_chart |")
    L.append(f"| Market cap | ${fnum(mcap)} (rank #{rank if rank else 'n/a'}) | CoinGecko /coins/markets |")
    L.append(f"| Fully diluted valuation | ${fnum(fdv)} | CoinGecko /coins/markets / GeckoTerminal |")
    L.append(f"| 24h volume | ${fnum(vol24)} | CoinGecko /coins/markets |")
    L.append(f"| Volume / market cap | {ctx['volume_mcap_ratio']:.3f} | derived from CoinGecko /coins/markets |" if ctx.get("volume_mcap_ratio") is not None else "| Volume / market cap | n/a | — |")
    L.append(f"| All-time high | {fprice(market.get('ath'))} ({fpct(market.get('ath_change_percentage'))} from ATH) | CoinGecko /coins/markets |")
    L.append(f"| Total supply | {fnum(supply_ui, 0) if supply_ui else 'n/a'} {symbol} | Solana RPC getAccountInfo / GeckoTerminal |")
    L.append("")
    L.append("## Liquidity & top pools (Solana, via GeckoTerminal)")
    L.append("")
    if pools:
        L.append(f"Total reserve across the top {len(pools)} pools returned: **${fnum(total_reserve)}**.")
        L.append("")
        L.append("| Pool | DEX | Reserve (USD) | 24h volume (USD) | 24h price change |")
        L.append("|---|---|---:|---:|---:|")
        for p in pools[:5]:
            L.append(f"| {p['name']} | {p['dex']} | ${fnum(p['reserve'])} | ${fnum(p['vol24'])} | {fpct(float(p['chg24'])) if p['chg24'] is not None else 'n/a'} |")
    else:
        L.append("Not available — GeckoTerminal pools endpoint returned no data (see Sources).")
    L.append("")
    L.append("## Holder concentration")
    L.append("")
    if top_shares and holder_source == "CoinGecko Pro onchain top_holders":
        L.append("Largest **holders** as reported by CoinGecko's on-chain data "
                 "(holder addresses can still be exchange, custody, pool or "
                 "vesting wallets — treat this as a concentration signal, not "
                 "a count of independent people):")
        L.append("")
        for n in (1, 5, 10, 20):
            if n in top_shares:
                L.append(f"- Top {n} holders: **{top_shares[n]:.2f}%** of total supply")
        L.append("")
        L.append(f"Source: CoinGecko Pro `GET /onchain/networks/solana/tokens/{{mint}}/top_holders` "
                 f"({holder_count} holders returned; percentages taken directly from the API). "
                 "This is the primary concentration source; the Solana RPC path below is the fallback.")
    elif top_shares:
        L.append("Largest **token accounts** (not unique human holders — exchange, custody, "
                 "pool and vesting accounts are included, so treat this as an upper-bound "
                 "concentration signal, not a holder count):")
        L.append("")
        for n in (1, 5, 10, 20):
            if n in top_shares:
                L.append(f"- Top {n} token accounts: **{top_shares[n]:.2f}%** of total supply")
        L.append("")
        L.append("Source: Solana RPC `getTokenLargestAccounts` + mint supply from `getAccountInfo` "
                 "(fallback source — CoinGecko Pro top_holders was not used on this run: "
                 "no key set, or the Pro call failed; see Sources).")
    else:
        L.append("Not available on this run — neither source returned usable data: "
                 "CoinGecko Pro `top_holders` (needs `COINGECKO_API_KEY`; not set or failed) "
                 "and Solana RPC `getTokenLargestAccounts` (see Sources). "
                 "Marked as a data gap, never estimated.")
    L.append("")
    L.append("## Token controls (Solana RPC, from the mint account itself)")
    L.append("")
    if mint_info:
        ma = mint_info.get("mintAuthority")
        fa = mint_info.get("freezeAuthority")
        L.append(f"- **Mint authority:** {'STILL SET — ' + str(ma) + ' (new supply can be minted)' if ma else 'renounced / not set (null) — supply cannot be increased by an authority'}")
        L.append(f"- **Freeze authority:** {'STILL SET — ' + str(fa) + ' (token accounts can be frozen)' if fa else 'renounced / not set (null) — accounts cannot be frozen by an authority'}")
        L.append(f"- **Decimals:** {mint_info.get('decimals')} · **Initialized:** {mint_info.get('isInitialized')}")
    else:
        L.append("Not available — Solana RPC `getAccountInfo` for the mint did not return data (see Sources).")
    L.append("")
    L.append("Note: no third-party security-audit score is included — none is offered on the "
             "CoinGecko / GeckoTerminal free tiers, so none is claimed here.")
    L.append("")
    L.append("## Comparables (market-cap neighbours, CoinGecko)")
    L.append("")
    if peers:
        L.append("| Token | Market cap | 24h change |")
        L.append("|---|---:|---:|")
        for r in peers:
            L.append(f"| {r.get('name')} ({(r.get('symbol') or '').upper()}, rank #{r.get('market_cap_rank')}) | ${fnum(r.get('market_cap'))} | {fpct(r.get('price_change_percentage_24h'))} |")
        L.append("")
        L.append(f"{name} sits between these tokens by market cap (rank #{rank}); the table is a "
                 "size comparison, not a claim that the projects are alike.")
    else:
        L.append("Not available — rank-neighbour lookup did not succeed (see Sources).")
    L.append("")
    L.append("## Risk rating (transparent, rule-based)")
    L.append("")
    L.append(f"### {level} — score {score}")
    L.append("")
    if signals:
        L.append("| Signal | Points | Evidence |")
        L.append("|---|---:|---|")
        for name_s, pts, ev in signals:
            L.append(f"| {name_s} | +{pts} | {ev} |")
    else:
        L.append("No risk signal in the rule set was triggered by the fetched data.")
    L.append("")
    L.append("Scoring bands: 0–1 LOW · 2–4 MEDIUM · 5–7 HIGH · ≥8 VERY HIGH. "
             "Rules use only the data above; a signal whose data was unavailable "
             "contributes 0 points and is listed under “Data gaps”, so a low score "
             "can also mean “not enough data”, not “safe”. This is a screening "
             "heuristic, not investment advice.")
    L.append("")
    L.append("## Data gaps on this run")
    L.append("")
    if unavailable:
        for u in unavailable:
            L.append(f"- {u}")
    else:
        L.append("- None — every endpoint used returned data.")
    L.append("")
    L.append("## Sources & traceability")
    L.append("")
    L.append("| Data | Endpoint | Status |")
    L.append("|---|---|---|")
    for label, ref, st in src.rows:
        L.append(f"| {label} | `{ref}` | {st} |")
    L.append("")
    L.append("---")
    L.append("Data provided by [CoinGecko](https://www.coingecko.com) and "
             "[GeckoTerminal](https://www.geckoterminal.com) (CoinGecko's on-chain API), "
             "and the public Solana JSON RPC. CoinGecko attribution per the CoinGecko "
             "brand/attribution guidelines. Not financial advice.")
    memo = "\n".join(L) + "\n"

    print(memo)
    if args.output:
        os.makedirs(os.path.dirname(os.path.abspath(args.output)), exist_ok=True)
        with open(args.output, "w", encoding="utf-8") as fh:
            fh.write(memo)
        print(f"[saved to {args.output}]", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
