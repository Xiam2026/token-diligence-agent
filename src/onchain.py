"""Solana on-chain lookups that work WITHOUT an API key.

Two free sources are used:

1. GeckoTerminal API (https://api.geckoterminal.com/api/v2) — CoinGecko's
   on-chain data API. Token info and top pools for `network=solana`.
   No key required on the free tier (rate-limited; we retry on 429).

2. Solana JSON RPC (public mainnet endpoints by default, override with
   SOLANA_RPC_URL or SOLANA_RPC_URLS). Used for:
   - `getAccountInfo` (jsonParsed) on the mint: supply, decimals, and
     whether a mint authority / freeze authority is still set — real
     token-control ("security") flags read straight from Solana.
   - `getTokenLargestAccounts`: the largest token accounts, used for a
     holder-concentration estimate. Note these are token *accounts*,
     not unique human holders (exchange, custody and pool accounts are
     included) — the report says so explicitly.
   RPC calls try the endpoints in order: the default public endpoint
   rate-limits getTokenLargestAccounts (HTTP 429 seen 2026-12-04), so a
   failure there falls back to the next public endpoint before giving up.

CoinGecko's own `/onchain/...` endpoints require an API key (verified
2026-12-04: 401 without one). Since 2026-12-04 the agent uses the Pro
on-chain top-holders endpoint as the FIRST source for holder
concentration, but only when the caller passes a key in (report.py reads
it from the COINGECKO_API_KEY environment variable — the key itself is
never stored in this project):

    GET https://pro-api.coingecko.com/api/v3/onchain/networks/solana/
        tokens/{mint}/top_holders        header: x-cg-pro-api-key

Verified live 2026-12-04 with an Analyst key on BONK: holder #1 held
10.3951% and the top 10 combined ≈ 40.65%. When no key is set, or the
Pro call fails, holder concentration falls back to the Solana RPC path
below (`getTokenLargestAccounts` across public endpoints). Only when
both paths fail does the report mark concentration as a data gap.
"""
import json
import os
import time
import urllib.error
import urllib.request

GT_BASE = "https://api.geckoterminal.com/api/v2"
CG_PRO_BASE = "https://pro-api.coingecko.com/api/v3"
DEFAULT_RPC = "https://api.mainnet-beta.solana.com"
# Public RPC endpoints tried in order for Solana calls. The default
# endpoint rate-limits getTokenLargestAccounts (HTTP 429 seen 2026-12-04),
# so _rpc() falls back to the next endpoint instead of failing outright.
DEFAULT_RPC_URLS = [
    "https://api.mainnet-beta.solana.com",
    "https://solana-rpc.publicnode.com",
    "https://rpc.ankr.com/solana",
]
UA = {"User-Agent": "token-diligence-agent/1.0", "Accept": "application/json"}


def rpc_endpoints():
    """Ordered Solana RPC endpoints to try.

    SOLANA_RPC_URL (single URL) wins when set; otherwise
    SOLANA_RPC_URLS (comma-separated) or the built-in public list.
    """
    single = os.environ.get("SOLANA_RPC_URL", "").strip()
    if single:
        return [single]
    multi = os.environ.get("SOLANA_RPC_URLS", "").strip()
    if multi:
        return [u.strip() for u in multi.split(",") if u.strip()]
    return list(DEFAULT_RPC_URLS)


def _request_json(url, data=None, headers=None, retries=3):
    """GET/POST JSON with small backoff on 429/5xx. Raises on final failure."""
    last_err = None
    for attempt in range(retries):
        try:
            req = urllib.request.Request(
                url, data=data, headers={**UA, **(headers or {})}
            )
            with urllib.request.urlopen(req, timeout=25) as resp:
                return json.load(resp)
        except urllib.error.HTTPError as e:
            last_err = e
            if e.code in (429, 500, 502, 503) and attempt < retries - 1:
                time.sleep(2 * (attempt + 1) + 1)
                continue
            raise
        except Exception as e:  # network hiccup etc.
            last_err = e
            if attempt < retries - 1:
                time.sleep(2 * (attempt + 1))
                continue
            raise
    raise last_err


def gt_token(mint_address):
    """GeckoTerminal token info for a Solana mint (price, FDV, mcap, supply)."""
    return _request_json(f"{GT_BASE}/networks/solana/tokens/{mint_address}")


