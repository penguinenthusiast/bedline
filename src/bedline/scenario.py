"""A scenario: the assumptions, stated, as one object.

This module holds no arithmetic. It exists so that a number produced by the
simulation physically cannot be separated from the premises that produced it
-- Plan 04's first way to mislead, and the only one of the four that no
amount of testing the arithmetic would catch.

Nothing here is fitted. Nothing here reads the snapshot. A scenario is what a
person decided, written down.
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from bedline.contract import (
    DEFAULT_RECORDED_DAYS,
    HOUR_PROFILES,
    DEFAULT_RUNS,
    DEFAULT_WARM_UP_DAYS,
    FULL_UNIT_POLICY,
    HEADLINE_SERVICE_TIMES,
    ScenarioError,
    assert_mix_is_declared,
    assert_runs_are_enough,
    assert_scenario_is_complete,
    assert_service_times_carry_spread,
    assert_warm_up_is_enough,
)
from bedline.snapshot import REPO_ROOT

#: The declared scenarios, committed so a change to an assumption shows up in
#: a diff rather than in somebody's terminal history (D10).
SCENARIOS_PATH = REPO_ROOT / "data" / "scenarios.json"


class Scenario(BaseModel):
    """One set of assumptions about a unit. Frozen, and complete by force.

    ``extra="forbid"`` so a misspelled assumption is an error rather than a
    silently ignored field, and every assumption Plan 04 calls required has
    no default here. ``warm_up_days`` and ``recorded_days`` do carry the
    contract's values, because those are facts about the measurement rather
    than claims about the ward -- and both are still checked.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    name: str
    question: str

    # The six a scenario must state for itself. No defaults, by design.
    arrivals_per_day: float = Field(gt=0)
    beds: int | None = Field(description="None means demand with no capacity limit")
    patient_mix: str
    service_times: str
    seed: int
    runs: int

    # Facts about how the measurement is taken, not about the ward.
    warm_up_days: int = DEFAULT_WARM_UP_DAYS
    recorded_days: int = DEFAULT_RECORDED_DAYS
    hour_profile: str = "flat"

    def model_post_init(self, _context: object) -> None:
        assert_scenario_is_complete(self.model_fields_set | {"warm_up_days", "recorded_days"})
        assert_mix_is_declared(self.patient_mix)
        assert_service_times_carry_spread(self.service_times)
        assert_runs_are_enough(self.runs)
        assert_warm_up_is_enough(self.warm_up_days)
        if self.beds is not None and self.beds < 1:
            raise ScenarioError(f"beds is {self.beds}; a unit has at least one bed")
        if self.recorded_days < 1:
            raise ScenarioError(f"recorded_days is {self.recorded_days}")
        # Only the NAME is checked here. A scenario never carries the profile
        # itself: it is read from the cohort at run time, and simulate._run
        # refuses to start without it.
        if self.hour_profile not in HOUR_PROFILES:
            raise ScenarioError(f"hour_profile {self.hour_profile!r} is not one of {HOUR_PROFILES}")

    @property
    def total_days(self) -> int:
        return self.warm_up_days + self.recorded_days

    @property
    def expected_arrivals(self) -> float:
        return self.arrivals_per_day * self.total_days

    def assumptions(self) -> dict[str, Any]:
        """What goes on the screen beside the answer, and in the audit."""
        return {
            "arrivals_per_day": self.arrivals_per_day,
            "beds": self.beds,
            "patient_mix": self.patient_mix,
            "service_times": self.service_times,
            "seed": self.seed,
            "runs": self.runs,
            "warm_up_days": self.warm_up_days,
            "recorded_days": self.recorded_days,
            "hour_profile": self.hour_profile,
            "when_full": FULL_UNIT_POLICY,
        }

    def replace(self, **changes: Any) -> Scenario:
        """A sibling scenario. Re-validated, never mutated."""
        return Scenario(**{**self.model_dump(), **changes})


def headline(**changes: Any) -> Scenario:
    """The scenario every comparison in the audit is anchored on.

    Eight arrivals a day into twenty-five beds is an assumption and nothing
    more. What the audit measures is never this number -- it is the
    difference between ways of answering the same question underneath it.
    """
    base = {
        "name": "headline",
        "question": "What does a 25-bed unit taking 8 patients a day look like?",
        "arrivals_per_day": 8.0,
        "beds": None,
        "patient_mix": "whole_cohort",
        "service_times": HEADLINE_SERVICE_TIMES,
        "seed": 1000,
        "runs": DEFAULT_RUNS,
    }
    return Scenario(**{**base, **changes})


def declared() -> list[Scenario]:
    """The named scenarios, read from the committed file."""
    if not SCENARIOS_PATH.exists():
        raise FileNotFoundError(
            f"no scenarios at {SCENARIOS_PATH}. Run `uv run bedline simulate` to write them."
        )
    raw = json.loads(SCENARIOS_PATH.read_text(encoding="utf-8"))
    return [Scenario(**entry) for entry in raw["scenarios"]]


def write_declared(scenarios: Sequence[Scenario], path: Path = SCENARIOS_PATH) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "note": (
            "The assumptions behind every figure in reports/simulation-audit.json. "
            "These are decisions, not measurements: they are the part of this project "
            "a reader is entitled to disagree with, which is why they are in version "
            "control where a change to them shows up in a diff."
        ),
        "scenarios": [s.model_dump() for s in scenarios],
    }
    path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    return path
