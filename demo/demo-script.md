# Demo script — Token Due-Diligence Agent (≤ 3 minutes)

Adapted to what v1 actually does: one CLI command, live free-tier data,
a Markdown memo with sourced numbers and a rule-based risk score.
Record the terminal at a readable font size; have the BONK command typed
in advance in case the free APIs rate-limit during recording (re-run
after a short pause — the agent retries on 429 by itself).

## 0:00–0:20 — The problem
- "A token's price tells you its price — nothing about its risk. Is the
  liquidity real? Can someone mint more? Is supply held by a few
  accounts? Checking that by hand means five tabs and twenty minutes."
- "This agent does it in one command, and every number in its report
  names the API it came from. No invented data."

## 0:20–1:30 — Live run
- Run: `python3 src/report.py DezXAZ8z7PnrnRJjz3wXBoRgixCa6xjnB7YaB1pPB263`
  (BONK's Solana mint — the long address is the point: no ticker lookup
  tricks, it resolves the mint itself via GeckoTerminal → CoinGecko id.)
- While it runs, narrate the calls as they land: CoinGecko markets +
  7-day chart, GeckoTerminal top pools on Solana, then Solana RPC
  straight to the mint account and the largest token accounts.
- Land on the Snapshot table: price, market cap, FDV, 24h volume —
  each row labelled with its source endpoint.

## 1:30–2:30 — What the report found
- Liquidity: total reserve across BONK's top pools and the biggest
  pool's share (GeckoTerminal, network = solana).
- Token controls — the slide-worthy part: BONK's **mint authority and
  freeze authority are both null**, read directly from the mint account
  via Solana RPC. Nobody can mint more BONK or freeze your account.
  Contrast in one sentence: "when these are still set, the agent flags
  +2 points each — that's the kind of thing price charts never show."
- Holder concentration: top-10 token-account share of supply, with the
  honest caveat on screen — token accounts ≠ people; exchanges and
  pools are in there.
- Risk rating: show the signal table — every point is explained by a
  rule and its evidence. "Not a black-box score: steal the rules, they
  are printed in the report."

## 2:30–3:00 — How it's built / close
- "CoinGecko drives everything: market data from the CoinGecko API,
  on-chain pools from GeckoTerminal, and Solana itself for mint
  controls and concentration — the agent never trades and never
  touches a wallet."
- "It runs today on the free tiers with no API key; with the hackathon
  Analyst key it switches to Pro endpoints. Code, README and this
  sample report are in the repo — you can reproduce every number."
- Close on the sample report in `examples/sample-report.md`.

## Backup plan
- If a live call fails on camera: point at the report's **Sources &
  traceability** table — failures are printed, not hidden, and the
  "Data gaps" section shows exactly what that does to the score.
  That honesty is a feature of the design, use it.
