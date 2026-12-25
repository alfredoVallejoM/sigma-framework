"""Append-only engineering review records required by docs/rust/ACCEPTANCE.md."""

import fcntl
import hashlib
import json
import os

FIELDS = {"seq", "previous_sha256", "event_id", "ticket", "candidate", "author",
          "role", "action", "defect_id", "severity", "evidence", "reason"}


def canonical(event):
    return json.dumps(event, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def validate(raw, previous_git=b""):
    if not raw.startswith(previous_git):
        raise ValueError("Review history differs from the previous Git revision")
    if raw and not raw.endswith(b"\n"):
        raise ValueError("Incomplete review event; preserve it before recovery")
    previous, seen, events = "0" * 64, set(), []
    for sequence, line in enumerate(raw.decode("utf-8").splitlines(), 1):
        event = json.loads(line)
        if (not isinstance(event, dict) or set(event) != FIELDS
                or type(event["seq"]) is not int or event["seq"] != sequence
                or event["previous_sha256"] != previous
                or not isinstance(event["event_id"], str) or not event["event_id"]
                or event["event_id"] in seen or canonical(event) != line):
            raise ValueError(f"Invalid review event {sequence}")
        seen.add(event["event_id"])
        events.append(event)
        previous = hashlib.sha256(line.encode("utf-8")).hexdigest()
    return events, previous


def append(path, event):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a+b") as output:
        fcntl.flock(output, fcntl.LOCK_EX)
        output.seek(0)
        events, previous = validate(output.read())
        value = dict(event, seq=len(events) + 1, previous_sha256=previous)
        line = (canonical(value) + "\n").encode("utf-8")
        output.seek(0)
        validate(output.read() + line)
        output.write(line)
        output.flush()
        os.fsync(output.fileno())
    return value
