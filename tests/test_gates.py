"""The six eligibility gates, and decision D8's cross-check.

The gates exist twice, once in sql/01_gates.sql and once in
src/bedline/gates.py. These tests assert the two agree gate by gate on the
real snapshot, and that each gate refuses the boundary values it is for.

The expected ladder is written out here as well as published in the plan. It
is a lock: if a data refresh moves any of these counts, this test fails and
the plan and README have to be updated deliberately rather than drifting.
"""

from __future__ import annotations

import unittest

from bedline import audit, snapshot
from bedline.gates import GATES, cohort, ladder, stays_with_in_window_lab
from tests.support import requires_snapshot, stay

#: id -> (remaining, removed_in_order, fails_alone). Plan 01, "The gate ladder".
EXPECTED_LADDER = {
    "G1": (2520, 0, 0),
    "G2": (2508, 12, 12),
    "G3": (1626, 882, 894),
    "G4": (1626, 0, 2),
    "G5": (1624, 2, 4),
    "G6": (1595, 29, 173),
}


class GatesRefuseBoundaryValues(unittest.TestCase):
    """Synthetic rows, so these run without the snapshot."""

    def setUp(self):
        self.labs = frozenset({"141168"})

    def _passes(self, gate_id: str, row: dict[str, str]) -> bool:
        gate = next(g for g in GATES if g.id == gate_id)
        return gate.passes(row, self.labs)

    def test_g2_refuses_a_zero_discharge_offset(self):
        self.assertFalse(self._passes("G2", stay(unitdischargeoffset="0")))
        self.assertTrue(self._passes("G2", stay(unitdischargeoffset="1")))

    def test_g2_refuses_a_blank_discharge_offset(self):
        self.assertFalse(self._passes("G2", stay(unitdischargeoffset="")))

    def test_g3_is_a_strict_inequality_at_the_prediction_minute(self):
        self.assertFalse(self._passes("G3", stay(unitdischargeoffset="1440")))
        self.assertTrue(self._passes("G3", stay(unitdischargeoffset="1441")))

    def test_g4_refuses_a_blank_discharge_status(self):
        self.assertFalse(self._passes("G4", stay(unitdischargestatus="")))
        self.assertFalse(self._passes("G4", stay(unitdischargestatus="   ")))
        self.assertTrue(self._passes("G4", stay(unitdischargestatus="Expired")))

    def test_g5_accepts_a_capped_age_and_refuses_a_blank_one(self):
        self.assertTrue(self._passes("G5", stay(age="> 89")))
        self.assertTrue(self._passes("G5", stay(age="64")))
        self.assertFalse(self._passes("G5", stay(age="")))

    def test_g6_needs_a_lab_inside_the_window(self):
        self.assertTrue(self._passes("G6", stay(patientunitstayid="141168")))
        self.assertFalse(self._passes("G6", stay(patientunitstayid="999999")))

    def test_a_pre_admission_lab_does_not_satisfy_g6(self):
        labs = stays_with_in_window_lab([{"patientunitstayid": "777", "labresultoffset": "-45"}])
        self.assertEqual(labs, frozenset())

    def test_a_post_window_lab_does_not_satisfy_g6(self):
        labs = stays_with_in_window_lab([{"patientunitstayid": "777", "labresultoffset": "2180"}])
        self.assertEqual(labs, frozenset())

    def test_a_lab_at_either_end_of_the_window_does_satisfy_g6(self):
        for offset in ("0", "1440"):
            labs = stays_with_in_window_lab(
                [{"patientunitstayid": "777", "labresultoffset": offset}]
            )
            self.assertEqual(labs, frozenset({"777"}), f"offset {offset}")


class LadderArithmetic(unittest.TestCase):
    def setUp(self):
        self.rows = [
            stay(patientunitstayid="1"),
            stay(patientunitstayid="2", unitdischargeoffset="0"),
            stay(patientunitstayid="3", unitdischargeoffset="600"),
            stay(patientunitstayid="4", unitdischargestatus=""),
            stay(patientunitstayid="5", age=""),
            stay(patientunitstayid="6"),
        ]
        self.labs = frozenset({"1", "2", "3", "4", "5"})  # stay 6 has no in-window lab

    def test_the_input_is_not_mutated(self):
        before = [dict(row) for row in self.rows]
        ladder(self.rows, self.labs)
        self.assertEqual(self.rows, before)

    def test_remaining_falls_by_removed_in_order(self):
        rungs = ladder(self.rows, self.labs)
        previous = len(self.rows)
        for rung in rungs:
            self.assertEqual(rung.remaining, previous - rung.removed_in_order, rung.id)
            previous = rung.remaining

    def test_a_gate_alone_can_only_catch_at_least_as_much_as_in_sequence(self):
        for rung in ladder(self.rows, self.labs):
            self.assertGreaterEqual(rung.fails_alone, rung.removed_in_order, rung.id)

    def test_a_gate_hidden_behind_an_earlier_one_shows_as_zero_in_sequence(self):
        # Stay 4 has a blank discharge status AND a 600-minute stay... no: it
        # has a full stay, so G4 catches it in sequence. Make it short as well.
        rows = [stay(patientunitstayid="7", unitdischargeoffset="600", unitdischargestatus="")]
        rungs = {rung.id: rung for rung in ladder(rows, frozenset({"7"}))}
        self.assertEqual(rungs["G3"].removed_in_order, 1)
        self.assertEqual(rungs["G4"].removed_in_order, 0)
        self.assertEqual(rungs["G4"].fails_alone, 1)

    def test_the_cohort_is_what_survives_every_gate(self):
        survivors = cohort(self.rows, self.labs)
        self.assertEqual([row["patientunitstayid"] for row in survivors], ["1"])


@requires_snapshot
class TheRealLadder(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        patients = list(snapshot.read_rows("patient"))
        labs = stays_with_in_window_lab(snapshot.read_rows("lab"))
        cls.rungs = {rung.id: rung for rung in ladder(patients, labs)}
        cls.report = audit.build_report()

    def test_the_published_ladder_reproduces(self):
        for gate_id, (remaining, removed, alone) in EXPECTED_LADDER.items():
            rung = self.rungs[gate_id]
            self.assertEqual(rung.remaining, remaining, f"{gate_id} remaining")
            self.assertEqual(rung.removed_in_order, removed, f"{gate_id} removed in order")
            self.assertEqual(rung.fails_alone, alone, f"{gate_id} fails alone")

    def test_sql_and_python_agree_gate_by_gate(self):
        # build_report() raises ContractError if they disagree; this asserts
        # the published numbers came through that check rather than around it.
        for row in self.report["gate_ladder"]:
            expected = EXPECTED_LADDER[row["id"]]
            self.assertEqual(
                (row["remaining"], row["removed_in_order"], row["fails_alone"]),
                expected,
                row["id"],
            )

    def test_g4_is_a_gate_hiding_behind_g3(self):
        # The finding the plan reports: reported only in sequence this gate
        # looks like a clean field, and alone it says two rows are incomplete.
        self.assertEqual(self.rungs["G4"].removed_in_order, 0)
        self.assertGreater(self.rungs["G4"].fails_alone, 0)

    def test_the_cohort_size_matches_the_last_rung(self):
        self.assertEqual(self.report["cohort"]["stays"], self.rungs["G6"].remaining)


if __name__ == "__main__":
    unittest.main()
