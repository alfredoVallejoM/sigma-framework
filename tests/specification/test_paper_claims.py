import re
from pathlib import Path


def test_paper_contains_required_architecture_and_evaluation_sections() -> None:
    paper = Path("paper/manuscript.md").read_text(encoding="utf-8")
    assert paper.startswith("# Sigma: Input-Bound Multi-State Hashing with Historical Feedback")
    sections = re.findall(r"^## (\d+)\. (.+)$", paper, re.MULTILINE)
    assert sections == [
        (str(index), title)
        for index, title in enumerate(
            (
                "Introduction",
                "Related Work",
                "Sigma Architecture",
                "Algorithmic Constructions",
                "Mathematical Properties",
                "Experimental Methodology",
                "Structural Evaluation",
                "Computational Evaluation",
                "Discussion",
                "Conclusion",
            ),
            start=1,
        )
    ]
