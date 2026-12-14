import re
from pathlib import Path

ACTIVE_DOCUMENTS = (
    Path("README.md"),
    Path("SECURITY.md"),
    Path("docs/SIGMA-PAPER-PLAN.md"),
    Path("docs/versioning.md"),
    Path("specification/SIGMA.md"),
    Path("specification/SECURITY-ANALYSIS.md"),
    Path("paper/manuscript.md"),
)


def test_active_authorities_and_public_suite_names_are_present() -> None:
    for path in ACTIVE_DOCUMENTS:
        assert path.is_file(), path
    plan = Path("docs/SIGMA-PAPER-PLAN.md").read_text(encoding="utf-8")
    for name in ("Sigma-Wide", "Sigma-Deep", "Sigma-DeepVector", "experiments/plan.json"):
        assert name in plan


def test_all_active_local_markdown_links_resolve() -> None:
    missing = []
    for document in ACTIVE_DOCUMENTS:
        text = document.read_text(encoding="utf-8")
        for raw_target in re.findall(r"\[[^\]]*\]\(([^)]+)\)", text):
            target = raw_target.strip("<>").split("#", 1)[0]
            if not target or "://" in target or target.startswith("mailto:"):
                continue
            if not (document.parent / target).resolve().exists():
                missing.append((str(document), target))
    assert not missing
