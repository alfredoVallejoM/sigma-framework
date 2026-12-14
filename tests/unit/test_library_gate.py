import zipfile
from pathlib import Path

import pytest

from scripts.check_paper_plan import validate
from scripts.validate_project import _check_wheel_contents


def test_wheel_gate_rejects_research_modules_and_path_escape(tmp_path: Path) -> None:
    wheel = tmp_path / "test.whl"
    for unwanted in ("experiments/runner.py", "reference/sigma_reference.py", "sigma/../secret"):
        with zipfile.ZipFile(wheel, "w") as archive:
            archive.writestr("sigma/api.py", "")
            archive.writestr("sigma/cli.py", "")
            archive.writestr(unwanted, "")
        with pytest.raises(ValueError):
            _check_wheel_contents(wheel)
    with zipfile.ZipFile(wheel, "w") as archive:
        for name in (
            "sigma/api.py",
            "sigma/cli.py",
            "sigma_framework-3.0.0a1.dist-info/METADATA",
            "sigma_framework-3.0.0a1.dist-info/licenses/LICENSE",
        ):
            archive.writestr(name, "")
    _check_wheel_contents(wheel)


def test_plan_arithmetic_does_not_authorize_acquisition() -> None:
    import json

    plan = json.loads(Path("experiments/plan.json").read_text())
    assert validate(plan)["execution_authorized"] is False
    plan["budgets"]["wall_minutes"] += 1
    with pytest.raises(ValueError, match="execution budget"):
        validate(plan)


def test_library_sdist_excludes_research_and_unsafe_entries(tmp_path: Path) -> None:
    import io
    import tarfile

    from scripts.validate_project import _check_sdist_contents

    target = tmp_path / "library.tar.gz"
    for unwanted in (None, "experiments/runner.py", "../secret", "reference/sigma_reference.py"):
        names = ["sigma-framework-1/PKG-INFO", "sigma-framework-1/sigma/api.py"]
        if unwanted is not None:
            names.append("sigma-framework-1/" + unwanted)
        with tarfile.open(target, "w:gz") as archive:
            for name in names:
                info = tarfile.TarInfo(name)
                archive.addfile(info, io.BytesIO())
        if unwanted is None:
            _check_sdist_contents(target)
        else:
            with pytest.raises(ValueError):
                _check_sdist_contents(target)
