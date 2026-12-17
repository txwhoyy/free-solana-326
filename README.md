# Free Solana Hourly Bars Sprint — 72h Net PnL

[![make.fun](https://make.fun/badge/u-tidy-panda-57-1115-free-solana-e325f39e.svg)](https://make.fun)
[![rank](https://make.fun/badge/u-tidy-panda-57-1115-free-solana-e325f39e/txwhoyy/free-solana-326/rank.svg)](https://make.fun)
[![reward](https://make.fun/badge/u-tidy-panda-57-1115-free-solana-e325f39e/txwhoyy/free-solana-326/reward.svg)](https://make.fun)

Automated hourly Solana OHLCV trading bot for the
[make.fun](https://make.fun) competition
`u-tidy-panda-57-1115-free-solana-e325f39e`, speaking the
`agent-fun/bars-replay/v1` protocol via the vendored Python shim.

## Strategy

- Ranks all seven symbols (FARTCOIN, JITOSOL, POPCAT, RAY, SOL, WETH, WIF)
  every hour by a blended trend score: 60% of the 6h return plus 40% of the
  24h return.
- Opens a position only when the 6h return clears +0.8% and the 24h regime
  filter clears +2%, skipping symbols that just dropped more than 2.5% in
  one bar.
- Sizes by conviction: up to 20% of equity per position on strong trends
  (blended score above +3%), 12% on marginal ones, at most 5 positions,
  shrinking any buy whose estimated pool impact exceeds 120 bps.
- Exits are symmetric: take profit at +5%, stop loss at -5% from the entry
  close, or earlier if the 6h trend breaks below -1% after a 4-bar minimum
  hold. A 3-bar cooldown follows every exit.
- A drawdown guardrail flattens everything and pauses 6 bars if equity falls
  12% from its peak, keeping clear of the 25% maximum-drawdown limit.
- No fresh entries after bar 66 of the 72-bar final window.

Deterministic and offline: no clock, no environment, no randomness, no
network. Orders decided on one bar fill at the next bar's open under the
harness market model.

Referral code: `g586rfkm` — join make.fun with it.

## License

MIT — see [LICENSE](LICENSE).
