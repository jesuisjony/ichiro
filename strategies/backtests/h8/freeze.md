# H8 freeze

Test whether cutting exposure in high volatility reduces stressed validation
drawdown. This is research only. No result changes G3, opens a paper book,
or permits reuse of the spent holdout. A prospective test needs a new freeze.

## Data and windows

[Input SHA-256 checksums](inputs.sha256) pin the ZIP files under
`https://data.binance.vision/data/futures/um/`. Use monthly hourly trade
and mark candles and monthly funding rates. Daily trade files fill missing
SOL and XRP hours on February 26 through 28 and April 1 through 2, 2022.
Require complete UTC trade hours from 2021-01-01 through 2025-06-30.
Never request later archives or use the paper journal.

The issue gives no internal split. Freeze training through 2023-12-31
and validation from 2024-01-01 until 2025-07-01 exclusive. Carry positions
through the split. Reset cumulative net and its peak to zero for each window.
The first 30 days warm up execution ADV while G3 is flat.

## Rule

Use [frozen G3](../../g3.md) on BTC, ETH, SOL, BNB and XRP USDT perpetuals.
Aggregate hours to four-hour bars. At every close take the eligible median
of G3's floored 180-return sample log volatility. Use the last 180 such
four-hour observations including this close. Until the window is complete
keep full exposure. Above the linearly interpolated 80th percentile, strictly,
multiply the normalized candidate by 0.50 before G3's whole-vector rebalance.
Keep the 12-bar cadence, 0.10 band and immediate eligibility exits.
Check unscaled holdings against G3 at every bar.

Run four single changes only. Replace the multiplier with 0.25 or 0.75,
or the percentile with 70 or 90. Use G3's two-bar lag and doubled costs
for every book. Charge all funding settlements in their UTC hour at the
mark open with the trade open as fallback. Sum absolute unit changes
times execution opens for turnover.

## Validation verdict

PASS requires all four comparisons with unchanged stressed G3.

- Maximum additive four-hour drawdown is at most 80% of G3's.
- Cumulative net trails by at most two percentage points.
- Turnover is at most 1.25 times G3's.
- Every neighbor's drawdown is at most G3's. A tie does not reverse direction.

Record FAIL on any breach or INCONCLUSIVE if inputs or parity prevent scoring.
