"""The clock, the beds and the seed. Nothing here is fitted.

M4's whole input is one CSV that M3 committed: for each of the 1,595 stays,
what really happened, what the baseline said, and what the model said. From
those three columns this module builds two pools -- patients and measured
errors -- and draws from them independently.

Independently is the word that matters. Pairing each estimate with its own
error would reproduce the cohort exactly and measure nothing.

The one thing in this file that reads the snapshot is
``measured_hour_profile``, and only when a scenario asks for it (D4).
"""

from __future__ import annotations

import csv
import heapq
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from bedline.contract import (
    HOURS_PER_DAY,
    MIX_SHARE,
    SIMULATION_SEED,
    SPREADLESS_SERVICE_TIMES,
    ScenarioError,
    assert_hour_profile_is_measured,
    assert_mix_is_declared,
    assert_service_times_carry_spread,
)
from bedline.scenario import Scenario
from bedline.snapshot import REPO_ROOT

#: M3's output, and M4's only input.
PREDICTIONS_PATH = REPO_ROOT / "data" / "features" / "predictions.csv"

#: Occupancy is read at midday of each recorded day.
SAMPLE_POINT = 0.5


@dataclass(frozen=True)
class Pool:
    """The 1,595 stays, and the two pools drawn from them."""

    stay_ids: np.ndarray
    truth: np.ndarray
    baseline: np.ndarray
    predicted: np.ndarray
    #: The model's measured error, as a difference of logs -- the object M3's
    #: conformal calibration produced and the one thing M4 takes from it.
    log_residual: np.ndarray
    #: The baseline's measured error, in days. The baseline is a constant, so
    #: there is no transform to undo and no reason to invent one.
    baseline_residual: np.ndarray

    def __len__(self) -> int:
        return len(self.truth)

    def members(self, mix: str) -> np.ndarray:
        """Which stays a ward with this case mix admits.

        The quarters are ranked by the model's estimate, not by the truth. A
        ward is chosen from what is known at hour 24, which is the only
        ranking a planner could actually act on.
        """
        assert_mix_is_declared(mix)
        if mix == "whole_cohort":
            return np.arange(len(self))
        size = int(len(self) * MIX_SHARE)
        order = np.argsort(-self.predicted, kind="stable")
        return np.sort(order[:size] if mix == "sicker_quarter" else order[-size:])


def load_pool(path: Path = PREDICTIONS_PATH) -> Pool:
    if not path.exists():
        raise FileNotFoundError(
            f"no predictions at {path}. Run `uv run bedline model` to write them."
        )
    with path.open(encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))
    if not rows:
        raise ScenarioError(f"{path} holds no rows")
    truth = np.array([float(r["truth_days"]) for r in rows])
    baseline = np.array([float(r["baseline_days"]) for r in rows])
    predicted = np.array([float(r["predicted_days"]) for r in rows])
    return Pool(
        stay_ids=np.array([int(r["patientunitstayid"]) for r in rows]),
        truth=truth,
        baseline=baseline,
        predicted=predicted,
        log_residual=np.log1p(truth) - np.log1p(predicted),
        baseline_residual=truth - baseline,
    )


def measured_hour_profile() -> np.ndarray:
    """The cohort's own admission hours, as 24 shares summing to 1.

    The only function in M4 that opens the snapshot, and it runs only when a
    scenario sets ``hour_profile="measured"``. The profile swings 5.1-fold
    across the day and changes mean occupancy by about a quarter of a bed,
    which is why D4 leaves it off by default and documents it rather than
    arguing about it.
    """
    import duckdb  # noqa: PLC0415 -- the import is the point: only this path needs it

    from bedline import features, snapshot  # noqa: PLC0415

    con = duckdb.connect()
    try:
        rows = con.execute(
            f"""
            SELECT CAST(SUBSTR(pt.unitadmittime24, 1, 2) AS INTEGER) AS hour, COUNT(*) AS n
            FROM read_csv('{snapshot.table_path("patient")}', header=true, all_varchar=true) pt
            JOIN read_parquet('{features.FEATURES_PATH}') f
              ON f.patientunitstayid = CAST(pt.patientunitstayid AS BIGINT)
            GROUP BY 1
            """
        ).fetchall()
    finally:
        con.close()
    counts = np.zeros(HOURS_PER_DAY)
    for hour, n in rows:
        counts[int(hour)] = n
    if counts.sum() == 0:
        raise ScenarioError("no admission hours found in the cohort")
    return counts / counts.sum()


