### Frozen interim rules

Window: complete prospective UTC days from 2026-12-30 through 2027-01-18 inclusive (20 days). Use stressed books only (two-bar lag, 2× costs), as in `strategies/g3.md`. Use the same daily series, drawdown definition and `liquid_gates.bootstrap_bps` settings as the frozen criteria.

Data integrity check (evaluated first):
- I1. At least 18 of the 20 window days are complete in the journal for Binance, with no checksum or journal-comparison failure.
- I2. The registered start is still `2026-12-30T00:00:00+00:00`.
If I1 or I2 fails, the verdict is `CONTINUE` with reason `INTEGRITY`, and the window extends to the next complete 20-day window. Don't call DISCARD or PROPOSE_PILOT on broken data.

`DISCARD` if any of these holds:
- D1. Binance stressed peak-to-trough drawdown over the window is greater than 13.20% (the research OOS maximum).
- D2. Binance stressed cumulative net over the window is at or below −8.00%.
- D3. Binance and Hyperliquid stressed cumulative nets have opposite signs and differ by more than 6.00 percentage points (the same targets are not behaving as one strategy across venues).
- D4. Realized Binance stressed costs over the window are more than 2× the costs implied by the research turnover for the same number of days.

`PROPOSE_PILOT` only if no D rule holds and all of these hold:
- P1. At least 10 window days with nonzero Binance exposure.
- P2. Binance stressed cumulative net is strictly positive.
- P3. Hyperliquid stressed cumulative net is strictly positive.
- P4. Binance stressed drawdown over the window is at most 6.60% (half the research maximum).
- P5. Zero unrecovered missed runs in the window.
A pilot proposal is an execution-quality test, not proof of an edge. It goes to Jhonny as one yes/no decision with a strict cap, and nothing executes without his explicit approval. The frozen 180-day criteria keep running unchanged.

`CONTINUE` otherwise.
