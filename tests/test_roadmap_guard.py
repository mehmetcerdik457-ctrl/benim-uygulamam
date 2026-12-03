from pathlib import Path

import pytest
from scripts.roadmap_guard import validate


def sample():
    return '\n'.join(f'{n}. [ ] **YAPILACAK** — requirement {n}' for n in range(1, 101))


def test_exact_order():
    assert validate(sample()) == 100


@pytest.mark.parametrize('mutate', [
    lambda x: x.replace('100. [ ]', '101. [ ]'),
    lambda x: x.replace('100. [ ]', '99. [ ]'),
    lambda x: '\n'.join(x.splitlines()[::-1]),
    lambda x: '\n'.join(x.splitlines()[:-1]),
    lambda x: x.replace('1. [ ] **YAPILACAK**', '1. [x] **TAMAM**', 1),
    lambda x: x.replace('1. [ ] **YAPILACAK**', '1. [ ] **TAMAM**', 1),
    lambda x: x.replace('1. [ ] **YAPILACAK**', '1. [x] **YAPILACAK**', 1),
])
def test_reject_invalid_or_unaccepted(mutate):
    with pytest.raises(ValueError):
        validate(mutate(sample()))


def test_committed_checklist_strictly_has_100_unaccepted_items():
    root = Path(__file__).resolve().parents[1]
    content = (root / "docs/OMEGA_100_STEPS.md").read_text(encoding="utf-8")
    assert validate(content) == 100