def draw_service_times(
    pool: Pool, members: np.ndarray, source: str, count: int, rng: np.random.Generator
) -> np.ndarray:
    """How long each simulated patient occupies a bed.

    Three sources, all measured, none fitted:

    ``measured``          resample the cohort's true remaining stays. The
                          control: no model anywhere, and no way to tell one
                          ward's case mix from another's.
    ``baseline_spread``   M1's one-line rule plus a measured error. What the
                          project would have had without M3.
    ``model_spread``      M3's estimate plus an error drawn independently
                          from M3's residual pool.

    A fourth exists in the contract and is refused here by name.
    """
    assert_service_times_carry_spread(source)
    picked = members[rng.integers(0, len(members), count)]
    if source == "measured":
        return pool.truth[picked]
    n = len(pool)
    if source == "baseline_spread":
        drawn = pool.baseline[picked] + pool.baseline_residual[rng.integers(0, n, count)]
    else:
        drawn = np.expm1(
            np.log1p(pool.predicted[picked]) + pool.log_residual[rng.integers(0, n, count)]
        )
    # A stay cannot run backwards. Clipping is the only place this module
    # touches a sampled value, and it moves 0.0% of draws by more than a day.
    return np.maximum(drawn, 0.0)


@dataclass(frozen=True)
class Run:
    """One simulated year: a bed count for each recorded day."""

    occupancy: np.ndarray
    arrivals: int
    refused: int

    @property
    def admitted(self) -> int:
        return self.arrivals - self.refused


def run_once(
    scenario: Scenario,
    pool: Pool,
    *,
    seed: int,
    profile: np.ndarray | None = None,
) -> Run:
    """One run of one scenario. Same seed, same answer, on any machine."""
    return _run(scenario, pool, seed=seed, profile=profile, source=scenario.service_times)


def run_refused_source(
    scenario: Scenario,
    pool: Pool,
    *,
    seed: int,
    source: str,
    profile: np.ndarray | None = None,
) -> Run:
    """Run a scenario with a service-time source the contract refuses.

    One caller, the audit, which publishes the figure the refusal exists to
    prevent: a refusal nobody can see working is a refusal nobody can trust.

    The forbidden source is passed here as an argument and never through a
    Scenario, because a Scenario cannot be built holding it -- the refusal
    runs in ``model_post_init`` and ``model_construct`` does not skip it. So
    the dangerous value exists only inside this call, by name, and cannot be
    carried anywhere, serialised, or reached by accident.
    """
    if source != SPREADLESS_SERVICE_TIMES:
        raise ScenarioError(
            f"run_refused_source is for {SPREADLESS_SERVICE_TIMES!r} only; "
            f"{source!r} is an ordinary source and goes through run_once"
        )
    return _run(scenario, pool, seed=seed, profile=profile, source=source, refused=True)


def _run(
    scenario: Scenario,
    pool: Pool,
    *,
    seed: int,
    profile: np.ndarray | None,
    source: str,
    refused: bool = False,
    window: tuple[int, int] | None = None,
) -> Run:
    assert_hour_profile_is_measured(profile, name=scenario.hour_profile)
    warm_up_days, recorded_days = window or (scenario.warm_up_days, scenario.recorded_days)
    rng = np.random.default_rng(seed)
    total = warm_up_days + recorded_days

    # Arrivals: a homogeneous Poisson process, by day, then spread within it.
    per_day = rng.poisson(scenario.arrivals_per_day, total)
    count = int(per_day.sum())
    if scenario.hour_profile == "flat":
        fraction = rng.random(count)
    else:
        assert profile is not None
        hour = rng.choice(HOURS_PER_DAY, size=count, p=profile)
        fraction = (hour + rng.random(count)) / HOURS_PER_DAY
    start = np.repeat(np.arange(total, dtype=float), per_day) + fraction

    members = pool.members(scenario.patient_mix)
    if refused:
        service = np.maximum(pool.predicted[members[rng.integers(0, len(members), count)]], 0.0)
    else:
        service = draw_service_times(pool, members, source, count, rng)

    order = np.argsort(start, kind="stable")
    start, service = start[order], service[order]
    grid = np.arange(warm_up_days, total, dtype=float) + SAMPLE_POINT

    if scenario.beds is None:
        end = start + service
        occupancy = ((start[None, :] <= grid[:, None]) & (end[None, :] > grid[:, None])).sum(axis=1)
        return Run(occupancy=occupancy.astype(int), arrivals=count, refused=0)

    # D5: a patient the unit cannot admit is refused and counted, not queued.
    # The heap holds the end time of each occupied bed; its smallest entry is
    # the bed that frees next.
    occupied: list[float] = []
    refused = 0
    admitted_start: list[float] = []
    admitted_end: list[float] = []
    for begins, lasts in zip(start, service, strict=True):
        while occupied and occupied[0] <= begins:
            heapq.heappop(occupied)
        if len(occupied) >= scenario.beds:
            refused += 1
            continue
        heapq.heappush(occupied, begins + lasts)
        admitted_start.append(begins)
        admitted_end.append(begins + lasts)
    began = np.array(admitted_start)
    ended = np.array(admitted_end)
    if began.size == 0:
        return Run(occupancy=np.zeros(len(grid), dtype=int), arrivals=count, refused=refused)
    occupancy = ((began[None, :] <= grid[:, None]) & (ended[None, :] > grid[:, None])).sum(axis=1)
    return Run(occupancy=occupancy.astype(int), arrivals=count, refused=refused)


