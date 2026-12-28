# H5 v1 | CME weekend gap

Research only. The [issue](https://github.com/jesuisjony/ichiro/issues/64) fixes the family. No fitting or reuse of this holdout.

## CME event calendar

Use Friday 16:00 and Sunday 17:00 in America/Chicago, converting each independently to UTC. The BTC and ETH perp series use the same calendar from January 2020. Before [CME Ether futures launched](https://www.cmegroup.com/media-room/press-releases/2020/12/16/cme-group-to-launchetherfuturesonfebruary82021) in February 2021, ETH measures a possible spillover from BTC. Require a Friday session after the first trades for [SOL](https://investor.cmegroup.com/news-releases/news-release-details/cme-group-announces-first-trades-solana-sol-futures) and [XRP](https://investor.cmegroup.com/news-releases/news-release-details/cme-group-announces-first-trades-xrp-futures), starting March 21 and May 23, 2025 respectively. [CME began 24/7 trading on May 29, 2026](https://www.cmegroup.com/media-room/press-releases/2026/6/01/cme-group-announceslaunchof247cryptocurrencyfuturesandoptionstra). The last weekend gap starts May 22. Later data have no qualifying reopen.

Exclude the following Friday dates for early or absent Friday closes and Christmas or New Year holidays that precluded Sunday reopening. Keep Monday holidays with a regular Sunday open. The historical [CME Crypto calendar](https://marketcalendars.com/markets/cme-crypto?year=2020) supplies the holiday exceptions by year, including short Good Friday sessions such as [April 2026](https://www.cmegroup.com/tools-information/holiday-calendar/files/2026/good-friday-holiday-settlement-times-2026.pdf).

- 2020-04-10, 2020-07-03, 2020-11-27, 2020-12-25
- 2021-01-01, 2021-04-02, 2021-11-26, 2021-12-24
- 2022-04-15, 2022-11-25, 2022-12-23, 2022-12-30
- 2023-04-07, 2023-11-24, 2023-12-22, 2023-12-29
- 2024-03-29, 2024-11-29
- 2025-04-18, 2025-07-04, 2025-11-28
- 2026-04-03

## Estimator

Order eligible weekends before signal filters. Floor the 60% and 80% cut points and assign both primary symbols to the same partition. SOL then XRP use those same dates and stay separate. The unit of observation is a qualifying symbol-weekend.

Take the natural log of the last completed hourly close before Sunday reopen divided by the close at Friday's cutoff. Fade absolute gaps of at least 0.003 at the reopening bar open. Skip a fill already at or through the target. Use the absolute entry-to-Friday distance as one price R. Place symmetric barriers one R away. Exit at the first barrier touched (stop first for a tie), or the open 48 hours later. Each neighbor changes one parameter only, to 0.002, 0.0045, 24 hours, 72 hours or one hour later entry with the original signal and a fresh 48 hours.

Use constant entry notional. Compute daily quote turnover as the mean hourly volume over up to 720 prior complete hours times 24 (shorter at inception). Exclude below the issue's lower tier. Charge 4.5 bp plus 3 bp above the upper cutoff or 5 bp otherwise per side. Double both components for stress. Funding is unchanged. For direction s (+1 long), net bp equals 10000 times s times (exit minus entry minus the sum of signed rate times settlement mark) divided by entry, less trading costs. Use Binance mark bar open if the historical mark is absent. Include settlements strictly after entry through exit, assigning a barrier exit to its bar after any opening settlement. Net R = net bp × entry / (10000 × price distance).

## Decision

Pool BTC then ETH in chronological order within symbol. Report arithmetic per-trade means. Draw random sides with NumPy default_rng(64).choice([-1, 1]) in that order on identical eligible timestamps with the same symmetric distance. Require a base advantage of at least 0.10R over random, the issue's economic hurdle. Require positive validation and holdout mean R, at least 0.10R in holdout, at least 100 holdout trades, positive lower endpoint of the holdout mean R percentile interval (10000 iid trade resamples, default_rng(20261228), 2.5 and 97.5 percentiles), and positive holdout mean R under double costs and every neighbor including delay. Missing evidence fails. Below 100 is INCONCLUSIVE. Any miss blocks promotion. Calendar overlap and correlated pairs limit inference. Even a pass needs prospective paper confirmation and Jhonny's approval.

## Inputs and reproduction

From the repo root use the project virtual environment. Run `python -m strategies.backtests.h5.data` to populate the external cache and verify hashes, then `python -m strategies.backtests.h5.study` once on untouched inputs. Review published aggregates without rerunning the spent holdout.

9ce13db01a3357be196a24fd4083982d9a18d1d12a2074cb6a1948cc1cbd39e6  manifests.sha256
