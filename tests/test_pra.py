import json
import shutil
from pathlib import Path

import pytest
import yaml

from pra.check import overall_status, run_checks
from pra.cli import main
from pra.config import load_suites
from pra.github import GitHubClient
from pra.summary import MARKER, render

ROOT = Path(__file__).parent.parent
EXAMPLE = ROOT / "example"
FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture(autouse=True)
def mock_env(monkeypatch):
    monkeypatch.setenv("AEH_PROVIDER", "mock")
    for var in ("GITHUB_OUTPUT", "GITHUB_STEP_SUMMARY", "GITHUB_EVENT_PATH", "AEH_MODEL"):
        monkeypatch.delenv(var, raising=False)


def copy_example(dest: Path) -> Path:
    """Copy the example with a pinned known-good prompt.

    The example prompt is meant to be edited in demo pull requests, so tests
    use their own copy of the original instead of whatever the branch has.
    """
    shutil.copytree(EXAMPLE, dest)
    shutil.copy(FIXTURES / "triage_system.txt", dest / "prompts" / "triage_system.txt")
    return dest / "prompt-regression.yaml"


def degrade_prompt(config: Path) -> None:
    """Simulate a careless prompt edit: vaguer category descriptions."""
    prompt = config.parent / "prompts" / "triage_system.txt"
    text = prompt.read_text()
    text = text.replace(
        "- billing: charged, charge, billed, invoice, receipt, card, payment, promo code, "
        "subscription, refund of a charge",
        "- billing: money questions",
    )
    text = text.replace(
        "- technical: app, website, crash, error, bug, slow, page, load, search, notifications, "
        "upload",
        "- technical: anything broken",
    )
    prompt.write_text(text)


def test_load_suites_resolves_paths_and_validates(tmp_path):
    suites = load_suites(EXAMPLE / "prompt-regression.yaml")
    assert suites[0].name == "ticket-triage"
    assert suites[0].config == (EXAMPLE / "evals" / "triage.yaml").resolve()
    bad = tmp_path / "bad.yaml"
    bad.write_text("suites:\n  - {name: a, config: x.yaml, max_drop: {vibes: 1}}\n")
    with pytest.raises(ValueError, match="unknown metrics"):
        load_suites(bad)
    empty = tmp_path / "empty.yaml"
    empty.write_text("suites: []\n")
    with pytest.raises(ValueError):
        load_suites(empty)


def test_unchanged_prompt_passes(tmp_path):
    base = copy_example(tmp_path / "base")
    head = copy_example(tmp_path / "head")
    outcomes = run_checks(head, base, tmp_path / "out")
    assert overall_status(outcomes) == "pass"
    assert outcomes[0].comparison.newly_failing == []
    assert (tmp_path / "out" / "ticket-triage.baseline.json").exists()


def test_degraded_prompt_fails_with_case_list(tmp_path):
    base = copy_example(tmp_path / "base")
    head = copy_example(tmp_path / "head")
    degrade_prompt(head)
    outcomes = run_checks(head, base)
    assert overall_status(outcomes) == "fail"
    body = render(outcomes, "main", "abcdef1234")
    assert body.startswith(MARKER)
    assert "Regression detected" in body and "regressed" in body
    assert "Newly failing" in body and "`t01`" in body


def test_new_suite_without_baseline(tmp_path):
    head = copy_example(tmp_path / "head")
    outcomes = run_checks(head, tmp_path / "missing.yaml")
    assert outcomes[0].status == "new"
    assert "No baseline" in render(outcomes)


def test_broken_suite_is_reported_as_error(tmp_path):
    cfg = tmp_path / "pr.yaml"
    cfg.write_text("suites:\n  - {name: broken, config: nope.yaml}\n")
    outcomes = run_checks(cfg)
    assert outcomes[0].status == "error" and overall_status(outcomes) == "error"
    assert "FileNotFoundError" in render(outcomes)


def test_cli_exit_code_outputs_and_summary(tmp_path, monkeypatch):
    base = copy_example(tmp_path / "base")
    head = copy_example(tmp_path / "head")
    degrade_prompt(head)
    gh_out, gh_sum = tmp_path / "out.txt", tmp_path / "sum.md"
    monkeypatch.setenv("GITHUB_OUTPUT", str(gh_out))
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(gh_sum))
    args = ["--config", str(head), "--baseline-config", str(base), "--out-dir", str(tmp_path / "o")]
    assert main(args) == 0
    assert main([*args, "--fail-on-regression"]) == 1
    assert "status=fail" in gh_out.read_text()
    assert MARKER in gh_sum.read_text()


def test_cli_comments_on_pull_request(tmp_path, monkeypatch):
    head = copy_example(tmp_path / "head")
    event = tmp_path / "event.json"
    event.write_text(json.dumps({"pull_request": {"number": 7}}))
    monkeypatch.setenv("GITHUB_EVENT_PATH", str(event))
    monkeypatch.setenv("GITHUB_TOKEN", "test-token")
    monkeypatch.setenv("GITHUB_REPOSITORY", "owner/repo")
    calls = []
    monkeypatch.setattr(GitHubClient, "upsert_comment", lambda self, pr, body: calls.append(pr))
    assert main(["--config", str(head), "--comment", "--out-dir", str(tmp_path / "o")]) == 0
    assert calls == [7]


def test_cli_comment_failure_is_a_warning(tmp_path, monkeypatch, capsys):
    import urllib.error

    head = copy_example(tmp_path / "head")
    event = tmp_path / "event.json"
    event.write_text(json.dumps({"pull_request": {"number": 7}}))
    monkeypatch.setenv("GITHUB_EVENT_PATH", str(event))
    monkeypatch.setenv("GITHUB_TOKEN", "read-only")
    monkeypatch.setenv("GITHUB_REPOSITORY", "owner/repo")

    def refuse(self, pr, body):
        raise urllib.error.HTTPError("u", 403, "Resource not accessible", {}, None)

    monkeypatch.setattr(GitHubClient, "upsert_comment", refuse)
    assert main(["--config", str(head), "--comment", "--out-dir", str(tmp_path / "o")]) == 0
    assert "::warning::Could not post the PR comment" in capsys.readouterr().out


class FakeGitHub(GitHubClient):
    def __init__(self, existing):
        super().__init__("t", "o/r")
        self.existing = existing
        self.log = []

    def _request(self, method, path, body=None):
        self.log.append((method, path))
        if method == "GET":
            return self.existing
        return {}


def test_upsert_updates_existing_sticky_comment():
    gh = FakeGitHub([{"id": 1, "body": "unrelated"}, {"id": 2, "body": f"{MARKER}\nold"}])
    assert gh.upsert_comment(5, "new") == "updated"
    assert ("PATCH", "/repos/o/r/issues/comments/2") in gh.log


def test_upsert_creates_when_absent():
    gh = FakeGitHub([{"id": 1, "body": "unrelated"}])
    assert gh.upsert_comment(5, "new") == "created"
    assert ("POST", "/repos/o/r/issues/5/comments") in gh.log


def test_action_metadata():
    action = yaml.safe_load((ROOT / "action.yml").read_text())
    assert action["runs"]["using"] == "composite"
    assert {"config", "github-token", "fail-on-regression", "provider"} <= set(action["inputs"])
    assert action["outputs"]["status"]["value"] == "${{ steps.check.outputs.status }}"
