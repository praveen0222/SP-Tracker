"""Sessions (HttpOnly cookie + CSRF), lockout, revocation, Microsoft sign-in callback, view-only documents
with Word/Excel, and per-person notifier reports."""
from __future__ import annotations

import io
import zipfile
from datetime import timedelta

import pytest

from app.api.v1.auth import login_limiter
from app.core import security
from app.core.timeutil import now_utc
from app.models import User, UserSession
from tests.conftest import _login

PW = "ChangeMe!123"


def _raw_login(client, email, password=PW):
    login_limiter.hits.clear()
    r = client.post("/api/v1/auth/login", json={"email": email, "password": password})
    client.cookies.clear()
    return r


# ------------------------------------------------------------------ sessions
def test_login_sets_httponly_strict_cookie_and_returns_no_token(client):
    r = _raw_login(client, "viewer@example.com")
    assert r.status_code == 200
    sc = r.headers["set-cookie"].lower()
    assert "httponly" in sc and "samesite=strict" in sc and "path=/" in sc and "max-age" not in sc
    body = r.json()
    assert "access_token" not in body and len(body["csrf_token"]) == 64 and "password_hash" not in str(body)


def test_public_config_reveals_no_ids(client):
    cfg = client.get("/api/v1/auth/config").json()
    assert set(cfg) == {"mode", "app_name", "timezone", "ai_enabled", "email_enabled"}


def test_no_cookie_or_bearer_or_tampered_cookie_is_rejected(client, viewer):
    client.cookies.clear()
    assert client.get("/api/v1/me").status_code == 401
    good = viewer["Cookie"].split("=", 1)[1]
    forged = security.encode_session("made-up-session-id", 1, now_utc() + timedelta(hours=1))
    assert client.get("/api/v1/me", headers={"Authorization": f"Bearer {good}"}).status_code == 401
    assert client.get("/api/v1/me", headers={"Cookie": f"spt_session={good[:-3]}abc"}).status_code == 401
    assert client.get("/api/v1/me", headers={"Cookie": f"spt_session={forged}"}).status_code == 401


def test_changes_need_the_csrf_token(client, recruiter):
    no_csrf = {"Cookie": recruiter["Cookie"]}
    body = {"theme": "dark"}
    assert client.patch("/api/v1/me/preferences", headers=no_csrf, json=body).status_code == 403
    assert client.patch("/api/v1/me/preferences", headers={**no_csrf, "X-CSRF-Token": "0" * 64}, json=body).status_code == 403
    assert client.patch("/api/v1/me/preferences", headers=recruiter, json=body).status_code == 200
    assert client.get("/api/v1/me", headers=no_csrf).status_code == 200  # reads don't need it


def test_logout_revokes_the_session(client):
    h = _login(client, "finance@example.com")
    assert client.get("/api/v1/me", headers=h).status_code == 200
    out = client.post("/api/v1/auth/logout", headers=h)
    assert out.status_code == 200 and "spt_session=" in out.headers["set-cookie"]
    assert client.get("/api/v1/me", headers=h).status_code == 401


def test_idle_session_expires(client, db):
    h = _login(client, "finance@example.com")
    sid = security.decode_session(h["Cookie"].split("=", 1)[1])["sid"]
    row = db.query(UserSession).filter_by(sid_hash=security.sid_hash(sid)).one()
    row.last_seen_at = now_utc() - timedelta(hours=3)
    db.commit()
    assert client.get("/api/v1/me", headers=h).status_code == 401


def test_deactivating_or_changing_role_signs_the_user_out(client, admin, db):
    h = _login(client, "director@example.com")
    u = db.query(User).filter_by(email="director@example.com").one()
    body = {"email": u.email, "name": u.name, "role": "viewer", "is_active": True, "director_id": u.director_id}
    assert client.put(f"/api/v1/admin/users/{u.id}", headers=admin, json=body).status_code == 200
    assert client.get("/api/v1/me", headers=h).status_code == 401
    client.put(f"/api/v1/admin/users/{u.id}", headers=admin, json={**body, "role": "director"})


def test_lockout_after_repeated_wrong_passwords(client, db):
    u = User(email="lockme@example.com", name="Lock Me", role="viewer", is_active=True, preferences={},
             password_hash=security.hash_password(PW))
    db.add(u)
    db.commit()
    for _ in range(5):
        assert _raw_login(client, u.email, "wrong-password").status_code == 401
    r = _raw_login(client, u.email, PW)
    assert r.status_code == 423 and "locked" in r.json()["detail"]
    db.refresh(u)
    u.locked_until = now_utc() - timedelta(seconds=1)
    db.commit()
    assert _raw_login(client, u.email, PW).status_code == 200


def test_unknown_user_and_wrong_password_look_the_same(client):
    a = _raw_login(client, "nobody@example.com", "x")
    b = _raw_login(client, "viewer@example.com", "x")
    assert a.status_code == b.status_code == 401 and a.json() == b.json()


