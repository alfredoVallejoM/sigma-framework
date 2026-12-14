"""Hash, inspect and verify canonical Sigma evidence."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from sigma.api import Context, Digest, Suite, hash_file, verify, verify_structure
from sigma.sources import StableFileSource
from sigma.spec.codec import MAX_RECORD_BODY_LENGTH

_SUITES = {"wide": Suite.WIDE, "deep": Suite.DEEP, "deep-vector": Suite.DEEP_VECTOR}
_NAMES = {Suite.WIDE: "Sigma-Wide", Suite.DEEP: "Sigma-Deep", Suite.DEEP_VECTOR: "Sigma-DeepVector"}


def _hex_bytes(value: str) -> bytes:
    try:
        return bytes.fromhex(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("expected hexadecimal bytes") from exc


def _context(args: argparse.Namespace) -> Context:
    return Context.for_suite(
        _SUITES[args.suite],
        salt=args.salt,
        challenge=args.challenge,
        application_context=args.application_context,
    )


def _read_digest(path: Path) -> Digest:
    # Bound evidence input even when a caller accidentally supplies a large file.
    with path.open("rb") as reader:
        data = reader.read(2 * (MAX_RECORD_BODY_LENGTH + 14) + 1)
    if len(data) > 2 * (MAX_RECORD_BODY_LENGTH + 14):
        raise ValueError("evidence file is too large")
    try:
        return Digest.from_bytes(data)
    except ValueError:
        return Digest.from_bytes(bytes.fromhex(data.decode("ascii")))


def _add_context(parser: argparse.ArgumentParser, *, required: bool) -> None:
    parser.add_argument("--suite", required=True, choices=tuple(_SUITES))
    for name in ("salt", "challenge", "application-context"):
        parser.add_argument(
            f"--{name}",
            required=required,
            default=b"",
            type=_hex_bytes,
            metavar="HEX",
            help="expected context bytes in hexadecimal (empty string means empty bytes)",
        )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    hashing = commands.add_parser("hash", help="hash a file")
    hashing.add_argument("file", type=Path)
    hashing.add_argument(
        "--output", "-o", type=Path, help="write binary evidence; otherwise print hex"
    )
    _add_context(hashing, required=False)
    inspection = commands.add_parser(
        "inspect", help="inspect evidence syntax; does not authenticate"
    )
    inspection.add_argument("evidence", type=Path)
    verification = commands.add_parser("verify", help="recompute with an explicit expected context")
    verification.add_argument("file", type=Path)
    verification.add_argument("evidence", type=Path)
    _add_context(verification, required=True)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        if args.command == "hash":
            digest = hash_file(args.file, _context(args))
            if args.output is None:
                print(digest.to_bytes().hex())
            else:
                # Do not silently overwrite an input, prior result or symlink target.
                with args.output.open("xb") as writer:
                    writer.write(digest.to_bytes())
            return 0
        digest = _read_digest(args.evidence)
        if args.command == "inspect":
            result = verify_structure(digest.to_bytes())
            print(
                json.dumps(
                    {
                        "suite": _NAMES[digest.context.suite_id],
                        "suite_id": f"0x{int(digest.context.suite_id):04x}",
                        "salt": digest.context.salt.hex(),
                        "challenge": digest.context.challenge.hex(),
                        "application_context": digest.context.application_context.hex(),
                        "state_bits": digest.context.state_size * 8,
                        "state_count": len(digest.window.states),
                        "structure_valid": result.structure_valid,
                        "message_binding_verified": result.message_binding_verified,
                    },
                    sort_keys=True,
                )
            )
            return 0
        context = _context(args)
        if digest.context != context:
            valid = False
        else:
            with StableFileSource(args.file) as source:
                valid = verify(source, digest, expected_context=context)
        print(json.dumps({"verified": valid}, sort_keys=True))
        return 0 if valid else 1
    except (OSError, ValueError, TypeError, UnicodeError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    raise SystemExit(main())
