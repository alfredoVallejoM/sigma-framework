import json

import pytest

from sigma import Context, Digest, Suite, hash_bytes
from sigma.cli import main

SUITES = (("wide", Suite.WIDE), ("deep", Suite.DEEP), ("deep-vector", Suite.DEEP_VECTOR))
EXPECTED = ["--salt", "00", "--challenge", "01", "--application-context", "02"]


@pytest.mark.parametrize("name,suite", SUITES)
def test_cli_hash_inspect_verify(tmp_path, capsys, name, suite) -> None:
    path = tmp_path / "message.bin"
    evidence = tmp_path / "evidence.bin"
    path.write_bytes(b"cli-message")
    args = ["--suite", name, *EXPECTED]
    assert main(["hash", str(path), *args, "--output", str(evidence)]) == 0
    digest = Digest.from_bytes(evidence.read_bytes())
    context = Context.for_suite(suite, salt=b"\0", challenge=b"\1", application_context=b"\2")
    assert digest == hash_bytes(path.read_bytes(), context)
    assert main(["inspect", str(evidence)]) == 0
    inspection = json.loads(capsys.readouterr().out)
    assert inspection["structure_valid"] is True
    assert inspection["message_binding_verified"] is False
    assert inspection["suite"] in {"Sigma-Wide", "Sigma-Deep", "Sigma-DeepVector"}
    assert main(["verify", str(path), str(evidence), *args]) == 0
    assert json.loads(capsys.readouterr().out) == {"verified": True}
    path.write_bytes(b"different-message")
    assert main(["verify", str(path), str(evidence), *args]) == 1
    assert json.loads(capsys.readouterr().out) == {"verified": False}
    assert main(["hash", str(path), *args]) == 0
    hexadecimal = capsys.readouterr().out
    text_evidence = tmp_path / "hexadecimal.txt"
    text_evidence.write_text(hexadecimal, encoding="ascii")
    assert main(["inspect", str(text_evidence)]) == 0
    assert json.loads(capsys.readouterr().out)["suite_id"] == f"0x{int(suite):04x}"


def test_cli_requires_explicit_expected_context_and_canonical_suite(tmp_path) -> None:
    for options in ([], ["--suite", "wide"], ["--suite", "reference-v2-2", *EXPECTED]):
        with pytest.raises(SystemExit) as exc:
            main(["verify", "absent-input", "absent-digest", *options])
        assert exc.value.code == 2
    for name in ("paranoid-deep-v2-2", "REFERENCE_IAP_HISTORY_V3", "audit"):
        with pytest.raises(SystemExit) as exc:
            main(["hash", "absent-input", "--suite", name])
        assert exc.value.code == 2


def test_cli_context_mismatch_does_not_read_message(tmp_path, capsys) -> None:
    evidence = tmp_path / "digest.bin"
    evidence.write_bytes(hash_bytes(b"message", Context.for_suite(Suite.WIDE)).to_bytes())
    assert main(["verify", "nonexistent-input", str(evidence), "--suite", "wide", *EXPECTED]) == 1
    assert json.loads(capsys.readouterr().out) == {"verified": False}


def test_cli_rejects_malformed_evidence_and_preserves_existing_output(tmp_path) -> None:
    path = tmp_path / "input"
    path.write_bytes(b"original")
    with pytest.raises(SystemExit) as exc:
        main(["hash", str(path), "--suite", "wide", "--output", str(path)])
    assert exc.value.code == 2
    assert path.read_bytes() == b"original"
    malformed = tmp_path / "bad-evidence"
    malformed.write_bytes(b"not evidence")
    with pytest.raises(SystemExit) as exc:
        main(["inspect", str(malformed)])
    assert exc.value.code == 2
