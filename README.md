# Token Due-Diligence Agent

**Long Tail Hackathon · AI Agents track (CoinGecko API + Solana)**

Give the agent a Solana token — by mint address, CoinGecko coin id, or
ticker — and it produces a short due-diligence memo in Markdown: price and
market snapshot, on-chain liquidity and top pools, token-control flags read
directly from the mint account, holder-concentration estimate, market-cap
comparables, and a **transparent, rule-based risk rating** in which every
signal, threshold and data source is printed. Every figure names the
endpoint it came from; anything the free tier cannot provide is reported
as “not available” — never invented.

A real sample output is in [`examples/sample-report.md`](examples/sample-report.md)
(BONK, generated live on 2026-12-04).

## Screenshots

Captured on 2026-12-04 in headless Chromium from the project's own
`web/index.html` (the sample views show the page after its “Load verified
BONK sample” action ran) and from an actual CLI run.

**Web UI — start screen (token input, optional Pro key field, actions):**

![Web UI start screen](docs/screenshots/IMG_8143.png)

**Web UI — verified BONK sample report (snapshot with per-figure sources):**

![BONK sample report in the web UI](docs/screenshots/IMG_8144.png)

**Web UI — transparent risk rating (MEDIUM, score 3), data gaps and sources:**

![Risk rating, data gaps and sources](docs/screenshots/IMG_8145.png)

**CLI — actual output of a live `python3 src/report.py bonk` run
(2026-12-04 09:41 UTC, no key), rendered in terminal style:**

![CLI BONK report output](docs/screenshots/IMG_8146.png)

## Quick start

No API key is needed for v1. You only need Python 3.10+ (standard library
only — no `pip install` required).

```bash
# By Solana mint address (BONK):
python3 src/report.py DezXAZ8z7PnrnRJjz3wXBoRgixCa6xjnB7YaB1pPB263

# By CoinGecko coin id or ticker:
python3 src/report.py bonk
python3 src/report.py JUP

# Also save the memo to a file:
python3 src/report.py bonk --output examples/sample-report.md
```

The memo is printed to stdout; `--output` additionally writes it to a file.

### Optional: CoinGecko Pro / Analyst key

```bash
cp .env.example .env   # then fill in COINGECKO_API_KEY
set -a; . ./.env; set +a
```

When `COINGECKO_API_KEY` is set, the CoinGecko market calls use the Pro
base URL (`https://pro-api.coingecko.com/api/v3`) with the
`x-cg-pro-api-key` header (higher rate limits), **and** the Pro on-chain
`top_holders` endpoint becomes the primary holder-concentration source
(see below). The key is read from the environment only — it is never
written into any project file. `SOLANA_RPC_URL` can override the default
public Solana RPC endpoint. Never commit a real key.

## How CoinGecko API is used

CoinGecko data drives the whole report:

| Endpoint | What it provides in the memo |
|---|---|
| `GET /api/v3/coins/markets` (ids + top-250 page) | Price, 24h change/range, market cap & rank, FDV, 24h volume, ATH — and the market-cap-neighbour comparables table |
| `GET /api/v3/coins/{id}` | Solana mint address (platforms), categories |
| `GET /api/v3/coins/{id}/market_chart?days=7` | 7-day change and volatility (stdev/mean) |
| GeckoTerminal `GET /api/v2/networks/solana/tokens/{mint}` | Resolving a mint address to a CoinGecko coin id; on-chain price / FDV / supply cross-check |
| GeckoTerminal `GET /api/v2/networks/solana/tokens/{mint}/pools` | Top Solana pools: reserve (liquidity), 24h volume, DEX |
| CoinGecko Pro `GET /api/v3/onchain/networks/solana/tokens/{mint}/top_holders` | **Holder concentration (primary source, key required)** — per-holder percentages of total supply, taken directly from the API |