def test_ip_rate_limit(client):
    login_limiter.hits.clear()
    codes = [client.post("/api/v1/auth/login", json={"email": "nobody@example.com", "password": "x"}).status_code
             for _ in range(11)]
    login_limiter.hits.clear()
    assert codes[-1] == 429


# ------------------------------------------------------------------ Microsoft sign-in (server-side code flow)
@pytest.fixture()
def entra(monkeypatch):
    from app.core.config import get_settings

    s = get_settings()
    monkeypatch.setattr(s, "auth_mode", "entra")
    monkeypatch.setattr(s, "entra_tenant_id", "tenant-guid")
    monkeypatch.setattr(s, "entra_client_id", "client-guid")
    monkeypatch.setattr(s, "entra_client_secret", "secret")
    return s


def test_microsoft_start_redirects_with_pkce_and_state_cookie(client, entra):
    r = client.get("/api/v1/auth/microsoft/start?next=//evil.example/x", follow_redirects=False)
    assert r.status_code == 303
    loc = r.headers["location"]
    assert loc.startswith("https://login.microsoftonline.com/tenant-guid/oauth2/v2.0/authorize?")
    assert "code_challenge_method=S256" in loc and "nonce=" in loc and "client_secret" not in loc
    sc = r.headers["set-cookie"].lower()
    assert "spt_oidc=" in sc and "httponly" in sc and "samesite=lax" in sc
    saved = security.jwt.decode(r.cookies["spt_oidc"], entra.jwt_secret, algorithms=["HS256"], issuer="sp-tracker-oidc")
    assert saved["next"] == "/"  # open redirect refused
    client.cookies.clear()


