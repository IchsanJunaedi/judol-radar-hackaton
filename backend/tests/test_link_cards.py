from datetime import UTC, datetime

from app.core.status import CandidateStatus
from app.db.models import Candidate, Role
from app.link_cards.service import LinkBoardGroup, build_link_board, parse_group_filter


def _cand(
    cid: int,
    host: str,
    *,
    status: str,
    url: str | None = None,
    needs_investigation: bool = False,
    risk: float | None = 10.0,
) -> Candidate:
    return Candidate(
        id=cid,
        host=host,
        registrable_domain=host,
        first_url=url or f"https://{host}/",
        status=status,
        risk_score=risk,
        needs_investigation=needs_investigation,
        version=1,
        created_at=datetime(2026, 6, 1, tzinfo=UTC),
    )


def test_parse_group_filter():
    assert parse_group_filter(None) is None
    assert parse_group_filter("") is None
    g = parse_group_filter("approved,rejected,bogus")
    assert g == {LinkBoardGroup.APPROVED, LinkBoardGroup.REJECTED}


def test_classify_and_chunk_in_board(db):
    rows = [
        _cand(1, "a.example", status=CandidateStatus.REVIEWED.value),
        _cand(2, "b.example", status=CandidateStatus.ANALYZED.value),
        _cand(3, "c.example", status=CandidateStatus.DISCOVERED.value),
        _cand(4, "d.example", status=CandidateStatus.REJECTED.value),
        _cand(
            5,
            "e.example",
            status=CandidateStatus.EVIDENCE_READY.value,
            needs_investigation=True,
        ),
    ]
    db.add_all(rows)
    db.commit()

    board = build_link_board(db)
    by_key = {g["key"]: g for g in board["groups"]}
    assert by_key["approved"]["total_links"] == 1
    assert by_key["analyzed"]["total_links"] == 1
    assert by_key["discovered"]["total_links"] == 1
    assert by_key["rejected"]["total_links"] == 1
    assert by_key["investigation"]["total_links"] == 1

    first = by_key["approved"]["cards"][0]
    assert first["link_count"] == 1
    assert "https://a.example/" in first["copy_text"]


def test_link_board_api_rbac_and_filter(client, db, tokens):
    db.add_all(
        [
            _cand(10, "rev.example", status=CandidateStatus.REVIEWED.value),
            _cand(11, "dis.example", status=CandidateStatus.DISCOVERED.value),
        ]
    )
    db.commit()

    res = client.get("/api/link-board", headers=tokens[Role.REVIEWER.value])
    assert res.status_code == 200
    body = res.json()
    assert body["config"]["card_size"] >= 1
    assert any(g["key"] == "approved" for g in body["groups"])

    res_f = client.get(
        "/api/link-board?groups=approved",
        headers=tokens[Role.REVIEWER.value],
    )
    assert res_f.status_code == 200
    assert len(res_f.json()["groups"]) == 1
    assert res_f.json()["groups"][0]["key"] == "approved"

    res_sub = client.get("/api/link-board", headers=tokens[Role.SUBMITTER.value])
    assert res_sub.status_code == 200
    # submitter tidak melihat DISCOVERED
    approved = next(g for g in res_sub.json()["groups"] if g["key"] == "approved")
    assert approved["total_links"] == 1

    res_admin = client.get("/api/link-board", headers=tokens[Role.ADMIN.value])
    assert res_admin.status_code == 200


def test_link_board_usage_syncs_across_requests(client, db, tokens):
    db.add(_cand(20, "sync.example", status=CandidateStatus.REVIEWED.value))
    db.commit()

    rev = tokens[Role.REVIEWER.value]
    put = client.put(
        "/api/link-board/usage",
        headers=rev,
        json={"candidate_id": 20, "used": True},
    )
    assert put.status_code == 200

    board = client.get("/api/link-board", headers=tokens[Role.SUBMITTER.value])
    assert board.status_code == 200
    assert 20 in board.json()["used_candidate_ids"]

    clear = client.post("/api/link-board/usage/reset", headers=rev)
    assert clear.status_code == 200
    assert clear.json()["cleared"] >= 1
    board2 = client.get("/api/link-board", headers=rev)
    assert 20 not in board2.json()["used_candidate_ids"]


def test_link_board_bulk_usage(client, db, tokens):
    db.add_all(
        [
            _cand(30, "b1.example", status=CandidateStatus.REVIEWED.value),
            _cand(31, "b2.example", status=CandidateStatus.REVIEWED.value),
        ]
    )
    db.commit()
    rev = tokens[Role.REVIEWER.value]
    bulk = client.put(
        "/api/link-board/usage/bulk",
        headers=rev,
        json={"candidate_ids": [30, 31], "used": True},
    )
    assert bulk.status_code == 200
    assert bulk.json()["updated"] == 2
    board = client.get("/api/link-board", headers=rev)
    used = set(board.json()["used_candidate_ids"])
    assert {30, 31} <= used
