"""Sigma-Wide, Sigma-Deep and Sigma-DeepVector research implementations."""

from sigma.api import (
    Checkpoint,
    Context,
    Digest,
    Hasher,
    Suite,
    evaluate,
    hash_bytes,
    hash_file,
    hash_reader,
    verify,
    verify_structure,
)
from sigma.version import PACKAGE_VERSION

__version__ = PACKAGE_VERSION
__author__ = "Alfredo Vallejo Martín"

__all__ = [
    "Checkpoint",
    "Context",
    "Digest",
    "Hasher",
    "Suite",
    "evaluate",
    "hash_bytes",
    "hash_file",
    "hash_reader",
    "verify",
    "verify_structure",
]
