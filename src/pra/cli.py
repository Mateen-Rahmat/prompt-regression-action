"""``pra``: run the regression check, write the summary, comment on the PR."""

from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.error
from pathlib import Path

from pra.check import overall_status, run_checks
from pra.github import GitHubClient
from pra.summary import render


def _pr_number() -> int | None:
    event_path = os.getenv("GITHUB_EVENT_PATH")
    if not event_path or not Path(event_path).exists():
        return None
    event = json.loads(Path(event_path).read_text())
    pr = event.get("pull_request") or {}
    return pr.get("number")


def _append(env_var: str, text: str) -> None:
    target = os.getenv(env_var)
    if target:
        with open(target, "a", encoding="utf-8") as fh:
            fh.write(text)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="pra", description=__doc__)
    parser.add_argument("--config", default="prompt-regression.yaml")
    parser.add_argument("--baseline-config", help="Same config file inside a base-branch checkout")
    parser.add_argument("--base-ref", help="Name of the base branch, for the summary")
    parser.add_argument("--base-sha")
    parser.add_argument("--out-dir", default="pra-out")
    parser.add_argument("--comment", action="store_true", help="Post or update the PR comment")
    parser.add_argument("--fail-on-regression", action="store_true")
    args = parser.parse_args(argv)

    outcomes = run_checks(args.config, args.baseline_config, args.out_dir)
    status = overall_status(outcomes)
    body = render(outcomes, args.base_ref, args.base_sha)

    out = Path(args.out_dir)
    out.mkdir(parents=True, exist_ok=True)
    (out / "summary.md").write_text(body)
    print(body)
    _append("GITHUB_STEP_SUMMARY", body)
    _append("GITHUB_OUTPUT", f"status={status}\nsummary-path={out / 'summary.md'}\n")

    if args.comment:
        pr = _pr_number()
        token = os.getenv("GITHUB_TOKEN")
        repo = os.getenv("GITHUB_REPOSITORY")
        if pr and token and repo:
            api = os.getenv("GITHUB_API_URL", "https://api.github.com")
            try:
                result = GitHubClient(token, repo, api).upsert_comment(pr, body)
                print(f"PR comment {result} on #{pr}")
            except urllib.error.URLError as exc:
                # Fork PRs get a read-only token. The job summary and exit code
                # still carry the result, so a failed comment is only a warning.
                print(f"::warning::Could not post the PR comment: {exc}")
        else:
            print("Not a pull request event or no token; skipping PR comment.")

    if args.fail_on_regression and status != "pass":
        print(f"Regression check status: {status}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
