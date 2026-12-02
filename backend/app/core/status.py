"""State machine kandidat. Aturan inti: ACCEPTED hanya dengan konfirmasi panitia."""

from enum import StrEnum


class CandidateStatus(StrEnum):
    DISCOVERED = "DISCOVERED"
    ANALYZED = "ANALYZED"
    EVIDENCE_READY = "EVIDENCE_READY"
    REVIEWED = "REVIEWED"  # approved internal oleh reviewer
    SUBMITTED = "SUBMITTED"
    PENDING = "PENDING"
    ACCEPTED = "ACCEPTED"  # hanya konfirmasi panitia
    REJECTED = "REJECTED"


S = CandidateStatus

_ALLOWED: dict[S, set[S]] = {
    S.DISCOVERED: {S.ANALYZED, S.REJECTED},
    S.ANALYZED: {S.EVIDENCE_READY, S.REVIEWED, S.REJECTED},
    S.EVIDENCE_READY: {S.REVIEWED, S.REJECTED},
    S.REVIEWED: {S.SUBMITTED, S.REJECTED},
    S.SUBMITTED: {S.PENDING, S.ACCEPTED, S.REJECTED},
    S.PENDING: {S.ACCEPTED, S.REJECTED},
    S.ACCEPTED: set(),
    S.REJECTED: set(),
}

# Transisi yang menyatakan hasil dari panitia.
COMMITTEE_ONLY_TARGETS = {S.ACCEPTED}


class TransitionError(ValueError):
    pass


def check_transition(current: S, target: S, *, committee_confirmation: bool = False) -> None:
    if target not in _ALLOWED[current]:
        raise TransitionError(f"illegal transition {current} -> {target}")
    if target in COMMITTEE_ONLY_TARGETS and not committee_confirmation:
        raise TransitionError(f"{target} requires committee confirmation")


# Status yang boleh dilihat Submitter (kandidat yang sudah disetujui internal).
SUBMITTER_VISIBLE = {S.REVIEWED, S.SUBMITTED, S.PENDING, S.ACCEPTED}
