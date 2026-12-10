"""Checks that the AI verifier rejects invented facts. Run: python tests/test_verify.py"""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "processing"))
from verify_ai import check_numbers, found  # noqa: E402

BIO = ("Tyler joined Freshworks as CFO in 2020. Before Freshworks, he spent nearly a decade as CFO of Zuora. "
       "He holds an MBA from Stanford University and is on the board of Hinge Health.")

assert found("Zuora", BIO) and found("stanford university", BIO) and found("Hinge  Health", BIO)
assert not found("Oracle", BIO), "invented employer must be rejected"
assert not found("Harvard University", BIO), "invented school must be rejected"
assert found("Queen’s University", "a B.A. from Queen's University"), "curly vs straight apostrophe"
assert check_numbers("Joined in 2020 as CFO", BIO) == []
assert check_numbers("Joined in 2019 and grew revenue 40%", BIO) == ["2019", "40"], "invented numbers must be flagged"
assert check_numbers("74,000+ customers", "74000+ customers served") == []
print("verify_ai tests passed")
