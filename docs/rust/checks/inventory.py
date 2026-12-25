"""Static inventory. Run with CPython 3.12 from an unmodified source snapshot."""
import ast
import hashlib
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parents[1]
ROOT = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else HERE.parents[1]
GROUPS = ("sigma", "reference", "experiments", "scripts", "tests", "operations")
OTHER = ("AGENTS.md", "README.md", "pyproject.toml", "docs/SIGMA-PAPER-PLAN.md",
         "docs/paper-unlimited-execution.md", "docs/paper-performance-adaptivity-protocol.md",
         "experiments/plan.json", "specification/SIGMA.md",
         "specification/test-vectors/conformance-v3-r12-5.json.gz.b64")
BY_TEST = {
    "0.1": "documentation_status paper_claims security_analysis engineering_sources library_gate "
           "paper_automatic paper_campaign paper_manifest paper_runner paper_seeds paper_statistics "
           "paper_figures paper_reduced paper_resources",
    "0.2": "paper_conformity",
    "1.1": "numeric_validation versioning",
    "1.2": "spec_encoding sigma_codecs codec_closure fuzz_codecs fuzz_atheris",
    "1.3": "primitives_transcript transcript_boundaries",
    "2.1": "types sources_binding parameters",
    "2.2": "layout framing history_feedback history_negative",
    "2.3": "trajectory trace_validation window_evaluation sigma_vectors sigma_reference",
    "2.4": "digest sigma_verify_bindings",
    "3.1": "file_snapshot io resource_policy",
    "3.3": "backends",
    "3.4": "instrumentation",
    "3.5": "sigma_api sigma_cli",
    "5.2": "paper_dependency paper_construction paper_adaptivity paper_windows",
    "5.4": "release_artifacts",
    "6.1": "paper_performance performance_ledger",
}
TEST = {"test_" + name: key for key, names in BY_TEST.items() for name in names.split()}
PHASES = {
    "0.1": "version",
    "1.1": "validation spec/ids spec/context suites/registry",
    "1.2": "spec/codec spec/encoding",
    "1.3": "crypto/primitives spec/transcript",
    "2.1": "binding/types binding/prepare binding/parameters",
    "2.2": "binding/history layout/types layout/history layout/schedule rounds/framing",
    "2.3": "rounds/trajectory rounds/evaluate",
    "2.4": "outputs/digest",
    "3.1": "sources/canonical sources/io rounds/control",
    "3.2": "sources/incremental",
    "3.3": "backends/branches",
    "3.4": "instrumentation",
    "3.5": "api cli",
}
MODULE = {name: key for key, names in PHASES.items() for name in names.split()}


def model():
    inputs = sorted([p for group in GROUPS for p in (ROOT / group).rglob("*.py")]
                    + [ROOT / path for path in OTHER])
    for p in inputs:
        path = p.relative_to(ROOT).as_posix()
        data = p.read_bytes()
        row = dict(path=path, sha256=hashlib.sha256(data).hexdigest())
        if p.suffix == ".py":
            tree = ast.parse(data, filename=path)
            imports = set()
            for node in ast.walk(tree):
                if isinstance(node, ast.ImportFrom) and (node.module or "").split(".")[0] == "sigma":
                    imports.update(f"{node.module}.{item.name}" for item in node.names)
                if isinstance(node, ast.Import):
                    imports.update(item.name for item in node.names if item.name.split(".")[0] == "sigma")
            if imports:
                row["imports_sigma"] = sorted(imports)
            if path.startswith("sigma/"):
                mod = path[6:-3]
                if p.stem == "__init__":
                    row.update(ticket="5.1", destination="bindings/python/" + path)
                else:
                    dest = {"cli": "crates/sigma-cli/src/main.rs", "validation": "crates/sigma-core/src/error.rs"}
                    row.update(ticket=MODULE[mod], destination=dest.get(mod, "crates/sigma-core/src/" + mod + ".rs"))
                decls = []
                for n in tree.body:
                    if isinstance(n, ast.ClassDef):
                        decls.append("class " + n.name)
                        for m in n.body:
                            if isinstance(m, ast.FunctionDef):
                                decls.append(f"{n.name}.{m.name}({ast.unparse(m.args)})")
                            if isinstance(m, ast.AnnAssign):
                                decls.append(f"{n.name}.{ast.unparse(m.target)}")
                    if isinstance(n, ast.FunctionDef):
                        decls.append(f"{n.name}({ast.unparse(n.args)})")
                    if isinstance(n, ast.Assign):
                        name = ast.unparse(n.targets[0])
                        if name == "__all__":
                            row["exports"] = ast.literal_eval(n.value)
                        elif name.isupper():
                            decls.append(name)
                row["definitions"] = decls
            if path.startswith("tests/"):
                row["ticket"] = TEST[p.stem]
                row["tests"] = sorted(n.name for n in ast.walk(tree)
                                      if isinstance(n, ast.FunctionDef) and n.name.startswith("test_"))
        yield row


if __name__ == "__main__":
    for obj in model():
        print(json.dumps(obj, sort_keys=True, ensure_ascii=False))
