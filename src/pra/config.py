"""The action's config file: which agent-eval-harness suites to run, and their thresholds."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import yaml
from aeh.metrics import HIGHER_IS_BETTER


@dataclass
class Suite:
    name: str
    config: Path  # absolute path to the aeh run config
    max_drop: dict[str, float] = field(default_factory=dict)


def load_suites(path: str | Path) -> list[Suite]:
    """Parse ``prompt-regression.yaml``. Suite config paths are relative to that file."""
    path = Path(path).resolve()
    data = yaml.safe_load(path.read_text()) or {}
    suites = []
    for raw in data.get("suites", []):
        unknown = set(raw.get("max_drop", {})) - set(HIGHER_IS_BETTER)
        if unknown:
            raise ValueError(f"suite {raw.get('name')!r}: unknown metrics {sorted(unknown)}")
        suites.append(
            Suite(
                name=raw["name"],
                config=(path.parent / raw["config"]).resolve(),
                max_drop={k: float(v) for k, v in raw.get("max_drop", {}).items()},
            )
        )
    if not suites:
        raise ValueError(f"{path} defines no suites")
    names = [s.name for s in suites]
    if len(names) != len(set(names)):
        raise ValueError("suite names must be unique")
    return suites
