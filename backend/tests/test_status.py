import pytest

from app.core.status import CandidateStatus as S
from app.core.status import TransitionError, check_transition


def test_happy_path():
    chain = [S.DISCOVERED, S.ANALYZED, S.EVIDENCE_READY, S.REVIEWED, S.SUBMITTED, S.PENDING]
    for a, b in zip(chain, chain[1:], strict=False):
        check_transition(a, b)
    check_transition(S.PENDING, S.ACCEPTED, committee_confirmation=True)


@pytest.mark.parametrize("src", [S.REVIEWED, S.SUBMITTED, S.PENDING])
def test_accepted_needs_committee_confirmation(src):
    with pytest.raises(TransitionError):
        check_transition(src, S.ACCEPTED)


def test_cannot_skip_review():
    with pytest.raises(TransitionError):
        check_transition(S.EVIDENCE_READY, S.SUBMITTED)
    with pytest.raises(TransitionError):
        check_transition(S.DISCOVERED, S.ACCEPTED, committee_confirmation=True)


def test_terminal_states():
    for t in (S.ACCEPTED, S.REJECTED):
        for target in S:
            with pytest.raises(TransitionError):
                check_transition(t, target, committee_confirmation=True)
