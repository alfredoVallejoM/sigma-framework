"""Engineering evidence binds the whole checked tree without executing it."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from experiments import runner
from scripts import validate_project


@pytest.fixture
def checked_tree(tmp_path, monkeypatch):
    canonical = (
        "sigma/core.py",
        "experiments/engine.py",
        "experiments/plan.json",
        "docs/norm.md",
        "requirements-paper.lock",
    )
    checked_python = (
        "sigma/__init__.py",
        "reference/reference.py",
        "experiments/__init__.py",
        "experiments/auxiliary.py",
        "tests/test_example.py",
        "scripts/active.py",
    )
    for name in (*canonical, *checked_python, "scripts/obsolete.py"):
        target = tmp_path / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(f"# inert source fixture: {name}\n")
    monkeypatch.setattr(runner, "ROOT", tmp_path)
    monkeypatch.setattr(validate_project, "PROJECT_ROOT", tmp_path)
    monkeypatch.setattr(validate_project, "ACTIVE_SCRIPTS", ("scripts/active.py",))
    monkeypatch.setattr(
        runner,
        "source_manifest",
        lambda: {name: runner.sha256_file(tmp_path / name) for name in canonical},
    )
    return tmp_path, set(canonical) | set(checked_python)


def _evidence(root: Path):
    engineering = {
        "passed": True,
        "fuzz_iterations_per_codec": 10000,
        "source_files": validate_project.engineering_sources(),
    }
    report, review = root / "engineering.json", root / "review.json"
    report.write_text(json.dumps(engineering))
    review.write_text(
        json.dumps({"S1": "passed", "S2": "passed", "source_files": runner.source_manifest()})
    )
    return engineering, report, review


def test_source_binding_covers_canonical_contract_and_all_checked_python(checked_tree):
    root, expected = checked_tree
    sources = validate_project.engineering_sources()
    assert set(sources) == expected
    assert sources == {name: runner.sha256_file(root / name) for name in sorted(expected)}
    assert "scripts/obsolete.py" not in sources
    _engineering, report, review = _evidence(root)
    result = runner._gate_sources(report, review)
    assert result["engineering_report_sha256"] == runner.sha256_file(report)
    assert result["independent_review_sha256"] == runner.sha256_file(review)


@pytest.mark.parametrize(
    "omitted",
    (
        "docs/norm.md",
        "experiments/engine.py",
        "experiments/auxiliary.py",
        "tests/test_example.py",
    ),
)
def test_partial_engineering_report_is_rejected_with_a_current_independent_review(
    checked_tree, omitted
):
    root, _expected = checked_tree
    engineering, report, review = _evidence(root)
    del engineering["source_files"][omitted]
    report.write_text(json.dumps(engineering))
    with pytest.raises(
        ValueError, match="engineering gate source binding is incomplete or changed"
    ):
        runner._gate_sources(report, review)


@pytest.mark.parametrize("changed", ("experiments/engine.py", "experiments/auxiliary.py"))
def test_changed_experimental_source_invalidates_engineering_even_after_new_review(
    checked_tree, changed
):
    root, _expected = checked_tree
    _engineering, report, review = _evidence(root)
    (root / changed).write_text("changed after the engineering gate\n")
    # A fresh separate S1/S2 review cannot repair an older engineering report.
    review.write_text(
        json.dumps({"S1": "passed", "S2": "passed", "source_files": runner.source_manifest()})
    )
    with pytest.raises(
        ValueError, match="engineering gate source binding is incomplete or changed"
    ):
        runner._gate_sources(report, review)
