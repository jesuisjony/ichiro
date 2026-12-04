# AGENTS.md

## Commands

- Check everything: `./scripts/verify.sh`. CI runs the same script.

## Gotchas

## Decisions not in the repo

- Moving to the next phase is Jhonny's call.
- Paper trading only. No live orders and no real capital until Jhonny approves moving to the live phase.
- The charter and `decisions/` are edited only by Jhonny. Propose changes in the PR description instead.
- Never add exchange API keys or wallet secrets to the repo or CI.
- When opening a PR, enable auto-merge (gh pr merge --auto --squash).
