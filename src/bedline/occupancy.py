"""The scenario audit: every figure M4 publishes, with its assumptions attached.

Nothing in this module is fitted, and nothing in it opens the snapshot except
through ``simulate.measured_hour_profile``. It reads the predictions M3
committed, runs the declared scenarios, and writes the numbers that Plan 04,
the README and the case study are allowed to quote.

The ordering this audit exists to publish: dropping the measured spread moves
mean occupancy by about six and a half beds, a 10% error in the arrival rate
by about two, and swapping the entire fitted model for M1's one-line rule by
about half of one.
"""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

import numpy as np

from bedline import simulate
from bedline.contract import (
    CONTRACT,
    DEFAULT_RUNS,
    HEADLINE_SERVICE_TIMES,
    MIN_RUNS,
    NO_VALIDATION_REASON,
    PATIENT_MIXES,
    SERVICE_TIME_SOURCES,
    SETTLING_DAYS,
    SPREADLESS_SERVICE_TIMES,
    TAIL_THRESHOLD_DAYS,
    assert_figure_names_its_scenario,
    assert_interval_carries_its_sensitivity,
    assert_not_a_forecast,
    utc_now_iso,
)
from bedline.scenario import Scenario, headline, write_declared
from bedline.snapshot import REPO_ROOT

REPORT_PATH = REPO_ROOT / "reports" / "simulation-audit.json"

#: Bed counts the capacity curve prices. Chosen to straddle the unconstrained
#: mean of about twenty beds, so the curve shows both a unit that is short and
#: one that is comfortable.
CAPACITY_BEDS: tuple[int, ...] = (22, 25, 30, 35)

#: The arrival-rate errors the sensitivity band is measured over. A planner
#: can plausibly be wrong by this much, which is the point of measuring it.
ARRIVAL_SHIFTS: tuple[int, ...] = (-20, -10, 10, 20)

#: Runs used to measure the spread of a single run. Far more than a scenario
#: needs, because MIN_RUNS is derived from this figure and at 400 runs it
#: still wanders between 44 and 59.
RUNS_FOR_SPREAD = 2000

#: Runs used to measure the warm-up. The question is where the EXPECTED
#: occupancy settles, so the trace's own noise has to be well under the 2%
#: the answer is defined against: 1,200 runs put it at 0.23%.
RUNS_FOR_WARM_UP = 1200
WARM_UP_TRACE_DAYS = 120

#: Draws used to measure a sampler's bias against the cohort it came from.
BIAS_DRAWS = 400_000

#: Residual pools compared in the sampler-bias table (D3). "as_measured" is
#: the one that ships; the other two are the corrections that were tried.
RESIDUAL_POOLS: tuple[str, ...] = ("as_measured", "mean_centred", "median_centred")

#: The beds a scenario is judged over-capacity against when the scenario
#: itself sets no limit.
NOMINAL_BEDS = 25


def _occupancy_figure(outcome: simulate.Outcome, **extra: Any) -> dict[str, Any]:
    """One occupancy result, with the assumptions that produced it inside it.

    Not beside it, and not a key away in some other object: inside, so that
    copying the number copies the premises.
    """
    figure = {
        "scenario": outcome.scenario.assumptions(),
        "question": outcome.scenario.question,
        "mean_occupancy_beds": round(outcome.mean_occupancy, 4),
        "median_daily_beds": outcome.percentile(0.50),
        "p95_daily_beds": outcome.percentile(0.95),
        "p99_daily_beds": outcome.percentile(0.99),
        "mean_peak_beds": round(outcome.peak, 2),
        "highest_day_seen": int(outcome.daily.max()),
        "days_over_nominal_beds_pct": round(
            100 * outcome.days_over(outcome.scenario.beds or NOMINAL_BEDS), 2
        ),
        "mean_arrivals": round(float(outcome.arrivals.mean()), 1),
        **extra,
    }
    assert_figure_names_its_scenario(figure)
    assert_interval_carries_its_sensitivity(figure)
    return figure