GeckoTerminal is CoinGecko's on-chain data API. All CoinGecko data shown
in the report is attributed to CoinGecko, per the CoinGecko
brand/attribution guidelines: *Data provided by [CoinGecko](https://www.coingecko.com)
and [GeckoTerminal](https://www.geckoterminal.com).*

## Holder concentration — data sources

Concentration is sourced in a fixed priority order, and the report always
names the source that actually supplied the numbers:

1. **CoinGecko Pro `top_holders`** (primary; only when `COINGECKO_API_KEY`
   is set): `GET https://pro-api.coingecko.com/api/v3/onchain/networks/solana/tokens/{mint}/top_holders`
   with the `x-cg-pro-api-key` header. The response's
   `data.attributes.holders` entries carry `rank / address / percentage /
   value`; the top-1 / top-5 / top-10 shares are sums of the API's own
   percentages — never derived or estimated. Verified live on 2026-12-04
   (BONK: largest holder 10.3951%, top 10 ≈ 40.65%).
2. **Solana RPC `getTokenLargestAccounts`** (fallback; no key needed):
   largest token accounts across three public RPC endpoints tried in
   order, with shares derived from the mint's total supply.
3. **Data gap**: if both fail (or no key is set and the RPC fails), the
   report prints “not available”, lists the failure under “Data gaps”,
   and the concentration signals score 0. Nothing is ever fabricated.

Caveat printed in every report: holder addresses / token accounts can be
exchange, custody, pool or vesting wallets, so this is a concentration
signal, not a count of independent people.

## How Solana is used

- The agent works on **Solana tokens** and reads **Solana on-chain data**:
  GeckoTerminal queries use `network = solana`, and the agent talks to the
  Solana JSON RPC directly:
  - `getAccountInfo` (jsonParsed) on the mint — total supply, decimals, and
    whether a **mint authority** or **freeze authority** is still set
    (real token-control flags; both are risk signals when present).
  - `getTokenLargestAccounts` — largest token accounts, used for the
    holder-concentration estimate when the CoinGecko Pro `top_holders`
    source is unavailable (the fallback path; with the caveat, printed
    in the report, that token accounts are not unique human holders).
- The agent **never trades and never touches a wallet** — the hackathon
  FAQ confirms analysis-only agents are acceptable; Solana on-chain data
  is the integration.

## Risk rating

Rule-based and fully printed in the memo. Examples: thin pool liquidity
(< $100k / $1M / $10M total reserve), single-pool concentration > 80%,
mint or freeze authority still set (+2 each), 7-day volatility and large
moves, volume/market-cap extremes, micro market cap, > 90% drawdown
from ATH. Holder concentration has its own two transparent rules
(source: CoinGecko Pro `top_holders`, or Solana RPC fallback):

- **Top 10 holders > 50% of supply → +2; > 30% → +1**
- **Single largest holder > 20% of supply → +2; > 10% → +1**

The two concentration signals can stack (max +4). Worked example with
the verified BONK Pro data (top 1 = 10.3951%, top 10 ≈ 40.65%):
concentration contributes +1 + +1 = **+2**.
Bands: 0–1 LOW · 2–4 MEDIUM · 5–7 HIGH · ≥ 8 VERY HIGH.
A signal whose data was unavailable scores 0 and is listed under
“Data gaps”, so a low score can mean “not enough data”, not “safe”.
This is a screening heuristic, not investment advice.

## Web UI (v2, draft — offline-tested 2026-12-04)

Open [`web/index.html`](web/index.html) directly in a browser — no server,
no build step. It runs the same analysis as the CLI, in the browser: type a
mint address, CoinGecko id or ticker and press “Run live analysis”
(CoinGecko + GeckoTerminal + public Solana RPC, fetched from your browser,
with the same risk rules and the same sources table), or press “Load
verified BONK sample” to see the verified 2026-12-04 CLI run without any
network calls.

**Holder concentration on the web page** follows the same priority as the
CLI — Pro `top_holders` first, Solana RPC fallback — with one deliberate
safety choice: **no key is ever embedded in the page.** The page has an
optional password field where *you* can paste your own CoinGecko Pro /
Analyst key; it is held in page memory for that run only, sent solely to
`pro-api.coingecko.com` in the `x-cg-pro-api-key` header, and never stored
(no localStorage, no cookies, no backend). Leave it empty and the page
uses the free RPC fallback, exactly like a key-less CLI run. If the Pro
call fails (including possible browser CORS restrictions), the page falls
back to the RPC path and says so in the Sources table.

Status: the page's JavaScript and risk rules were syntax-checked and
unit-tested offline on 2026-12-04 (the BONK sample reproduces MEDIUM /
score 3 with the same two signals as the CLI, and with the verified Pro
holder figures the web rules reproduce the CLI's concentration scoring);
a live in-browser run against the real APIs has not been tested yet, so
treat the live button as “try it and watch the Sources table” rather
than verified.

## Demo (≤ 3 minutes)

An assembled demo video is included:
[`demo/demo-video.mp4`](demo/demo-video.mp4) — 1:47.9, English TTS
narration with burned-in English subtitles (sidecar:
[`demo/demo-subtitles.srt`](demo/demo-subtitles.srt)). It is a narrated
slideshow built from the real screenshots above and actual CLI output —
not a continuous screen recording and not AI-generated imagery; see
[`demo/recording-pack.md`](demo/recording-pack.md) for the shot list,
the exact narration, and how to re-record it live. **Before submission
the MP4 still has to be uploaded to YouTube / Loom / X** so the form can
carry a publicly viewable video link.

Script outline: [`demo/demo-script.md`](demo/demo-script.md) — the problem
(0:00–0:20) → live BONK run by mint address (0:20–1:30) → report findings:
liquidity, mint/freeze authority both renounced, concentration, the
explained risk score (1:30–2:30) → how CoinGecko + Solana are used and
how to reproduce every number (2:30–3:00).

## Files

- `src/report.py` — the agent (CLI, data fetching, risk model, memo renderer)
- `src/onchain.py` — GeckoTerminal + Solana RPC helpers, plus the
  CoinGecko Pro `top_holders` client (used only when a key is passed in);
  Solana RPC calls try public endpoints in order
  (api.mainnet-beta → solana-rpc.publicnode.com → rpc.ankr.com/solana),
  falling back when one rate-limits or refuses `getTokenLargestAccounts`
- `web/index.html` — single-file browser UI (v2 draft, see above)
- `.env.example` — optional `COINGECKO_API_KEY`, `SOLANA_RPC_URL`, `SOLANA_RPC_URLS`
- `examples/sample-report.md` — real generated memo (BONK, 2026-12-04)
- `demo/demo-script.md` — 3-minute demo outline
- `demo/demo-video.mp4` / `demo/demo-subtitles.srt` — assembled narrated
  demo video (1:47.9) and its subtitle sidecar
- `demo/recording-pack.md` — shot list, recorded narration, re-recording steps
- `docs/screenshots/` — the four screenshots used above and in the video

## Status — what v1 does and does not do

**Works today (verified 2026-12-04):** mint / id / ticker input;
CoinGecko snapshot, 7-day chart, categories and rank-neighbour
comparables; GeckoTerminal token + top pools; Solana RPC mint controls;
rule-based risk rating with a full source/traceability table in every
report. **Holder concentration via CoinGecko Pro `top_holders`** is
integrated as the primary source (endpoint verified live 2026-12-04
with an Analyst key: BONK largest holder 10.3951%, top 10 ≈ 40.65%;
the CLI parser and scoring were unit-tested against that response
shape). No-key live re-runs on 2026-12-04 (BONK 09:13 UTC, JUP
09:14 UTC) completed normally — BONK MEDIUM / 3, JUP LOW / 1 — with the
RPC fallback attempted and honestly reported (see gaps).

**Known gaps:**
- Without a key, holder concentration depends on the public Solana RPC:
  in the 2026-12-04 no-key re-runs, `getTokenLargestAccounts` failed on
  all three public endpoints (HTTP 403 on the last one tried; earlier
  runs saw 429 rate-limiting), so concentration was reported as a data
  gap for both BONK and JUP. With `COINGECKO_API_KEY` set this no longer
  matters — Pro `top_holders` is tried first and the RPC is only a
  fallback. A dedicated RPC endpoint (`SOLANA_RPC_URL`) would also help.
- Web UI is a draft (see above): offline-tested; the page and its sample
  view were rendered and screenshotted in headless Chromium on
  2026-12-04, but the “Run live analysis” button has still not been
  click-tested against the live APIs in a browser.
- Screenshots (4) and an assembled narrated demo video (1:47.9) were
  added on 2026-12-04 — see Screenshots and Demo above. The video is a
  slideshow of real captures, not a continuous live screen recording,
  and it still needs a public upload (YouTube / Loom / X) for the
  submission form.

**Submission checklist (Long Tail, AI Agents track):** public GitHub repo
+ live demo/repo link + ≤ 3-minute demo video + this README.
Hard deadline: **2026-12-15 23:59 UTC** (2026-12-16 07:59 Beijing time);
target submission 2026-12-14. Winners announced 2026-12-22.
