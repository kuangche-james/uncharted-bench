"""The comparison in rocky/check.py must accept rounding and reject a real change."""

import importlib.util
from pathlib import Path

import pytest

spec = importlib.util.spec_from_file_location("rocky_check", Path(__file__).parent.parent / "rocky" / "check.py")
check = importlib.util.module_from_spec(spec)
spec.loader.exec_module(check)


@pytest.mark.parametrize("saved, new, expected", [
    ("x VALUED 0.12345678 PASS", "x VALUED 0.12345679 PASS", True),
    ("x VALUED -0.00000000 PASS", "x VALUED 0.00000000 PASS", True),
    ("x VALUED 0.12345678 PASS", "x VALUED 0.12345688 PASS", False),
    ("x VALUED 0.12345678 PASS", "x WITHHELD 0.12345678 PASS", False),
    ("Cases passed: 6 of 6", "Cases passed: 5 of 6", False),
    ("x VALUED 0.1", "x VALUED", False),
])
def test_same(saved, new, expected):
    assert check.same(saved, new) is expected
