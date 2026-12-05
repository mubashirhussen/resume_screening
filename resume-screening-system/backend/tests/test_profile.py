from uuid import uuid4

from fastapi.testclient import TestClient

from src.api.routes import auth as auth_routes
from src.api.routes import profile as profile_routes
from tests.conftest import create_verified_user_headers


def test_profile_crud_validation_security_and_privacy(client: TestClient, monkeypatch):
    # Unauthenticated profile access must fail with 401
    assert client.get("/api/profile").status_code == 401
    assert client.patch("/api/profile", json={"full_name": "Anon"}).status_code == 401
    assert client.get("/api/profile/export").status_code == 401
    assert client.request("DELETE", "/api/profile", json={"confirm_text": "DELETE"}).status_code == 401

    # Register & verify a user via cookie session (tests CSRF + session listing)
    sent_emails = []
    monkeypatch.setattr(auth_routes.email_service, "is_configured", lambda: True)
    monkeypatch.setattr(
        auth_routes.email_service,
        "send_verification_email",
        lambda to, name, url, exp: sent_emails.append({"to": to, "url": url}),
    )
    monkeypatch.setattr(profile_routes.email_service, "is_configured", lambda: True)
    monkeypatch.setattr(
        profile_routes.email_service,
        "send_verification_email",
        lambda to, name, url, exp: sent_emails.append({"to": to, "url": url}),
    )

    email = f"prof_{uuid4().hex[:8]}@nexushire.test"
    reg = client.post(
        "/api/auth/register",
        json={
            "full_name": "Jordan Lee",
            "email": email,
            "password": "StrongPass123!",
            "confirm_password": "StrongPass123!",
            "role": "applicant",
            "accepted_terms": True,
        },
    )
    assert reg.status_code == 201
    tok = sent_emails[0]["url"].split("token=")[1]
    assert client.post("/api/auth/verify-email", json={"token": tok}).status_code == 200

    # Create a second user session first, then login primary client so 2 sessions exist
    headers_other, _ = create_verified_user_headers(role="recruiter", email_prefix="other_rec")
    assert headers_other

    login = client.post(
        "/api/auth/login",
        json={"email": email, "password": "StrongPass123!", "remember_me": True},
    )
    assert login.status_code == 200
    csrf_tok = client.cookies.get("nexus_csrf")

    # Load profile
    prof = client.get("/api/profile")
    assert prof.status_code == 200
    data = prof.json()
    assert data["full_name"] == "Jordan Lee"
    assert data["email"] == email
    assert data["role"] == "applicant"
    assert data["email_verified"] is True
    assert "created_at" in data

    # Attempting to escalate role via PATCH /api/profile must be rejected (extra="forbid" -> 422)
    role_tamper = client.patch(
        "/api/profile",
        headers={"X-CSRF-Token": csrf_tok},
        json={"full_name": "Jordan Lee", "role": "recruiter"},
    )
    assert role_tamper.status_code == 422

    # Invalid optional phone rejected cleanly
    bad_phone = client.patch(
        "/api/profile",
        headers={"X-CSRF-Token": csrf_tok},
        json={"full_name": "Jordan Lee", "phone": "abc"},
    )
    assert bad_phone.status_code == 422

    # Valid profile update with optional professional details & preferences
    up = client.patch(
        "/api/profile",
        headers={"X-CSRF-Token": csrf_tok},
        json={
            "full_name": "Jordan M. Lee",
            "phone": "+1 555-0142",
            "job_title": "Backend Engineer",
            "company": "Acme AI",
            "department": "Platform",
            "designation": "Staff",
            "location": "Hyderabad",
            "bio": "Building reliable Python services.",
            "preferences": {
                "theme": "dark",
                "email_notifications": True,
                "application_updates": False,
                "security_alerts": True,
                "default_keyword_weight": 0.65,
            },
        },
    )
    assert up.status_code == 200
    up_json = up.json()
    assert up_json["full_name"] == "Jordan M. Lee"
    assert up_json["company"] == "Acme AI"
    assert up_json["preferences"]["theme"] == "dark"
    assert up_json["role"] == "applicant"

    # Avatar upload validates image signature & remove works
    bad_avatar = client.post(
        "/api/profile/avatar",
        headers={"X-CSRF-Token": csrf_tok},
        files={"file": ("not_img.txt", b"hello world", "text/plain")},
    )
    assert bad_avatar.status_code == 422

    # Valid minimal 1x1 PNG upload
    png_1x1 = (
        b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
        b"\x08\x06\x00\x00\x00\x1f\x15c4\x00\x00\x00\nIDATx\x9cc\x00\x01\x00"
        b"\x00\x05\x00\x01\r\n-\xb4\x00\x00\x00\x00IEND\xaeB`\x82"
    )
    good_avatar = client.post(
        "/api/profile/avatar",
        headers={"X-CSRF-Token": csrf_tok},
        files={"file": ("avatar.png", png_1x1, "image/png")},
    )
    assert good_avatar.status_code == 200
    assert good_avatar.json()["avatar_data"].startswith("data:image/png;base64,")
    assert client.delete("/api/profile/avatar", headers={"X-CSRF-Token": csrf_tok}).json()["avatar_data"] == ""

    # Changing email requires current_password re-auth & marks email_verified=False until re-verified
    new_email = f"new_{uuid4().hex[:8]}@nexushire.test"
    no_reauth = client.patch(
        "/api/profile",
        headers={"X-CSRF-Token": csrf_tok},
        json={"full_name": "Jordan M. Lee", "email": new_email},
    )
    assert no_reauth.status_code == 401

    email_chg = client.patch(
        "/api/profile",
        headers={"X-CSRF-Token": csrf_tok},
        json={"full_name": "Jordan M. Lee", "email": new_email, "current_password": "StrongPass123!"},
    )
    assert email_chg.status_code == 200
    assert email_chg.json()["email"] == new_email
    assert email_chg.json()["email_verified"] is False
    assert email_chg.json()["email_verification_sent"] is True

    # Verify new email using newly issued link
    new_tok = sent_emails[-1]["url"].split("token=")[1]
    assert client.post("/api/auth/verify-email", json={"token": new_tok}).status_code == 200
    assert client.get("/api/profile").json()["email_verified"] is True

    # Data export must expose ONLY personal profile data, never candidate resumes or screening sessions
    export_res = client.get("/api/profile/export")
    assert export_res.status_code == 200
    export_body = export_res.json()
    assert "account_profile" in export_body
    assert "ranked_candidates" not in export_body
    assert "screening_sessions" not in export_body

    # Revoke other sessions keeps current session valid
    revoke = client.post("/api/profile/sessions/revoke-others", headers={"X-CSRF-Token": csrf_tok})
    assert revoke.status_code == 200
    assert client.get("/api/profile").status_code == 200

    # Account deletion requires confirm_text == DELETE and password re-auth
    assert (
        client.request(
            "DELETE",
            "/api/profile",
            headers={"X-CSRF-Token": csrf_tok},
            json={"confirm_text": "DELETE", "current_password": "WrongPassword1!"},
        ).status_code
        == 401
    )
    del_ok = client.request(
        "DELETE",
        "/api/profile",
        headers={"X-CSRF-Token": csrf_tok},
        json={"confirm_text": "DELETE", "current_password": "StrongPass123!"},
    )
    assert del_ok.status_code == 200
    assert client.get("/api/profile").status_code == 401
