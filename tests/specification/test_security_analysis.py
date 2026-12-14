import re
from pathlib import Path


def test_active_security_analysis_contains_all_ten_named_obligations() -> None:
    analysis = Path("specification/SECURITY-ANALYSIS.md").read_text(encoding="utf-8")
    numbers = re.findall(r"^## M(\d+)\.", analysis, re.MULTILINE)
    assert numbers == [str(number) for number in range(1, 11)]
