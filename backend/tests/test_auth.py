from sqlalchemy import select

from app.auth import service
from app.db.models import Role, User


def test_token_stored_hashed_and_shown_once(db):
    user, token = service.create_user(db, "alice", Role.REVIEWER)
    assert token.startswith("jr_")
    row = db.scalar(select(User).where(User.id == user.id))
    assert row.token_hash != token and token not in row.token_hash
    assert row.token_hash == service.hash_token(token)
    assert service.authenticate(db, token).id == user.id


def test_authenticate_rejects_garbage(db):
    service.create_user(db, "a", Role.ADMIN)
    for t in ("", "jr_nope", "x", "jr_" + "a" * 43):
        assert service.authenticate(db, t) is None


def test_rotate_invalidates_old_token(db):
    admin, _ = service.create_user(db, "root", Role.ADMIN)
    u, old = service.create_user(db, "bob", Role.SUBMITTER)
    new = service.rotate_token(db, u, admin)
    assert new != old
    assert service.authenticate(db, old) is None
    assert service.authenticate(db, new).id == u.id


def test_revoke(db):
    admin, _ = service.create_user(db, "root", Role.ADMIN)
    u, tok = service.create_user(db, "bob", Role.REVIEWER)
    service.revoke_user(db, u, admin)
    assert service.authenticate(db, tok) is None


def test_cannot_revoke_last_admin(db):
    admin, _ = service.create_user(db, "root", Role.ADMIN)
    import pytest

    with pytest.raises(service.AuthError):
        service.revoke_user(db, admin, admin)


def test_duplicate_name_rejected(db):
    import pytest

    service.create_user(db, "x", Role.ADMIN)
    with pytest.raises(service.AuthError):
        service.create_user(db, "x", Role.REVIEWER)


# ---- API: RBAC ----
def test_requires_token(client):
    assert client.get("/api/candidates").status_code == 401
    assert (
        client.get("/api/candidates", headers={"Authorization": "Bearer jr_bad"}).status_code == 401
    )


def test_rbac_matrix(client, tokens):
    a, r, s = tokens["admin"], tokens["reviewer"], tokens["submitter"]
    assert client.get("/api/users", headers=a).status_code == 200
    assert client.get("/api/users", headers=r).status_code == 403
    assert client.get("/api/users", headers=s).status_code == 403
    body = {"url": "example.com"}
    assert client.post("/api/candidates", json=body, headers=r).status_code == 200
    assert client.post("/api/candidates", json=body, headers=a).status_code == 200
    assert client.post("/api/candidates", json=body, headers=s).status_code == 403
    assert client.get("/api/jobs/stats", headers=r).status_code == 403
    assert client.get("/api/jobs/stats", headers=a).status_code == 200
    assert client.get("/api/candidates", headers=s).status_code == 200


def test_submitter_sees_only_approved(client, db, tokens):
    from app.db.models import Candidate

    client.post("/api/candidates", json={"url": "a.example.com"}, headers=tokens["reviewer"])
    assert client.get("/api/candidates", headers=tokens["submitter"]).json() == []
    c = db.scalar(select(Candidate))
    assert client.get(f"/api/candidates/{c.id}", headers=tokens["submitter"]).status_code == 404
    c.status = "REVIEWED"
    db.commit()
    assert len(client.get("/api/candidates", headers=tokens["submitter"]).json()) == 1


def test_admin_user_lifecycle_via_api(client, tokens):
    a = tokens["admin"]
    r = client.post("/api/users", json={"name": "carol", "role": "reviewer"}, headers=a)
    assert r.status_code == 201
    tok = r.json()["token"]
    uid = r.json()["id"]
    h = {"Authorization": f"Bearer {tok}"}
    assert client.get("/api/users/me", headers=h).json()["name"] == "carol"
    # token tidak muncul lagi di listing
    assert tok not in client.get("/api/users", headers=a).text
    new = client.post(f"/api/users/{uid}/rotate-token", headers=a).json()["token"]
    assert client.get("/api/users/me", headers=h).status_code == 401
    assert (
        client.get("/api/users/me", headers={"Authorization": f"Bearer {new}"}).status_code == 200
    )
    client.post(f"/api/users/{uid}/revoke", headers=a)
    assert (
        client.get("/api/users/me", headers={"Authorization": f"Bearer {new}"}).status_code == 401
    )
    assert (
        client.post("/api/users", json={"name": "carol", "role": "admin"}, headers=a).status_code
        == 409
    )


def test_audit_log_written(client, db, tokens):
    from app.db.models import AuditLog

    client.post("/api/users", json={"name": "dave", "role": "submitter"}, headers=tokens["admin"])
    actions = {x.action for x in db.scalars(select(AuditLog))}
    assert "user.create" in actions