@dataclass(frozen=True)
class Outcome:
    """Every run of one scenario, and the distribution they make together."""

    scenario: Scenario
    daily: np.ndarray  #: runs x recorded_days
    run_means: np.ndarray
    arrivals: np.ndarray
    refused: np.ndarray

    @property
    def mean_occupancy(self) -> float:
        return float(self.run_means.mean())

    @property
    def standard_error(self) -> float:
        """The spread of the MEAN across runs: a fact about the draws alone.

        Never reported without the arrival sensitivity beside it, which is
        twenty times larger and is a fact about the assumption.
        """
        return float(self.run_means.std(ddof=1) / np.sqrt(len(self.run_means)))

    @property
    def run_spread(self) -> float:
        return float(self.run_means.std(ddof=1))

    def percentile(self, share: float) -> float:
        """Nearest-rank, as the contract has declared since M1."""
        flat = np.sort(self.daily.reshape(-1))
        rank = int(np.ceil(share * len(flat)))
        return float(flat[max(rank, 1) - 1])

    @property
    def peak(self) -> float:
        return float(self.daily.max(axis=1).mean())

    def days_over(self, beds: int) -> float:
        return float((self.daily > beds).mean())

    @property
    def refused_per_year(self) -> float:
        total = float(self.refused.mean())
        return total * 365.0 / self.scenario.total_days


def simulate(
    scenario: Scenario,
    pool: Pool,
    *,
    profile: np.ndarray | None = None,
    refused_source: str | None = None,
) -> Outcome:
    """Run a scenario its declared number of times.

    Each run is seeded with the scenario's seed plus its index, so the
    scenario as a whole is reproducible and no two runs inside it share a
    shuffle -- one draw wearing two hundred hats is still one draw.
    """
    if scenario.hour_profile == "measured" and profile is None:
        profile = measured_hour_profile()
    if refused_source is None:
        runs = [
            run_once(scenario, pool, seed=scenario.seed + index, profile=profile)
            for index in range(scenario.runs)
        ]
    else:
        runs = [
            run_refused_source(
                scenario, pool, seed=scenario.seed + index, source=refused_source, profile=profile
            )
            for index in range(scenario.runs)
        ]
    daily = np.vstack([r.occupancy for r in runs])
    return Outcome(
        scenario=scenario,
        daily=daily,
        run_means=daily.mean(axis=1),
        arrivals=np.array([r.arrivals for r in runs]),
        refused=np.array([r.refused for r in runs]),
    )


def trace_from_empty(scenario: Scenario, pool: Pool, *, seed: int, days: int) -> np.ndarray:
    """Occupancy from day zero, warm-up included. The audit's one caller.

    Recording from an empty unit is exactly what a scenario may not do -- it
    is how a figure ends up quietly optimistic -- so it is not reachable
    through Scenario at all. This function measures the warm-up itself, which
    is the one question that needs the days a scenario throws away.
    """
    return _run(
        scenario,
        pool,
        seed=seed,
        profile=None,
        source=scenario.service_times,
        window=(0, days),
    ).occupancy


def littles_law(scenario: Scenario, service: np.ndarray) -> float:
    """Arrival rate times mean service time: beds, by an identity.

    The only check in this milestone that compares the code against something
    outside itself. It holds whatever the distribution's shape, which makes it
    a check on the arithmetic and never on the assumptions.
    """
    return float(scenario.arrivals_per_day * service.mean())


def sampled_service_times(
    pool: Pool,
    source: str,
    *,
    mix: str = "whole_cohort",
    draws: int = 400_000,
    seed: int = SIMULATION_SEED,
) -> np.ndarray:
    """A large sample from one service-time source, for measuring its bias."""
    rng = np.random.default_rng(seed)
    return draw_service_times(pool, pool.members(mix), source, draws, rng)
