"""Smoke test: intent_knn's reference artifacts ship with the package and load without pickle.

Catches two regressions:
  1. the bundled intent_reference/ artifacts missing from the package
     (FileNotFoundError when intent_knn loads its reference data);
  2. a reference file that needs pickle to load (an object array), or a loader
     anywhere in traen that allows it.
"""

import ast
from pathlib import Path

import numpy as np
import pytest

from traen.transformers.intent_knn import REFERENCE_DIR, VALID_SPORTS, _read_reference

TRAEN_DIR = Path(__file__).resolve().parents[3] / "traen"


def test_intent_reference_artifacts_exist_on_disk():
    """The classifier reads reference data bundled inside the traen package
    (traen/transformers/intent_reference/). Those files must ship with the
    package (pyproject.toml's package-data)."""
    assert REFERENCE_DIR.is_dir(), f"missing artifact directory: {REFERENCE_DIR}"
    for sport in VALID_SPORTS:
        for name in (f"reference_{sport}.npz", f"norm_stats_{sport}.json"):
            assert (REFERENCE_DIR / name).is_file(), f"missing artifact: {name}"


@pytest.mark.parametrize("sport", VALID_SPORTS)
def test_each_reference_set_loads_without_pickle(sport: str):
    """End-to-end: the loader's read finds the file, and every member loads with pickle refused."""
    labels, features = _read_reference(sport)
    assert labels.dtype.kind == "U" and labels.shape == (features.shape[0],)
    assert features.dtype == np.float64 and features.shape[1] == 32 and features.shape[0] > 0
    with np.load(REFERENCE_DIR / f"reference_{sport}.npz", allow_pickle=False) as data:
        assert sorted(data.files) == ["features", "labels", "seed", "spec_json"]
        for member in data.files:
            assert data[member].dtype != object, member


def test_no_loader_in_traen_allows_pickle():
    """``np.load(..., allow_pickle=True)`` runs code from the file it reads; no loader may pass it."""
    offenders = []
    for path in sorted(TRAEN_DIR.rglob("*.py")):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Call):
                for kw in node.keywords:
                    if kw.arg == "allow_pickle" and not (
                        isinstance(kw.value, ast.Constant) and kw.value.value is False
                    ):
                        offenders.append(f"{path.relative_to(TRAEN_DIR.parent)}:{node.lineno}")
    assert not offenders, offenders
