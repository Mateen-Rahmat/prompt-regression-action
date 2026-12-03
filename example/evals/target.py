"""Prompt-file target for agent-eval-harness.

Reads the system prompt and user template from files, so a pull request that
edits a prompt changes what gets evaluated.

Mock mode: a deterministic "instruction follower" reads the category list in
the system prompt and picks the category whose listed words overlap most with
the ticket. It follows whatever the prompt says, so editing the prompt changes
the mock's behaviour, which is what lets this demo show real regressions
without an API key. With a real provider, the model reads the same prompt.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from aeh.dataset import Case
from aeh.providers import Completion, Message, MockProvider, MockRule, Provider
from aeh.types import AgentOutput

HERE = Path(__file__).parent
CATEGORY_LINE = re.compile(r"^- ([a-z_]+): (.+)$", re.M)


def _words(text: str) -> set[str]:
    return {w.rstrip("s") for w in re.findall(r"[a-z0-9]+", text.lower()) if len(w) > 2}


def follow_category_list(system: str, messages: list[Message], tools: list) -> Completion:
    ticket = _words(messages[-1].content)
    categories = CATEGORY_LINE.findall(system)
    scores = {name: len(ticket & _words(desc)) for name, desc in categories}
    best = max(scores, key=lambda n: scores[n]) if scores and max(scores.values()) else "unknown"
    text = json.dumps({"category": best})
    return Completion(text, [], "mock", len(system.split()) + len(ticket), 4)


def run(
    case: Case,
    provider: Provider,
    system_path: str = "../prompts/triage_system.txt",
    template_path: str = "../prompts/triage_user.txt",
) -> AgentOutput:
    system = (HERE / system_path).read_text()
    template = (HERE / template_path).read_text()
    if isinstance(provider, MockProvider) and not any(
        r.name == "prompt-follow" for r in provider.rules
    ):
        provider.add_rule(
            MockRule("prompt-follow", lambda s, m, t: "Categories:" in s, follow_category_list)
        )
    ticket = case.input if isinstance(case.input, str) else "\n".join(case.input)
    completion = provider.complete(
        [Message(role="user", content=template.replace("{input}", ticket))],
        system=system,
        max_tokens=50,
    )
    return AgentOutput(
        output=completion.text,
        input_tokens=completion.input_tokens,
        output_tokens=completion.output_tokens,
        model=completion.model,
    )
