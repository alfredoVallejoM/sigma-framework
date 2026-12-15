"""User-authorized temporal policy for the immutable, already-started paper study."""

from __future__ import annotations

import argparse
import ast
import hashlib
import inspect
import json
import os
import signal
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

SOURCE = Path("/tmp/sigma-paper-automatic-work")
DATA = Path("/tmp/sigma-paper-data")
RUNTIME = Path("/tmp/sigma-recovery-runtime-20261214")
POLICY_PATH = RUNTIME / "unlimited-execution-authorization.json"
MIRRORS = [
    Path("/var/tmp/sigma-framework-resume-20261214/paper-automatic-campaign"),
    Path("/home/alfred/Documentos/python/sigma-framework-r15-local-data/paper-automatic-campaign"),
]
sys.path.insert(0, str(SOURCE))
from experiments import automatic, performance, resources, runner  # noqa: E402
from experiments.seeds import canonical_json  # noqa: E402

FrozenLedger = resources.BudgetLedger
POLICY = {}
POLICY_HASH = ""


def load_policy():
    policy = json.loads(POLICY_PATH.read_bytes())
    assert policy["authority"] == "user"
    assert policy["wall_time_limit"] is None and policy["cpu_time_limit"] is None
    assert policy["controller_sha256"] == hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
    assert (
        policy["source_hash"]
        == hashlib.sha256(canonical_json(runner.source_manifest())).hexdigest()
    )
    assert policy["plan_hash"] == runner.FROZEN_PLAN_HASH
    return policy


class UnlimitedLedger(FrozenLedger):
    def _reason(self, state, phase, *, margin):
        recorded = state.get("unlimited_execution_policy", {})
        if (
            recorded.get("sha256") != POLICY_HASH
            or hashlib.sha256(canonical_json(recorded.get("receipt"))).hexdigest() != POLICY_HASH
        ):
            raise resources.BudgetBlocked("unlimited execution requires the recorded user policy")
        original = self.limits
        self.limits = {
            **original,
            "wall_ns": float("inf"),
            "total_cpu_ns": float("inf"),
            "phase_cpu_ns": dict.fromkeys(original["phase_cpu_ns"], float("inf")),
        }
        try:
            return super()._reason(state, phase, margin=margin)
        finally:
            self.limits = original


def unlimited_performance_driver():
    """Change only the four administrative CPU/wall comparisons in the frozen driver."""
    tree = ast.parse(inspect.getsource(performance.run_block))

    class RemoveTemporalCeilings(ast.NodeTransformer):
        count = 0

        def visit_Compare(self, node):
            right_names = {
                n.id for part in node.comparators for n in ast.walk(part) if isinstance(n, ast.Name)
            }
            if any(isinstance(op, (ast.Gt, ast.GtE)) for op in node.ops) and right_names & {
                "timeout_seconds",
                "cpu_limit_ns",
            }:
                self.count += 1
                return ast.copy_location(ast.Constant(False), node)
            return self.generic_visit(node)

    transform = RemoveTemporalCeilings()
    tree = transform.visit(tree)
    assert transform.count == 4, "frozen performance driver changed; review required"
    ast.fix_missing_locations(tree)
    namespace = dict(performance.__dict__)
    exec(
        compile(tree, str(SOURCE / "experiments/performance.py") + ":user-temporal-policy", "exec"),
        namespace,
    )
    return namespace["run_block"]


def worker(arguments):
    performance.run_block = unlimited_performance_driver()
    sys.argv = ["experiments.runner", *arguments]
    code = runner.main(arguments)
    if code:
        return code
    if arguments[0] == "_report":
        output = Path(arguments[arguments.index("--output") + 1])
        path = output / "runner-report.json"
        result = json.loads(path.read_bytes())
        provenance = result.setdefault("resource_provenance", {})
        provenance["historical_limits"] = provenance.get("effective_limits")
        provenance["effective_limits"] = {
            **provenance.get("effective_limits", {}),
            "wall_ns": None,
            "total_cpu_ns": None,
            "phase_cpu_ns": dict.fromkeys(resources.PHASE_MINUTES, None),
        }
        provenance["unlimited_execution_policy"] = {"sha256": POLICY_HASH, "receipt": POLICY}
        provenance["original_plan_resource_pass_claimed"] = False
        runner.atomic_write(path, canonical_json(result))
        runner.atomic_write(output / "execution-policy.json", canonical_json(POLICY))
    return 0


def launch_worker(command, **kwargs):
    expected = (sys.executable, "-m", "experiments.runner")
    if tuple(command[:3]) != expected or command[3] not in ("_worker", "_report"):
        raise resources.BudgetBlocked("unexpected scientific worker command")
    actual = [command[0], "-u", "-B", str(Path(__file__).resolve()), "--worker", *command[3:]]
    ledger = UnlimitedLedger(DATA, runner.load_plan())
    with ledger._locked() as state:
        active = [
            a
            for a in state["attempts"]
            if a["status"] == "active" and a["owner"]["pid"] == os.getpid()
        ]
        if len(active) != 1 or active[0]["command"] != list(command):
            raise resources.BudgetBlocked(
                "worker lease differs from its canonical scientific command"
            )
        active[0]["actual_command"] = actual
        active[0]["effective_resource_policy_sha256"] = POLICY_HASH
    return subprocess.Popen(actual, **kwargs)


