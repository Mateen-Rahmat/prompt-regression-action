# prompt-regression-action

A support team edits the triage prompt to fix one misrouted ticket type, and quietly breaks two others. Nobody notices until refund requests start landing in the technical queue. `prompt-regression-action` is a GitHub Action that catches this in the pull request: it runs your prompt and agent evals with [agent-eval-harness](https://github.com/Mateen-Rahmat/agent-eval-harness) on the PR branch and on the base branch, diffs the metrics, posts a sticky Markdown comment with pass or fail per suite and the cases that newly fail, and fails the check when a metric drops more than you allow. It runs keyless in mock mode, so this repository's own demo workflow exercises it on every change.

## Architecture

```mermaid
flowchart LR
    PR[Pull request] --> A[action.yml<br/>composite action]
    A --> W1[PR checkout]
    A --> W2[Base branch<br/>git worktree]
    W1 --> C1[prompt-regression.yaml<br/>suites + max_drop]
    W2 --> C2[prompt-regression.yaml<br/>on base]
    C1 --> R[agent-eval-harness<br/>run_eval per suite]
    C2 --> R
    R <--> P[Provider<br/>mock, OpenAI, Anthropic]
    R --> CMP[compare_runs<br/>metric diff, flipped cases]
    CMP --> S[Markdown summary]
    S --> PC[Sticky PR comment]
    S --> JS[Job summary]
    CMP --> X[Exit code<br/>fails the check]
```

## Quickstart

Mock mode needs no API key.

```bash
git clone https://github.com/Mateen-Rahmat/prompt-regression-action.git
cd prompt-regression-action
python -m venv .venv && source .venv/bin/activate
make setup     # pip install -e ".[dev]"
make test      # unit and CLI tests
make demo      # degrade the example prompt and compare it with the original
```

`make demo` copies `example/` to `pra-out/base/`, replaces the `billing` and `technical` descriptions in the copied prompt with vague ones, and runs the check with the original as the baseline. It prints the same Markdown the action posts on a PR and reports a regression.

## Using it in your repository

Example repository layout:

```
your-repo/
  prompt-regression.yaml        which suites to run and how much each metric may drop
  prompts/
    triage_system.txt           the prompts your app ships
    triage_user.txt
  evals/
    triage.yaml                 agent-eval-harness run config
    tickets.jsonl               labelled test cases
    target.py                   loads the prompt files and calls the provider
  .github/workflows/
    prompt-regression.yml
```

`prompt-regression.yaml`:

```yaml
suites:
  - name: ticket-triage
    config: evals/triage.yaml        # relative to this file
    max_drop:
      accuracy: 0.02
      macro_f1: 0.03
```

`.github/workflows/prompt-regression.yml`:

```yaml
name: Prompt regression
on:
  pull_request:
    paths: ["prompts/**", "evals/**", "prompt-regression.yaml"]

permissions:
  contents: read
  pull-requests: write

jobs:
  check:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: Mateen-Rahmat/prompt-regression-action@main
        with:
          config: prompt-regression.yaml
          provider: anthropic             # or openai, or mock
          extra-packages: anthropic
        env:
          ANTHROPIC_API_KEY: ${{ secrets.ANTHROPIC_API_KEY }}
```

Pin to a commit SHA rather than `@main` for anything you rely on. The `example/` folder in this repository is a working copy of this layout.

### Inputs and outputs

| Input | Default | Meaning |
|---|---|---|
| `config` | `prompt-regression.yaml` | Suite file, relative to the repository root |
| `github-token` | `github.token` | Used to post the comment; needs `pull-requests: write` |
| `comment` | `true` | Post or update the sticky PR comment |
| `fail-on-regression` | `true` | Fail the job when a suite regresses or errors |
| `provider` | `mock` | `mock`, `openai` or `anthropic`; keys come from the job's `env` |
| `model` | empty | Optional model override |
| `python-version` | `3.11` | Python used to run the evals |
| `extra-packages` | empty | Extra pip packages your targets need |

Outputs: `status` (`pass`, `fail` or `error`) and `summary-path` (the Markdown file).

## How it works

**Two checkouts, one config.** On a pull request the action fetches the base branch and adds it as a detached `git worktree` in the runner's temp folder. The same `prompt-regression.yaml` path is read in both trees, so the baseline is whatever prompts and test cases the base branch has, not a stored number that can go stale.

**Suites.** Each suite points to an agent-eval-harness run config. Suites are matched by name between branches. A suite that only exists on the PR is reported as `new` and does not fail the check. A suite that crashes is reported as `error` with the exception and does fail it, so a broken eval cannot pass silently.

**Comparison.** For each suite, `compare_runs` from agent-eval-harness diffs every metric (accuracy, label accuracy, macro F1, latency p95, cost per case) and checks the `max_drop` thresholds. "Worse" means lower for quality metrics and higher for latency and cost. It also lists cases that flipped from pass to fail, with the grader's reason, because that list is what a reviewer reads first.

**Reporting.** The summary goes to the job summary and to one PR comment tagged with a hidden `<!-- prompt-regression-action -->` marker. Later pushes update that comment instead of adding new ones. The comment is posted with the REST API through `urllib`, so the action needs nothing beyond agent-eval-harness and PyYAML. If posting fails, for example on a fork PR with a read-only token, the action logs a warning and the job summary and exit code still carry the result.

**The example target.** `example/evals/target.py` reads the prompt files from disk, so editing a prompt changes what is evaluated. In mock mode it registers a deterministic "instruction follower" that reads the category list in the system prompt and picks the category whose listed words overlap most with the ticket. Because it follows the prompt, a worse category description produces a worse score, which lets the demo show a real regression without a key. With a real provider the model reads the same prompt.

## Evaluation results

> **These are mock results.** No API key was available, so the "model" is the deterministic instruction follower described above, not an LLM. The numbers show that the action measures a prompt change end to end; they say nothing about how a real model would react to the same edit.

Run date: 2026-12-03. Provider `mock`. 50 labelled support tickets across 6 categories. Raw runs and the generated comments: [`results/mock-2026-12-03/`](results/mock-2026-12-03/).

| Run | Accuracy | Macro F1 | Check |
|---|---|---|---|
| Example prompt vs itself | 0.900 | 0.899 | pass |
| Degraded prompt vs example | 0.640 (-0.260) | 0.594 (-0.305) | fail: 14 newly failing, 1 newly passing |

The degraded prompt replaces the billing description ("charged, invoice, card, payment, promo code ...") with "money problems" and the technical one with "something is broken". Most newly failing tickets now come back as `unknown`, which the JSON schema grader rejects, and the rest drift to a neighbouring category such as `account_access` or `product_question`. [Pull request #1](https://github.com/Mateen-Rahmat/prompt-regression-action/pull/1) makes exactly this edit and is left open as a live example: the action posted the comment and failed the check with the same numbers.

## Design decisions and trade-offs

- **Baseline from the base branch, not a stored file.** Running the evals twice doubles cost and time with a real model, but the baseline can never drift from what the base branch contains, and a PR that changes the test cases is compared fairly. Caching the base run per commit SHA is the obvious next optimisation.
- **Composite action, not Docker.** Composite actions start in seconds and reuse `setup-python`, and the user's eval targets run in the same Python as the action, so their imports just work. The cost is that the action shares the job's environment.
- **Absolute thresholds per metric.** `max_drop: {accuracy: 0.02}` is easy to read in review. On small datasets one case is several points, so thresholds need to match the dataset size, and there is no significance test yet.
- **New suites pass, crashed suites fail.** Adding a suite should not need a two-step merge, but a suite that cannot run must not look green.
- **One sticky comment.** Updating in place keeps the PR readable after many pushes, at the cost of losing earlier runs from the conversation (they stay in the job summaries).

## Limitations

- Mock results only measure the example's word-overlap stand-in, not a language model.
- The base run is repeated on every push; with a real provider that is twice the API spend per run.
- Fork PRs get a read-only token on `pull_request`, so they get a warning and a job summary instead of a comment.
- No statistical significance testing; a flipped case or two can trip a tight threshold on a small dataset.
- Only agent-eval-harness configs are supported as suites.

## Next steps

- Cache baseline runs by base commit SHA so only the PR side is evaluated.
- Add bootstrap confidence intervals, so a threshold can mean "worse with 95% confidence".
- Support several providers or models per suite and show them side by side in one comment.
- Add a `workflow_run` variant so fork PRs can be commented on safely.

## Project layout

```
action.yml                 composite action (inputs, base worktree, run, cleanup)
src/pra/
  config.py                prompt-regression.yaml loading and validation
  check.py                 run suites on both branches and compare
  summary.py               Markdown comment and job summary
  github.py                sticky comment via the REST API
  cli.py                   `pra` command used by the action
example/                   prompts, eval config, 50 tickets and the prompt-file target
results/                   committed mock runs referenced above
tests/                     config, check, CLI, comment and action metadata tests
.github/workflows/
  ci.yml                   ruff and pytest
  demo.yml                 runs this action on example/ for every PR
```

## License

MIT
