"""Shared helpers. Tests that need the snapshot skip clearly when it is absent.

Decision D9 keeps the data files out of the repository, so a fresh clone has
the code, the SQL, the manifest and the audit report but no rows until
`uv run bedline snapshot` has run. Tests that exercise the contract itself use
rows built in the test and always run.
"""

from __future__ import annotations

import unittest

from bedline import features, snapshot

SNAPSHOT_HINT = "snapshot not fetched; run `uv run bedline snapshot` to include this test"
FEATURES_HINT = "feature table not built; run `uv run bedline features` to include this test"


def requires_snapshot(test: object) -> object:
    return unittest.skipUnless(snapshot.is_present(), SNAPSHOT_HINT)(test)


def requires_features(test: object) -> object:
    """M3 reads the built feature table, which D9 keeps out of the repository.

    The folds and the predictions ARE committed, so a fresh clone can check the
    reported figures against the audit; it just cannot refit anything.
    """
    present = features.FEATURES_PATH.exists() and features.LABELS_PATH.exists()
    return unittest.skipUnless(present, FEATURES_HINT)(test)


def stay(**overrides: object) -> dict[str, str]:
    """A plausible patient row, with one field changed per test."""
    row = {
        "patientunitstayid": "141168",
        "uniquepid": "002-10406",
        "patienthealthsystemstayid": "128302",
        "hospitalid": "146",
        "unitdischargeoffset": "2880",
        "unitdischargestatus": "Alive",
        "hospitaldischargestatus": "Alive",
        "age": "64",
        "unitstaytype": "admit",
        "unittype": "Med-Surg ICU",
    }
    row.update({key: str(value) for key, value in overrides.items()})
    return row