def gt_top_pools(mint_address, page=1):
    """GeckoTerminal top pools (by reserve) for a Solana mint."""
    return _request_json(
        f"{GT_BASE}/networks/solana/tokens/{mint_address}/pools?page={page}"
    )


def _rpc(method, params):
    """Call a Solana JSON-RPC method, falling back across endpoints.

    Each endpoint gets a short retry budget; a 429 / 5xx / RPC error on one
    endpoint moves on to the next instead of failing the whole call.
    Raises the last error only when every endpoint failed.
    """
    body = json.dumps(
        {"jsonrpc": "2.0", "id": 1, "method": method, "params": params}
    ).encode()
    last_err = None
    for url in rpc_endpoints():
        try:
            out = _request_json(
                url, data=body, headers={"Content-Type": "application/json"},
                retries=2,
            )
        except Exception as e:
            last_err = e
            continue
        if "error" in out:
            last_err = RuntimeError(f"Solana RPC {method} error: {out['error']}")
            continue
        return out.get("result")
    raise last_err if last_err is not None else RuntimeError(
        f"Solana RPC {method} failed on all endpoints")


def solana_mint_info(mint_address):
    """Parsed mint account: supply, decimals, mint/freeze authority."""
    result = _rpc(
        "getAccountInfo", [mint_address, {"encoding": "jsonParsed"}]
    )
    value = (result or {}).get("value") or {}
    parsed = ((value.get("data") or {}).get("parsed") or {}).get("info") or {}
    return parsed


def cg_pro_top_holders(mint_address, api_key):
    """CoinGecko Pro on-chain top holders for a Solana mint (needs a key).

    GET {CG_PRO_BASE}/onchain/networks/solana/tokens/{mint}/top_holders
    with header `x-cg-pro-api-key`. Response shape (verified live
    2026-12-04): data.attributes.holders is a list of
    {rank, address, percentage, value} entries, where `percentage` is the
    share of total supply in percent units (BONK holder #1 = 10.3951).

    Returns a dict:
        {"holders": [{rank, address, percentage_pct, value}, ...],
         "top1_pct": float|None, "top5_pct": ..., "top10_pct": ...,
         "count": int}
    Percentages are taken straight from the API — never derived or
    guessed. As a safety net, if the returned percentages look like
    fractions (max <= 1 and they sum to <= ~1), they are scaled x100;
    percent-unit responses (the verified behaviour) pass through as-is.
    Raises on HTTP/network failure so the caller can fall back to RPC.
    """
    if not api_key:
        raise ValueError("cg_pro_top_holders requires an API key")
    out = _request_json(
        f"{CG_PRO_BASE}/onchain/networks/solana/tokens/{mint_address}/top_holders",
        headers={"x-cg-pro-api-key": api_key},
    )
    attrs = ((out.get("data") or {}).get("attributes") or {})
    raw = attrs.get("holders") or []
    holders = []
    for h in raw:
        try:
            pct = float(h.get("percentage"))
        except (TypeError, ValueError):
            continue
        holders.append({
            "rank": h.get("rank"),
            "address": h.get("address"),
            "percentage_pct": pct,
            "value": h.get("value"),
        })
    if not holders:
        raise RuntimeError("CoinGecko Pro top_holders returned no holders")
    holders.sort(key=lambda h: h["percentage_pct"], reverse=True)
    pcts = [h["percentage_pct"] for h in holders]
    if max(pcts) <= 1.0 and sum(pcts) <= 1.05:
        # Fraction-style response (0.103951 == 10.3951%): scale to percent.
        for h in holders:
            h["percentage_pct"] *= 100
        pcts = [h["percentage_pct"] for h in holders]

    def top(n):
        return sum(pcts[:n]) if len(pcts) >= 1 else None

    return {
        "holders": holders,
        "count": len(holders),
        "top1_pct": top(1),
        "top5_pct": top(5) if len(pcts) >= 5 else None,
        "top10_pct": top(10) if len(pcts) >= 10 else None,
    }


def solana_largest_accounts(mint_address):
    """Largest token accounts for a mint (concentration estimate)."""
    result = _rpc("getTokenLargestAccounts", [mint_address])
    return (result or {}).get("value") or []
