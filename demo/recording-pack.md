# Recording pack — demo video

## Finished video

- File: [`demo/demo-video.mp4`](demo-video.mp4) — 1:47.9 (107.9 s), 1440×1080,
  H.264 + AAC, English narration with burned-in English subtitles.
- Sidecar subtitles: [`demo/demo-subtitles.srt`](demo-subtitles.srt).
- The video is a narrated slideshow assembled from **real product captures** —
  no AI-generated interface imagery and no mock-ups:
  - Web screenshots were captured in headless Chromium from the local
    `web/index.html`; the sample views show the page after its own
    “Load verified BONK sample” action ran.
  - The CLI frame is the actual stdout of a live run of
    `python3 src/report.py bonk` on 2026-12-04 at 09:41 UTC, rendered in a
    terminal style for legibility.
  - Narration was synthesized with a system TTS voice from the script below.
- Still to do before submission: upload the MP4 to YouTube / Loom / X
  (publicly viewable) and put that link in the Superteam submission form.
  A video file inside a GitHub repo is not, by itself, the public video link.

## Shot list

| Time | Visual | Narration segment |
|---|---|---|
| 0:00.0–0:15.3 | `docs/screenshots/IMG_8143.png` — web UI before a run | 1 — The problem |
| 0:15.3–0:39.6 | `docs/screenshots/IMG_8144.png` — verified BONK sample, snapshot | 2 — What the agent gathers |
| 0:39.6–1:19.5 | `docs/screenshots/IMG_8145.png` — risk rating, data gaps, sources | 3 — Explained findings |
| 1:19.5–1:47.9 | `docs/screenshots/IMG_8146.png` — actual CLI output (live run, 2026-12-04 09:41 UTC) | 4 — CLI and close |

## Narration (as recorded)

1. “A token's price tells you only its price. It does not tell you whether
   liquidity is thin, whether someone can mint more, or whether supply is
   concentrated. The Token Due-Diligence Agent checks those questions in one
   workflow, and every figure names its source.”
2. “Here is the verified BONK sample in the browser interface. The agent
   resolves a Solana mint address through GeckoTerminal to the CoinGecko coin,
   then combines CoinGecko market data, seven-day price history, GeckoTerminal
   pool liquidity, and Solana mint data. The snapshot shows price, market cap,
   rank, volume, all-time-high drawdown, and total supply, each labelled with
   its endpoint.”
3. “The findings are explained, not hidden inside a black box. In this sample,
   thin on-chain liquidity adds two points, and a price more than ninety
   percent below its all-time high adds one, producing a medium rating with a
   score of three. The report also states what is missing. Holder concentration
   was not available in this no-key sample run, so that signal contributed zero
   instead of being estimated. With an Analyst key, CoinGecko Pro top holders
   becomes the primary concentration source. A verified BONK response reported
   a largest holder of ten point three nine five one percent, and a top ten
   share of about forty point six five percent.”
4. “The same analysis runs from the command line. This live BONK run reproduced
   the sourced snapshot and liquidity tables. Mint and freeze authorities are
   read directly from Solana. When either authority remains set, the rules add
   two points. CoinGecko provides the market and on-chain data, Solana provides
   mint controls and the fallback concentration source, and the agent never
   trades or touches a wallet. The code, sample report, and reproduction steps
   are in this repository.”

## If a human re-records it live instead

1. Follow [`demo/demo-script.md`](demo-script.md) (the ≤ 3-minute outline).
2. Open `web/index.html`, keep the BONK mint in the token field, and click
   “Load verified BONK sample” for the guaranteed path — or run
   `python3 src/report.py DezXAZ8z7PnrnRJjz3wXBoRgixCa6xjnB7YaB1pPB263`
   in a terminal for the live path (free tiers can rate-limit; the agent
   retries, and the sample report is the backup).
3. Scroll in this order: Snapshot → Liquidity & top pools → Holder
   concentration → Token controls → Risk rating → Sources & traceability.
4. Read the narration above (about 1 minute 46 seconds at the recorded pace),
   leaving headroom under the 3-minute limit for the live run.