def test_microsoft_callback_signs_in_invited_user_and_refuses_others(client, entra, monkeypatch, db):
    claims = {"oid": "oid-viewer-1", "preferred_username": "viewer@example.com", "nonce": "n"}
    monkeypatch.setattr(security, "finish_entra_login", lambda code, state, cookie: (claims, "/placements"))
    r = client.get("/api/v1/auth/microsoft/callback?code=abc&state=s", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/placements"
    cookie = r.cookies.get("spt_session")
    client.cookies.clear()
    assert client.get("/api/v1/me", headers={"Cookie": f"spt_session={cookie}"}).json()["email"] == "viewer@example.com"
    # someone else claiming the same e-mail with a different Microsoft account is refused (oid already bound)
    claims.update(oid="oid-attacker")
    r = client.get("/api/v1/auth/microsoft/callback?code=abc&state=s", follow_redirects=False)
    assert r.headers["location"] == "/?login_error=no_access"
    claims.update(oid="oid-x", preferred_username="stranger@example.com")
    r = client.get("/api/v1/auth/microsoft/callback?code=abc&state=s", follow_redirects=False)
    assert r.headers["location"] == "/?login_error=no_access"
    client.cookies.clear()
    u = db.query(User).filter_by(email="viewer@example.com").one()
    u.entra_oid = None
    db.commit()


def test_microsoft_callback_rejects_bad_state(client, entra):
    r = client.get("/api/v1/auth/microsoft/callback?code=abc&state=wrong", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/?login_error=verify"


def test_production_refuses_weak_settings():
    from app.core.config import Settings

    s = Settings(environment="prod", auth_mode="entra", db_engine="azuresql", storage_backend="azure_blob",
                 celery_always_eager=False, entra_tenant_id="t", entra_client_id="c", entra_client_secret="",
                 jwt_secret="short", app_base_url="http://x")
    with pytest.raises(RuntimeError) as e:
        s.check_production()
    assert "ENTRA_CLIENT_SECRET" in str(e.value) and "JWT_SECRET" in str(e.value) and "https" in str(e.value)


# ------------------------------------------------------------------ documents: Word / Excel, view only
def _docx(text: str = "BLS Provider certificate, expires 01/31/2027") -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        z.writestr("[Content_Types].xml", '<?xml version="1.0"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
                   '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
                   '<Default Extension="xml" ContentType="application/xml"/><Override PartName="/word/document.xml" '
                   'ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/></Types>')
        z.writestr("_rels/.rels", '<?xml version="1.0"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                   '<Relationship Id="rId1" '
                   'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" '
                   'Target="word/document.xml"/></Relationships>')
        z.writestr("word/document.xml", '<?xml version="1.0"?><w:document xmlns:w="http://schemas.openxmlformats.org/'
                   f'wordprocessingml/2006/main"><w:body><w:p><w:r><w:t>{text}</w:t></w:r></w:p>'
                   '<w:p><w:r><w:t>&lt;script&gt;alert(1)&lt;/script&gt;</w:t></w:r></w:p></w:body></w:document>')
    return out.getvalue()


def _xlsx() -> bytes:
    import openpyxl

    wb = openpyxl.Workbook()
    wb.active.title = "Credentials"
    wb.active.append(["Credential", "Expires"])
    wb.active.append(["CRCST", "2027-03-01"])
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


def _upload(client, h, tid, name, data, ctype="application/octet-stream"):
    return client.post(f"/api/v1/technicians/{tid}/documents", headers=h, files={"file": (name, data, ctype)},
                       data={"extract": "false"})


@pytest.fixture()
def no_converter(monkeypatch):
    from app.services import preview

    monkeypatch.setattr(preview, "converter", lambda: None)
    preview._pdf_for.cache_clear()


def test_word_and_excel_upload_and_view_only(client, recruiter, no_converter):
    tid = client.get("/api/v1/technicians?limit=1", headers=recruiter).json()["items"][0]["id"]
    d = _upload(client, recruiter, tid, "bls.docx", _docx())
    assert d.status_code == 201, d.text
    assert d.json()["content_type"].endswith("wordprocessingml.document")
    v = client.get(f"/api/v1/documents/{d.json()['id']}/view", headers=recruiter).json()
    assert v["kind"] == "html" and "BLS Provider" in v["html"] and "<script" not in v["html"]
    assert "recruiter%40example.com" in v["html"]  # watermark (URL-encoded inside the SVG background)
    x = _upload(client, recruiter, tid, "creds.xlsx", _xlsx())
    assert x.status_code == 201, x.text
    v = client.get(f"/api/v1/documents/{x.json()['id']}/view", headers=recruiter).json()
    assert v["kind"] == "html" and "CRCST" in v["html"] and "Credentials" in v["html"]


def test_dangerous_office_files_are_refused(client, recruiter):
    tid = client.get("/api/v1/technicians?limit=1", headers=recruiter).json()["items"][0]["id"]
    macro = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(_docx())) as src, zipfile.ZipFile(macro, "w") as z:
        for i in src.infolist():
            z.writestr(i, src.read(i))
        z.writestr("word/vbaProject.bin", b"\x00" * 64)
    r = _upload(client, recruiter, tid, "cert.docx", macro.getvalue())
    assert r.status_code == 415 and "Macro" in r.json()["message"]
    pptx = io.BytesIO()
    with zipfile.ZipFile(pptx, "w") as z:
        z.writestr("[Content_Types].xml", "<Types/>")
        z.writestr("ppt/presentation.xml", "<p/>")
    assert _upload(client, recruiter, tid, "deck.docx", pptx.getvalue()).status_code == 415
    bomb = io.BytesIO()
    with zipfile.ZipFile(bomb, "w", compression=zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", "<Types/>")
        z.writestr("word/document.xml", b"0" * (160 * 1024 * 1024))
    assert _upload(client, recruiter, tid, "big.docx", bomb.getvalue()).status_code == 415
    assert _upload(client, recruiter, tid, "x.exe.pdf", b"MZ\x90\x00").status_code == 415


def test_viewer_role_can_view_but_not_upload(client, viewer, recruiter, no_converter):
    tid = client.get("/api/v1/technicians?limit=1", headers=recruiter).json()["items"][0]["id"]
    did = _upload(client, recruiter, tid, "c.docx", _docx()).json()["id"]
    assert client.get(f"/api/v1/documents/{did}/view", headers=viewer).status_code == 200
    assert _upload(client, viewer, tid, "c.docx", _docx()).status_code == 403


# ------------------------------------------------------------------ notifier: each person gets only their items
def test_director_report_holds_only_their_placements(db):
    from app.models import Director, Placement
    from app.services import notifier

    d = db.query(Director).join(Placement, Placement.director_id == Director.id).filter(Placement.status == "On Site").first()
    ctx = notifier.build_report(db, notifier.Scope("director", d.id, d.name))
    rows = [r for lvl in ctx["expiring"].values() for r in lvl] + ctx["past_end"]
    assert all(r["director"] == d.name for r in rows)
    full = notifier.build_report(db)
    all_rows = [r for lvl in full["expiring"].values() for r in lvl] + full["past_end"]
    assert len(rows) <= len(all_rows) and ctx["audience"] == d.name


def test_personal_reports_are_sent_separately(db, monkeypatch, client, admin):
    from app.core.config import get_settings
    from app.core.rbac import SYSTEM
    from app.domain.settings import get_setting, set_setting
    from app.models import Notification
    from app.services import notifier

    monkeypatch.setattr(get_settings(), "notifier_enabled", True)
    cfg = get_setting(db, "notifier")
    set_setting(db, "notifier", {**cfg, "send_combined": False, "send_to_directors": True})
    db.commit()
    st = client.get("/api/v1/admin/notifier", headers=admin).json()
    assert st["personal"] and st["recipients_resolved"] == []
    one = st["personal"][0]
    prev = client.get(f"/api/v1/admin/notifier/preview?kind=director&id={one['id']}", headers=admin)
    assert prev.status_code == 200 and "Your staffing report" in prev.text
    out = notifier.send_report(db, SYSTEM)
    notes = [db.get(Notification, i) for i in out["notification_ids"]]
    assert notes and all(n.related_type == "director" for n in notes)
    assert all(len(n.to.split(",")) <= 3 for n in notes)  # each to their own director, not everyone
    set_setting(db, "notifier", cfg)
    db.commit()