def apply_policy():
    ledger = FrozenLedger(DATA, runner.load_plan())
    with ledger._locked() as state:
        assert state["started_wall_ns"] == POLICY["original_started_wall_ns"]
        if any(a["status"] == "active" for a in state["attempts"]):
            raise resources.BudgetBlocked("another resource lease is active")
        previous = state.get("unlimited_execution_policy")
        if previous is not None and previous["sha256"] != POLICY_HASH:
            raise resources.BudgetBlocked("a different unlimited policy is already recorded")
        blocked = state.get("blocked_reason")
        allowed = {"total CPU limit/stop margin", "absolute wall limit/stop margin"}
        allowed.update(
            f"CPU limit reached for {phase}; all dispatch blocked"
            for phase in resources.PHASE_MINUTES
        )
        allowed.update(f"CPU limit/stop margin for {phase}" for phase in resources.PHASE_MINUTES)
        if blocked and blocked not in allowed:
            raise resources.BudgetBlocked("non-temporal resource block requires review: " + blocked)
        if previous is None:
            state["unlimited_execution_policy"] = {
                "sha256": POLICY_HASH,
                "receipt": POLICY,
                "previous_blocked_reason": blocked,
            }
        state["effective_resource_policy"] = {
            "wall_ns": None,
            "total_cpu_ns": None,
            "phase_cpu_ns": dict.fromkeys(resources.PHASE_MINUTES, None),
            "max_workers": state["limits"]["max_workers"],
            "retained_bytes": state["limits"]["retained_bytes"],
            "scratch_bytes": state["limits"]["scratch_bytes"],
        }
        state["blocked_reason"] = None
    resources.BudgetLedger = UnlimitedLedger
    automatic.BudgetLedger = UnlimitedLedger
    resources.subprocess = SimpleNamespace(Popen=launch_worker, STDOUT=subprocess.STDOUT)
    automatic._save(DATA / "unlimited-execution-policy.json", canonical_json(POLICY))


def run():
    args = argparse.Namespace(
        workspace=DATA,
        runtime=RUNTIME,
        mirror=MIRRORS,
        authorization=RUNTIME / "automatic-campaign-user-authorization.json",
        owned_backup_pid=20728,
        owned_backup_boot="1a054a48-ac95-4757-a409-eb0682a45ed8",
        owned_backup_startticks="2711970",
    )
    automatic._check_mirrors(MIRRORS)
    with automatic._exclusive(DATA):
        runner._load_readiness(DATA)
        pilot = runner._active_manifest(DATA, "pilot")
        runner._validated_projection(DATA, pilot)
        manifest = runner._active_manifest(DATA, "confirmatory")
        _records, coverage = runner.audit_records(manifest)
        assert not coverage["invalid"] and not coverage["extra"]
        assert manifest["manifest_hash"] == POLICY["confirmatory_manifest_hash"]
        history = "unlimited-" + POLICY_HASH
        for path in [
            RUNTIME / "automatic-campaign-progress.json",
            *[m / "automatic-campaign-progress.json" for m in MIRRORS],
        ]:
            if path.exists():
                automatic._save(
                    path.parent / "execution-history" / history / path.name, path.read_bytes()
                )
        apply_policy()
        campaign = automatic._Campaign(args)
        cuts = [
            int(p.name.split("-", 1)[0])
            for m in MIRRORS
            for p in (m / "checkpoints").glob("*")
            if p.name.split("-", 1)[0].isdigit()
        ]
        campaign.cut = max(cuts, default=0)
        campaign.state.update(
            source_hash=POLICY["source_hash"],
            pilot_manifest_hash=pilot["manifest_hash"],
            authorization_sha256=POLICY["previous_authorization_sha256"],
            unlimited_execution_policy_sha256=POLICY_HASH,
            time_limits=None,
            resumed_confirmatory_observed=coverage["observed"],
        )
        try:
            campaign.progress("custody-before-resume")
            campaign.pause_backup()
            campaign.preserve("unlimited-resume")
            batch = 0
            while True:
                batch += 1
                campaign.progress("acquiring", batch=batch)
                result = runner._acquire(DATA, 256)
                campaign.progress("acquiring", batch=batch, last_result=result)
                campaign.preserve("unlimited-batch-" + str(batch))
                if result["status"] == "completed":
                    campaign.resume_backup()
                    UnlimitedLedger(DATA, runner.load_plan()).checkpoint("report")
                    campaign.progress("completed")
                    return 0
                if result["status"] != "incomplete" or result.get("dispatched", 0) == 0:
                    raise RuntimeError("no scientific progress; automatic retry forbidden")
        except BaseException as exc:
            campaign.progress("stopped", reason=str(exc), error_class=type(exc).__name__)
            campaign.resume_backup()
            try:
                campaign.preserve("unlimited-terminal")
            except BaseException as preservation_error:
                campaign.progress("stopped", preservation_error=str(preservation_error))
            return 2
        finally:
            campaign.resume_backup()


def main():
    global POLICY, POLICY_HASH
    POLICY = load_policy()
    POLICY_HASH = hashlib.sha256(canonical_json(POLICY)).hexdigest()
    if sys.argv[1:2] == ["--worker"]:
        return worker(sys.argv[2:])
    signal.signal(
        signal.SIGTERM,
        lambda signum, frame: (_ for _ in ()).throw(KeyboardInterrupt(f"signal {signum}")),
    )
    return run()


if __name__ == "__main__":
    raise SystemExit(main())
