import re
from pathlib import Path

import pytest

import sigma
from sigma import Suite
from sigma.spec.codec import RECORD_VERSION
from sigma.version import (
    ACTIVE_SUITE_FAMILIES,
    CONTEXT_WIRE_VERSION,
    DIGEST_WIRE_VERSION,
    EVIDENCE_WIRE_VERSION,
    PACKAGE_VERSION,
    SUPPORTED_SUITE_FAMILIES,
    TRANSITIONAL_SUITE_FAMILIES,
)


def test_package_metadata_has_one_source_value() -> None:
    pyproject = Path("pyproject.toml").read_text(encoding="utf-8")
    match = re.search(r'^version\s*=\s*"([^"]+)"\s*$', pyproject, re.MULTILINE)
    assert match is not None
    assert match.group(1) == PACKAGE_VERSION == sigma.__version__


def test_version_axes_match_actual_record_codec_and_canonical_suite_names() -> None:
    assert (
        CONTEXT_WIRE_VERSION == DIGEST_WIRE_VERSION == EVIDENCE_WIRE_VERSION == RECORD_VERSION == 3
    )
    assert ACTIVE_SUITE_FAMILIES == ("Sigma-Wide", "Sigma-Deep", "Sigma-DeepVector")
    assert SUPPORTED_SUITE_FAMILIES == ACTIVE_SUITE_FAMILIES
    assert TRANSITIONAL_SUITE_FAMILIES == ()
    assert {suite.value for suite in Suite} == {0x0321, 0x0323, 0x0324}


def test_withdrawn_suite_identifiers_are_not_runtime_members() -> None:
    for identifier in (0x0001, 0x0101, 0x0301, 0x0302, 0x0303, 0x0304):
        with pytest.raises(ValueError):
            Suite(identifier)
