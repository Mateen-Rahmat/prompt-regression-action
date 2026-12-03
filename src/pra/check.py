"""Run every suite on the candidate (and baseline, if given) and compare."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from aeh.compare import Comparison, compare_runs
from aeh.runner import load_config, run_eval, save_run
from aeh.types import RunResult

from pra.config import Suite, load_suites


@dataclass
class SuiteOutcome:
    suite: Suite
    candidate: RunResult | None
    baseline: RunResult | None
    comparison: Comparison | None
    error: str | None = None

    @property
    def status(self) -> str:
        if self.error:
            return "error"
        if self.comparison is None:
            return "new"  # no baseline to compare against
        return "pass" if self.comparison.passed else "fail"


def _run(config_path: Path) -> RunResult:
    return run_eval(load_config(config_path))


def run_checks(
    config: str | Path,
    baseline_config: str | Path | None = None,
    out_dir: str | Path | None = None,
) -> list[SuiteOutcome]:
    """Evaluate the candidate suites and diff each against the same-named baseline suite.

    ``baseline_config`` points at the config file inside a checkout of the base
    branch. Suites missing there are reported as new rather than failing.
    """
    suites = load_suites(config)
    baseline_suites: dict[str, Suite] = {}
    if baseline_config and Path(baseline_config).exists():
        baseline_suites = {s.name: s for s in load_suites(baseline_config)}

    outcomes = []
    for suite in suites:
        try:
            candidate = _run(suite.config)
        except Exception as exc:  # noqa: BLE001 - report, don't crash the whole check
            outcomes.append(SuiteOutcome(suite, None, None, None, f"{type(exc).__name__}: {exc}"))
            continue
        baseline = comparison = None
        if suite.name in baseline_suites:
            try:
                baseline = _run(baseline_suites[suite.name].config)
                comparison = compare_runs(baseline, candidate, suite.max_drop)
            except Exception as exc:  # noqa: BLE001 - a broken baseline should not block the PR
                outcomes.append(
                    SuiteOutcome(suite, candidate, None, None, f"baseline failed: {exc}")
                )
                continue
        if out_dir:
            save_run(candidate, Path(out_dir) / f"{suite.name}.candidate.json")
            if baseline:
                save_run(baseline, Path(out_dir) / f"{suite.name}.baseline.json")
        outcomes.append(SuiteOutcome(suite, candidate, baseline, comparison))
    return outcomes


def overall_status(outcomes: list[SuiteOutcome]) -> str:
    statuses = {o.status for o in outcomes}
    if "error" in statuses:
        return "error"
    return "fail" if "fail" in statuses else "pass"