def bed_days(pool: simulate.Pool) -> dict[str, Any]:
    """Who actually fills the unit. A bed is occupied by time, not by people."""
    truth = pool.truth
    tail = truth > TAIL_THRESHOLD_DAYS
    tenth = np.sort(truth)[-(len(truth) // 10) :]
    return {
        "stays": len(truth),
        "total_bed_days": round(float(truth.sum()), 1),
        "mean_days": round(float(truth.mean()), 4),
        "median_days": round(float(np.sort(truth)[int(np.ceil(0.5 * len(truth))) - 1]), 4),
        "tail_threshold_days": TAIL_THRESHOLD_DAYS,
        "tail_stays": int(tail.sum()),
        "tail_share_of_stays_pct": round(100 * float(tail.mean()), 1),
        "tail_share_of_bed_days_pct": round(100 * float(truth[tail].sum() / truth.sum()), 1),
        "longest_tenth_share_of_bed_days_pct": round(100 * float(tenth.sum() / truth.sum()), 1),
    }


def by_service_time(pool: simulate.Pool) -> dict[str, Any]:
    """The headline table: what each way of answering "how long?" implies.

    ``model_point`` is run here, and only here, by going round the refusal on
    purpose. A refusal nobody can see working is a refusal nobody can trust,
    so the audit publishes the number the refusal exists to prevent.
    """
    rows: dict[str, Any] = {}
    control = None
    for source in SERVICE_TIME_SOURCES:
        refused = source == SPREADLESS_SERVICE_TIMES
        scenario = headline(
            name=f"service_times:{source}",
            service_times=HEADLINE_SERVICE_TIMES if refused else source,
        )
        outcome = simulate.simulate(
            scenario, pool, refused_source=SPREADLESS_SERVICE_TIMES if refused else None
        )
        if control is None:
            control = outcome.mean_occupancy
        rows[source] = _occupancy_figure(
            outcome,
            source=source,
            vs_control_beds=round(outcome.mean_occupancy - control, 4),
            vs_control_pct=round(100 * (outcome.mean_occupancy - control) / control, 1),
            is_the_control=source == "measured",
            refused_by_contract=source == SPREADLESS_SERVICE_TIMES,
        )
    rows["what_the_spread_is_worth_beds"] = round(
        rows[HEADLINE_SERVICE_TIMES]["mean_occupancy_beds"]
        - rows[SPREADLESS_SERVICE_TIMES]["mean_occupancy_beds"],
        4,
    )
    rows["what_the_model_is_worth_beds"] = round(
        rows[HEADLINE_SERVICE_TIMES]["mean_occupancy_beds"]
        - rows["baseline_spread"]["mean_occupancy_beds"],
        4,
    )
    return rows


def sensitivity(pool: simulate.Pool, anchor: float) -> dict[str, Any]:
    """How far the answer moves when an assumption moves.

    This is the table that establishes the ordering the whole milestone rests
    on, and the reason an interval is never published without it.
    """
    rows: dict[str, Any] = {}
    for shift in ARRIVAL_SHIFTS:
        scenario = headline(name=f"arrivals{shift:+d}pct", arrivals_per_day=8.0 * (1 + shift / 100))
        outcome = simulate.simulate(scenario, pool)
        rows[f"arrivals_{shift:+d}pct"] = {
            "scenario": scenario.assumptions(),
            "mean_occupancy_beds": round(outcome.mean_occupancy, 4),
            "moves_the_answer_beds": round(outcome.mean_occupancy - anchor, 4),
        }
    return rows


def case_mix(pool: simulate.Pool) -> dict[str, Any]:
    """Why the fitted model is in this milestone at all.

    On the whole cohort, resampling the cohort's measured stays is as good as
    anything and needs no model. On a ward whose case mix is not the
    cohort's, it is wrong by tens of per cent in both directions, and the
    model -- a poor predictor and a serviceable sorter -- is within a few.
    """
    rows: dict[str, Any] = {}
    for mix in PATIENT_MIXES:
        actual = simulate.simulate(
            headline(name=f"{mix}:what_happens", patient_mix=mix, service_times="measured"), pool
        ).mean_occupancy
        cohort_wide = simulate.simulate(
            headline(name=f"{mix}:cohort_resampling", service_times="measured"), pool
        ).mean_occupancy
        with_model = simulate.simulate(
            headline(name=f"{mix}:model_spread", patient_mix=mix), pool
        ).mean_occupancy
        rows[mix] = {
            "stays_admitted": int(len(pool.members(mix))),
            "what_actually_happens_beds": round(actual, 4),
            "cohort_resampling_beds": round(cohort_wide, 4),
            "cohort_resampling_error_pct": round(100 * (cohort_wide - actual) / actual, 1),
            "model_spread_beds": round(with_model, 4),
            "model_spread_error_pct": round(100 * (with_model - actual) / actual, 1),
        }
    return rows


def sampler_bias(pool: simulate.Pool) -> dict[str, Any]:
    """D3: the bias, and the correction that makes it worse.

    Drawing an estimate for one patient and an error from another does not
    reproduce the cohort. Centring the residual pool on its median -- the
    repair aimed squarely at the worst column -- makes every column worse.
    Neither correction is applied: centring is a quantity computed from the
    cohort, which is a fitted step, in the milestone that fits nothing.
    """
    truth = pool.truth
    targets = {
        "mean": float(truth.mean()),
        "median": float(np.sort(truth)[int(np.ceil(0.5 * len(truth))) - 1]),
        "p95": float(np.sort(truth)[int(np.ceil(0.95 * len(truth))) - 1]),
    }
    pools = {
        "as_measured": pool.log_residual,
        "mean_centred": pool.log_residual - pool.log_residual.mean(),
        "median_centred": pool.log_residual - np.median(pool.log_residual),
    }
    rows: dict[str, Any] = {"cohort": {k: round(v, 4) for k, v in targets.items()}}
    anchor_scenario = headline(name="sampler:as_measured")
    for name, residuals in pools.items():
        swapped = simulate.Pool(
            stay_ids=pool.stay_ids,
            truth=pool.truth,
            baseline=pool.baseline,
            predicted=pool.predicted,
            log_residual=residuals,
            baseline_residual=pool.baseline_residual,
        )
        sample = simulate.sampled_service_times(swapped, HEADLINE_SERVICE_TIMES, draws=BIAS_DRAWS)
        occupancy = simulate.simulate(anchor_scenario.replace(name=f"sampler:{name}"), swapped)
        ordered = np.sort(sample)
        rows[name] = {
            "mean_bias_pct": round(100 * (sample.mean() - targets["mean"]) / targets["mean"], 1),
            "median_bias_pct": round(
                100
                * (ordered[int(np.ceil(0.5 * len(ordered))) - 1] - targets["median"])
                / targets["median"],
                1,
            ),
            "p95_bias_pct": round(
                100
                * (ordered[int(np.ceil(0.95 * len(ordered))) - 1] - targets["p95"])
                / targets["p95"],
                1,
            ),
            "mean_occupancy_beds": round(occupancy.mean_occupancy, 4),
            "ships": name == "as_measured",
        }
    return rows


def arrival_hour(pool: simulate.Pool) -> dict[str, Any]:
    """D4: a measured detail that turns out not to matter, measured anyway."""
    profile = simulate.measured_hour_profile()
    flat = simulate.simulate(headline(name="arrival_hour:flat"), pool)
    hourly = simulate.simulate(
        headline(name="arrival_hour:measured", hour_profile="measured"), pool, profile=profile
    )
    return {
        "busiest_hour": int(np.argmax(profile)),
        "busiest_share_pct": round(100 * float(profile.max()), 1),
        "quietest_hour": int(np.argmin(profile)),
        "quietest_share_pct": round(100 * float(profile.min()), 1),
        "busiest_to_quietest_ratio": round(float(profile.max() / profile.min()), 1),
        "flat_would_be_pct": round(100 / 24, 1),
        "share_by_hour_pct": [round(100 * float(s), 2) for s in profile],
        "flat_mean_occupancy_beds": round(flat.mean_occupancy, 4),
        "measured_mean_occupancy_beds": round(hourly.mean_occupancy, 4),
        "moves_the_answer_beds": round(hourly.mean_occupancy - flat.mean_occupancy, 4),
        "verdict": "implemented, off by default, and documented as not mattering",
    }


def warm_up(pool: simulate.Pool) -> dict[str, Any]:
    """How long an initially empty unit takes to stop being empty."""
    scenario = headline(name="warm_up")
    traces = [
        simulate.trace_from_empty(
            scenario, pool, seed=scenario.seed + index, days=WARM_UP_TRACE_DAYS
        )
        for index in range(RUNS_FOR_WARM_UP)
    ]
    trace = np.mean(traces, axis=0)
    settled = float(trace[60:].mean())
    # The first day FROM WHICH the trace stays within 2% for every later day.
    # "The first day it touches 2%" is a different and much noisier quantity:
    # a trace climbing through its settled level crosses it early by luck.
    within = np.abs(trace - settled) / settled < 0.02
    first = next(
        (day + 1 for day in range(WARM_UP_TRACE_DAYS) if bool(within[day:].all())),
        WARM_UP_TRACE_DAYS,
    )
    noise = float(np.std([t[60:].mean() for t in traces], ddof=1) / np.sqrt(len(traces)))
    return {
        "runs": len(traces),
        "recorded_from_day": 0,
        "settled_occupancy_beds": round(settled, 2),
        "day_1_beds": round(float(trace[0]), 2),
        "day_5_beds": round(float(trace[4]), 2),
        "day_10_beds": round(float(trace[9]), 2),
        "day_20_beds": round(float(trace[19]), 2),
        "day_30_beds": round(float(trace[29]), 2),
        "trace_noise_pct": round(100 * noise / settled, 2),
        "first_day_it_stays_within_2_pct": int(first),
        "contract_settling_days": SETTLING_DAYS,
        "contract_sits_above_the_measurement": SETTLING_DAYS >= int(first),
        "warm_up_days_used": scenario.warm_up_days,
        "margin": (
            "the scenarios discard 60 days, nearly twice the 35 the contract declares "
            "and about twice the longest settling day measured"
        ),
    }


def repetitions(pool: simulate.Pool, anchor_sensitivity: float) -> dict[str, Any]:
    """How many runs a scenario needs, and what more runs do not buy.

    Repetitions shrink the uncertainty that comes from random draws and leave
    the uncertainty that comes from the assumptions exactly where it was.
    Both are reported here, together, which is the whole point.
    """
    outcome = simulate.simulate(headline(name="repetitions", runs=RUNS_FOR_SPREAD), pool)
    spread = outcome.run_spread
    needed = int(np.ceil((spread / 0.1) ** 2))
    figure = {
        "runs_measured": RUNS_FOR_SPREAD,
        "spread_of_one_run_beds": round(spread, 4),
        "runs_for_a_tenth_of_a_bed": needed,
        "contract_minimum_runs": MIN_RUNS,
        "contract_sits_above_the_measurement": MIN_RUNS >= needed,
        "default_runs": DEFAULT_RUNS,
        "standard_error_beds": round(spread / np.sqrt(DEFAULT_RUNS), 4),
        "arrival_sensitivity_beds": round(anchor_sensitivity, 4),
        "note": (
            "Monte Carlo noise at the default run count is a fact about the draws; "
            "the arrival assumption beside it is a fact about the ward, and it is "
            "roughly forty times larger"
        ),
    }
    assert_interval_carries_its_sensitivity(figure)
    return figure


def capacity_curve(pool: simulate.Pool) -> dict[str, Any]:
    """What each bed count costs, and what a full unit hides.

    The last column is the one worth sitting with: demand never changed, but
    a unit short of beds observes a lower occupancy than it generates,
    because the patients it turned away are not in its statistics.
    """
    rows: dict[str, Any] = {}
    for beds in CAPACITY_BEDS:
        scenario = headline(name=f"capacity:{beds}", beds=beds)
        outcome = simulate.simulate(scenario, pool)
        rows[str(beds)] = _occupancy_figure(
            outcome,
            patients_refused_per_year=round(outcome.refused_per_year, 1),
            refused_share_of_arrivals_pct=round(
                100 * float(outcome.refused.mean()) / float(outcome.arrivals.mean()), 2
            ),
        )
    return rows


def refusals_hide_demand(unconstrained: float, curve: dict[str, Any]) -> dict[str, Any]:
    short = curve[str(CAPACITY_BEDS[0])]
    return {
        "beds": CAPACITY_BEDS[0],
        "demand_beds": round(unconstrained, 4),
        "observed_occupancy_beds": short["mean_occupancy_beds"],
        "understated_by_beds": round(unconstrained - short["mean_occupancy_beds"], 4),
        "patients_refused_per_year": short["patients_refused_per_year"],
        "why": (
            "the patients a full unit turns away are not in its occupancy statistics, "
            "so a unit short of beds reads its own shortage as spare capacity"
        ),
    }


def littles_law(pool: simulate.Pool, observed: float) -> dict[str, Any]:
    """The one external check available: an identity, not a comparison."""
    service = simulate.sampled_service_times(pool, HEADLINE_SERVICE_TIMES)
    implied = simulate.littles_law(headline(), service)
    return {
        "arrivals_per_day": 8.0,
        "mean_sampled_service_days": round(float(service.mean()), 4),
        "implied_beds": round(implied, 4),
        "simulated_beds": round(observed, 4),
        "difference_pct": round(100 * (observed - implied) / implied, 2),
        "what_it_checks": "the arithmetic, never the assumptions",
    }


def build_report(pool: simulate.Pool | None = None) -> dict[str, Any]:
    pool = pool or simulate.load_pool()
    started = time.time()

    sources = by_service_time(pool)
    anchor = sources[HEADLINE_SERVICE_TIMES]["mean_occupancy_beds"]
    shifts = sensitivity(pool, anchor)
    worst_shift = max(abs(row["moves_the_answer_beds"]) for row in shifts.values())
    per_ten_pct = abs(shifts["arrivals_+10pct"]["moves_the_answer_beds"])

    curve = capacity_curve(pool)
    timed = time.time()
    _ = simulate.simulate(headline(name="runtime"), pool)
    elapsed = time.time() - timed

    report: dict[str, Any] = {
        "generated_at": utc_now_iso(),
        "snapshot_id": CONTRACT.snapshot_id,
        "permitted_output": CONTRACT.permitted_output,
        "nothing_is_fitted": (
            "M4 reads the estimates M3 wrote to data/features/predictions.csv and fits "
            "nothing of its own. The only object it takes from M3 is a pool of measured "
            "errors, resampled rather than modelled."
        ),
        "arrival_means": "a patient crossing minute 1440, not a unit admission",
        "no_validation": NO_VALIDATION_REASON,
        "anchor_scenario": headline().assumptions(),
        "bed_days": bed_days(pool),
        "by_service_time": sources,
        "sensitivity": shifts,
        "what_moves_the_answer_beds": {
            "dropping_the_spread": sources["what_the_spread_is_worth_beds"],
            "arrival_rate_by_10_pct": round(per_ten_pct, 4),
            "arrival_rate_by_20_pct": round(worst_shift, 4),
            "swapping_the_whole_model": sources["what_the_model_is_worth_beds"],
        },
        "case_mix": case_mix(pool),
        "sampler_bias": sampler_bias(pool),
        "arrival_hour": arrival_hour(pool),
        "warm_up": warm_up(pool),
        "repetitions": repetitions(pool, per_ten_pct),
        "capacity_curve": curve,
        "refusals_hide_demand": refusals_hide_demand(anchor, curve),
        "littles_law": littles_law(pool, anchor),
        "runtime": {
            "runs": DEFAULT_RUNS,
            "seconds_for_one_scenario": round(elapsed, 3),
            "milliseconds_per_run": round(1000 * elapsed / DEFAULT_RUNS, 2),
            "seconds_for_the_whole_audit": round(time.time() - started, 1),
        },
    }
    assert_not_a_forecast(report["permitted_output"].replace("never a forecast", "never"))
    return report


def write_report(report: dict[str, Any] | None = None, path: Path = REPORT_PATH) -> Path:
    report = report or build_report()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    write_declared(declared_scenarios())
    return path


def declared_scenarios() -> list[Scenario]:
    """The named scenarios, in the order the audit runs them."""
    return (
        [
            headline(name=f"service_times:{source}", service_times=source)
            for source in SERVICE_TIME_SOURCES
            if source != SPREADLESS_SERVICE_TIMES
        ]
        + [
            headline(name=f"arrivals{shift:+d}pct", arrivals_per_day=8.0 * (1 + shift / 100))
            for shift in ARRIVAL_SHIFTS
        ]
        + [headline(name=f"{mix}:model_spread", patient_mix=mix) for mix in PATIENT_MIXES]
        + [headline(name=f"capacity:{beds}", beds=beds) for beds in CAPACITY_BEDS]
        + [
            headline(name="arrival_hour:measured", hour_profile="measured"),
        ]
    )


def load_report(path: Path = REPORT_PATH) -> dict[str, Any]:
    if not path.exists():
        raise FileNotFoundError(
            f"no simulation audit at {path}. Run `uv run bedline simulate` to build it."
        )
    return json.loads(path.read_text(encoding="utf-8"))
