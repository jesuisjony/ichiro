# ichiro

Systematic swing-trading research for Solana perpetual futures, starting with Phoenix.

ichiro takes the observable behavior of top traders and turns it into rules that can be tested. It backtests those rules with conservative costs and paper-trades the survivors. Holding times range from hours to days, plus a separate scalping track. The question is whether any edge survives honest testing, not how to copy anyone's aggression.

Safety: `RESEARCH_AND_PAPER_ONLY_HUMAN_GATED`. Research, backtests, alerts and paper trading are allowed. Live orders and signing are disabled until Jhonny records a capital authorization in [`decisions/`](decisions/). See [CHARTER.md](CHARTER.md).

## Map

| Path | What it holds |
| --- | --- |
| [CHARTER.md](CHARTER.md) | What is allowed, what is forbidden, and the risk parameters with their approval status |
| [AGENTS.md](AGENTS.md) | Rules for agents working in this repo |
| [decisions/](decisions/) | Dated human decisions. A risk value or a capital authorization takes effect only here |
| [research/frontier-traders-notes.md](research/frontier-traders-notes.md) | Frontier Traders Season 1 finalists: observed style and extractable rules |
| [research/event-mechanics.md](research/event-mechanics.md) | How the competition worked, and what is still unknown |
| [research/hypotheses.md](research/hypotheses.md) | Testable hypotheses with kill criteria |
| [research/trader-profiles/](research/trader-profiles/) | One file per trader, from a shared template |
| [strategies/v0-rules.md](strategies/v0-rules.md) | v0.1 modular rule set |
| [strategies/journal-template.md](strategies/journal-template.md) | Pre-trade and post-trade journal (Markdown and JSONL) |
| [strategies/backtests/](strategies/backtests/) | What every backtest report must contain |
| [docs/data-infrastructure.md](docs/data-infrastructure.md) | Data sources, storage, features, backtest harness, alerts |
| [docs/liquid-paper.md](docs/liquid-paper.md) | Schedule public perpetual market collection and replay the frozen paper benchmarks |
| [docs/roadmap.md](docs/roadmap.md) | Phases 1 to 4 with entry and exit criteria |
| [data/](data/), [notebooks/](notebooks/), [agents/](agents/) | Data layout, exploratory notebooks, automation |

## Principles

1. Capital preservation first. Every rule has an invalidation and a size derived from it.
2. Rules are frozen before results. A changed rule is a new version, and the old result stays in the record.
3. A failed hypothesis is a result. It is recorded, never rewritten.
4. A claim about a trader cites a public source or is marked `UNVERIFIED`.
5. No discretionary override by an LLM or an agent.

## Relation to other repos

[Whale](https://github.com/jesuisjony/whale) is the wallet. Strategies call Whale through its client, and execution stays gated by [CHARTER.md](CHARTER.md): no live order goes out until Jhonny records a capital authorization in [`decisions/`](decisions/).

## Workflow

Branch names match [`policy/branch-name.regex`](policy/branch-name.regex). Run `./scripts/verify.sh` before you push. CI runs the same script as the `verify / verify` check. Pull requests open ready, not as drafts, with `## Why`, `## What changed`, and `## How to test`, and merge by squash through auto-merge (`gh pr merge --auto --squash`). See [AGENTS.md](AGENTS.md) for the full rules.

## Forward paper execution

Set `WHALE_MCP_COMMAND` to the local whale stdio command, for example `node /path/to/whale/dist/src/mcp-server.js`. The default is `node dist/src/mcp-server.js` relative to the working directory. The command runs without a shell.

`python -m ichiro.paper run` and `once` use whale paper swaps for eligible spot entries on the latest closed bar. Short entries, including Track B, require derivatives and are skipped. Historical replay uses the simulator for both directions.

Keep the journal with the paper state when restarting. Ichiro restores each track's fills and balances from its journal. Use a separate root for historical replay.

## Review a paper week

Run `python -m ichiro.paper readiness --track A-S1-H4 --root PAPER_ROOT` with the candidate track and its forward paper directory. The report covers the last seven complete UTC days. It checks daily decisions, duplicate events, review gaps and unmatched records. It requires a reviewed outcome and shows performance for Jhonny to assess. Passing only means you can ask Jhonny for separate approval. The command never starts trading.

The rehearsal saves a checkpoint in a temporary directory, reopens it, retries the saved events and verifies that the remaining events appear exactly once. It leaves the running process and its files alone.

### Stop and recover the paper runner

1. After the runner prints a completed cycle, press Ctrl+C during the interval. Confirm the process has exited.
2. Keep `journal/` and `state/` together under the same root. Run `python -m ichiro.journal validate --root PAPER_ROOT` and `python -m ichiro.paper status --root PAPER_ROOT`. If validation fails or the saved cycle is missing, stay stopped and reconcile the records.
3. To resume paper trading, start a single `python -m ichiro.paper run --root PAPER_ROOT` process. Check the next completed cycle and validate the journal again.

## Replay the Phoenix paper report

From the repository root run `PYTHONPATH=src python3 -m ichiro.phoenix_report`. This reads the [archived backtest](strategies/backtests/v0.1/2026-11-15-phoenix-majors/report.md) summary for every [registered setup](strategies/v0-rules.md) without reopening the sealed holdout. The original simulator included trading costs and hourly funding. Drawdown is shown as a loss magnitude. N/A means no completed holdout trades. No trial passed. Leave the strategies in research.
