from __future__ import annotations

from datetime import timedelta

from app.core.timeutil import today


def test_health(client):
    assert client.get("/healthz").json() == {"ok": True}
    assert client.get("/readyz").status_code == 200


def test_auth_required(client):
    assert client.get("/api/v1/dashboard").status_code == 401


def test_bad_login(client):
    r = client.post("/api/v1/auth/login", json={"email": "admin@example.com", "password": "nope"})
    assert r.status_code == 401


def test_me_and_dashboard(client, admin):
    me = client.get("/api/v1/me", headers=admin).json()
    assert me["role"] == "admin" and "admin" in me["permissions"]
    d = client.get("/api/v1/dashboard", headers=admin).json()
    assert d["on_site"] > 0 and set(d["expiring"]) == {"critical", "urgent", "warning", "past_end"}


def test_lists_pages(client, admin):
    for path in ("/api/v1/technicians", "/api/v1/placements", "/api/v1/accounts", "/api/v1/requisitions",
                 "/api/v1/leads", "/api/v1/onboarding", "/api/v1/rdo", "/api/v1/alerts", "/api/v1/renewals",
                 "/api/v1/lists", "/api/v1/admin/users", "/api/v1/admin/jobs", "/api/v1/admin/audit",
                 "/api/v1/admin/ai-usage", "/api/v1/reports/activity", "/api/v1/reports/business",
                 "/api/v1/admin/notifier", "/api/v1/admin/settings/thresholds", "/api/v1/placements?severity=critical",
                 "/api/v1/placements?severity=past_end", "/api/v1/technicians?placement=unassigned"):
        r = client.get(path, headers=admin)
        assert r.status_code == 200, (path, r.text)


def test_detail_pages(client, admin):
    t = client.get("/api/v1/technicians?placement=placed&limit=1", headers=admin).json()["items"][0]
    assert client.get(f"/api/v1/technicians/{t['id']}", headers=admin).json()["credentials"]
    assert client.get(f"/api/v1/technicians/{t['id']}/activity", headers=admin).status_code == 200
    pid = t["current_placement"]["id"]
    assert client.get(f"/api/v1/placements/{pid}", headers=admin).json()["history"] is not None
    acc = client.get("/api/v1/accounts", headers=admin).json()["items"][0]
    assert "placements" in client.get(f"/api/v1/accounts/{acc['id']}", headers=admin).json()
    req = client.get("/api/v1/requisitions", headers=admin).json()["items"][0]
    assert "matches" in client.get(f"/api/v1/requisitions/{req['id']}/matches", headers=admin).json()


def test_rates_masked_for_recruiter(client, admin, recruiter):
    p = client.get("/api/v1/placements?limit=1", headers=admin).json()["items"][0]
    assert "pay_rate" in p
    p2 = client.get("/api/v1/placements?limit=1", headers=recruiter).json()["items"][0]
    assert "pay_rate" not in p2


def test_viewer_cannot_write(client, viewer):
    r = client.post("/api/v1/technicians", headers=viewer, json={"full_name": "Nope Person"})
    assert r.status_code == 403


def test_create_technician_with_account_link_via_api(client, recruiter):
    acc = client.get("/api/v1/accounts", headers=recruiter).json()["items"][1]
    body = {"full_name": "Api Linked Tech", "home_state": "il", "phone": "312 555 0199",
            "assignment": {"mode": "place", "account_id": acc["id"], "start_date": str(today() + timedelta(days=5)),
                           "end_date": str(today() + timedelta(days=95)), "days": ["Mon", "Tue", "Wed"]}}
    r = client.post("/api/v1/technicians", headers=recruiter, json=body)
    assert r.status_code == 201, r.text
    t = r.json()
    assert t["home_state"] == "IL" and t["current_placement"]["account"]["id"] == acc["id"]
    # second active placement for the same tech is refused with a friendly 409
    other = client.get("/api/v1/accounts", headers=recruiter).json()["items"][2]
    r2 = client.post("/api/v1/placements", headers=recruiter,
                     json={"technician_id": t["id"], "account_id": other["id"], "start_date": str(today())})
    assert r2.status_code == 409 and r2.json()["error"] == "technician_already_placed"


