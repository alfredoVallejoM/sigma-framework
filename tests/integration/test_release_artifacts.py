import hashlib
import json
import subprocess
import sys
import tarfile
from pathlib import Path

from scripts.release_artifacts import create_research_archive
from sigma.version import PACKAGE_VERSION


def test_release_artifacts_contain_auditable_hashes(tmp_path: Path) -> None:
    wheel = tmp_path / f"sigma_framework-{PACKAGE_VERSION}-py3-none-any.whl"
    source = tmp_path / f"sigma_framework-{PACKAGE_VERSION}.tar.gz"
    wheel.write_bytes(b"wheel")
    source.write_bytes(b"source")
    result = subprocess.run(
        [sys.executable, "scripts/release_artifacts.py", str(tmp_path)],
        check=False,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr

    checksums = (tmp_path / "SHA256SUMS").read_text(encoding="ascii")
    assert hashlib.sha256(b"wheel").hexdigest() in checksums
    assert hashlib.sha256(b"source").hexdigest() in checksums
    sbom = json.loads((tmp_path / "sigma-framework.cdx.json").read_text(encoding="utf-8"))
    assert sbom["bomFormat"] == "CycloneDX"
    assert sbom["metadata"]["component"]["version"] == PACKAGE_VERSION
    assert len(sbom["components"]) == 2
    properties = {item["name"]: item["value"] for item in sbom["metadata"]["properties"]}
    assert properties["sigma:context-wire-version"] == "3"
    assert properties["sigma:evidence-wire-version"] == "3"
    assert not any(
        "kdf" in name or "pow" in name or "signed-commitment" in name for name in properties
    )
    assert properties["sigma:active-suite-families"] == "Sigma-Wide,Sigma-Deep,Sigma-DeepVector"
    assert properties["sigma:suite-families"] == properties["sigma:active-suite-families"]
    assert properties["sigma:transitional-suite-families"] == ""
    assert len(properties["sigma:git-commit"]) == 40


def test_publishable_release_requires_clean_exact_tag(tmp_path: Path) -> None:
    (tmp_path / "sigma_framework-2.2.0a1.tar.gz").write_bytes(b"source")
    result = subprocess.run(
        [
            sys.executable,
            "scripts/release_artifacts.py",
            str(tmp_path),
            "--require-clean-tag",
        ],
        check=False,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 2
    assert "clean checkout at an exact tag" in result.stderr


def test_research_archive_is_reproducible_and_hashes_sources(tmp_path: Path) -> None:
    source = tmp_path / "source"
    (source / "experiments").mkdir(parents=True)
    (source / "experiments" / "runner.py").write_bytes(b"research\n")
    (source / "LICENSE").write_bytes(b"license\n")
    (source / "experiments" / "__pycache__").mkdir()
    (source / "experiments" / "__pycache__" / "ignored.pyc").write_bytes(b"cache")
    first = create_research_archive(tmp_path / "one", source=source)
    second = create_research_archive(tmp_path / "two", source=source)
    assert first.read_bytes() == second.read_bytes()
    with tarfile.open(first) as archive:
        names = archive.getnames()
        assert not any("__pycache__" in name for name in names)
        manifest_file = archive.extractfile(names[-1])
        assert manifest_file is not None
        manifest = json.load(manifest_file)
        assert manifest["experiments/runner.py"] == hashlib.sha256(b"research\n").hexdigest()
        assert all(m.mtime == 0 and m.uid == 0 and m.gid == 0 for m in archive.getmembers())
