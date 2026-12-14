"""Synthetic P worker integration with the global supervisor, never acquisition."""

import json
import sys
from pathlib import Path

import pytest

from experiments import resources
from experiments.resources import BudgetLedger, Job

pytestmark = pytest.mark.skipif(sys.platform != "linux", reason="Linux process-group ledger")
ROOT = Path(__file__).parents[2]


def test_managed_performance_worker_remains_visible_to_ledger(tmp_path):
    script = tmp_path / "managed_fixture.py"
    script.write_text(f"""
import json,os,sys
from pathlib import Path
sys.path.insert(0, {str(ROOT)!r})
from experiments.performance import calibration_key,run_block
if __name__ == '__main__':
    job={{'battery':'P1','suite':'SHA-512','bytes':128}}
    frozen={{'frozen':True,'cells':{{calibration_key(job):{{'lot_iterations':1}}}}}}
    result=run_block(job,bytes(32),frozen,scratch=Path(os.environ['TMPDIR']),timeout_seconds=10,cpu_limit_ns=2_000_000_000,managed_process_group=True)
    Path(sys.argv[1]).write_text(json.dumps(result))
""")
    output = tmp_path / "managed_result.json"
    ledger = BudgetLedger(tmp_path, json.loads((ROOT / "experiments/plan.json").read_bytes()))
    result = ledger.run(
        Job(
            (sys.executable, "-B", str(script), str(output)),
            "pilot",
            output,
            tmp_path / "managed.log",
            cwd=ROOT,
        )
    )
    assert result["status"] == "completed", result
    record = json.loads(output.read_bytes())
    assert record["status"] == "completed"
    assert record["metrics"]["worker_pgid"] == result["pid"]
    assert record["metrics"]["worker_pid"] != result["pid"]
    assert result["charged_child_cpu_ns"] >= record["metrics"]["block_total_cpu_ns"]
    assert not [entry for entry in resources._group(result["pid"]) if entry["state"] != "Z"]