def test_validation_errors_are_friendly(client, recruiter):
    r = client.post("/api/v1/technicians", headers=recruiter, json={"full_name": "X Y", "home_state": "ZZ"})
    assert r.status_code == 422 and "2-letter" in r.json()["message"]


def test_upload_rejects_fake_pdf_and_accepts_real(client, recruiter):
    t = client.get("/api/v1/technicians?limit=1", headers=recruiter).json()["items"][0]
    bad = client.post(f"/api/v1/technicians/{t['id']}/documents", headers=recruiter,
                      files={"file": ("cert.pdf", b"MZ\x90\x00 not a pdf", "application/pdf")})
    assert bad.status_code == 415
    from tests.conftest import make_pdf

    pdf = make_pdf(2)
    ok = client.post(f"/api/v1/technicians/{t['id']}/documents", headers=recruiter,
                     files={"file": ("../../etc/cert.pdf", pdf, "application/pdf")}, data={"extract": "false"})
    assert ok.status_code == 201, ok.text
    doc = ok.json()
    assert "/" not in doc["filename"]
    # view-only: there is no download route; pages come back as watermarked images, never the file
    assert client.get(f"/api/v1/documents/{doc['id']}/download", headers=recruiter).status_code == 404
    v = client.get(f"/api/v1/documents/{doc['id']}/view", headers=recruiter).json()
    assert v["kind"] == "pages" and v["pages"] == 2
    pg = client.get(f"/api/v1/documents/{doc['id']}/view/pages/1", headers=recruiter)
    assert pg.status_code == 200 and pg.content.startswith(b"\x89PNG") and pdf not in pg.content
    assert "no-store" in pg.headers["cache-control"] and "attachment" not in pg.headers["content-disposition"]
    assert client.get(f"/api/v1/documents/{doc['id']}/view/pages/2", headers=recruiter).status_code == 404


def test_notifier_disabled_by_default(client, admin):
    st = client.get("/api/v1/admin/notifier", headers=admin).json()
    assert st["env"]["notifier_enabled"] is False and st["effective_auto_send"] is False
    r = client.post("/api/v1/admin/notifier/send-now", headers=admin)
    assert r.status_code == 409 and r.json()["error"] == "notifier_disabled"
    prev = client.get("/api/v1/admin/notifier/preview", headers=admin)
    assert prev.status_code == 200 and "<html" in prev.text.lower()


def test_notifier_config_roundtrip(client, admin):
    body = {"auto_send": True, "frequency": "weekly", "weekday": 1, "hour": 8, "recipients": ["ops@example.com"],
            "recipient_roles": ["admin", "director"], "sections": {"expiring": True, "past_end": True,
                                                                   "renewals": False, "onboarding": True,
                                                                   "credentials": True, "requisitions": False}}
    st = client.put("/api/v1/admin/notifier", headers=admin, json=body).json()
    assert st["config"]["frequency"] == "weekly"
    assert st["effective_auto_send"] is False  # env flags still off
    assert "ops@example.com" in st["recipients_resolved"]


def test_notifier_sends_when_enabled(db, monkeypatch):
    from app.core.config import get_settings
    from app.core.rbac import SYSTEM
    from app.models import Notification
    from app.services import notifier

    monkeypatch.setattr(get_settings(), "notifier_enabled", True)
    monkeypatch.setattr(get_settings(), "email_enabled", True)
    out = notifier.send_report(db, SYSTEM, trigger="manual")
    n = db.get(Notification, out["notification_ids"][0])
    db.refresh(n)
    assert n.status == "sent" and n.kind == "report"


def test_run_job_now(client, admin):
    r = client.post("/api/v1/admin/jobs/daily_maintenance/run", headers=admin)
    assert r.status_code == 200
    jobs = client.get("/api/v1/admin/jobs", headers=admin).json()
    assert jobs["recent"][0]["job"] == "daily_maintenance"


def test_security_headers(client):
    r = client.get("/healthz")
    assert r.headers["x-frame-options"] == "DENY" and r.headers["x-content-type-options"] == "nosniff"
