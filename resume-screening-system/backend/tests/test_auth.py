from datetime import datetime, timedelta, timezone
from urllib.parse import parse_qs, urlparse
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from src.api.routes import auth as auth_routes
from src.config import settings
from src.core.security import hash_token
from src.main import app
from src.utils.validators import validate_job_data, validate_resume_data, validate_user_data
from tests.conftest import create_verified_user_headers


def test_root_serves_landing_page(client: TestClient):
    response = client.get("/", follow_redirects=False)
    assert response.status_code == 200
    html = response.text
    for expected in (
        "Nexus Hire",
        "Find the right candidates,",
        "Accurate Skill Normalization:",
        "Any-Format Batch Screening:",
        'href="/login"',
        'href="/register"',
        'href="/styles"',
        "Illustrative Sample Data",
        "Go to Dashboard",
        "/api/auth/me",
    ):
        assert expected in html

    for removed in (
        "Portfolio Project Architecture",
        "A clear view of every candidate.",
        'class="lp-footer-links"',
    ):
        assert removed not in html

    # Private screening endpoints remain protected without authentication
    assert client.get("/api/screening/sessions").status_code == 401


def test_validators():
    validate_resume_data(
        {
            "name": "Alice",
            "email": "alice@example.com",
            "phone": "1234567890",
            "skills": ["Python"],
            "experience": ["Senior"],
        }
    )
    validate_job_data({"title": "Python Dev", "description": "Build APIs", "requirements": ["Python"]})
    validate_user_data({"username": "recruiter", "password": "secret", "email": "hr@example.com"})

    with pytest.raises(ValueError):
        validate_user_data({"username": "recruiter", "password": "secret", "email": "invalid-email"})


def test_unconfigured_smtp_and_google_fail_honestly(client: TestClient, monkeypatch):
    monkeypatch.setattr(settings, "SMTP_HOST", "")
    monkeypatch.setattr(settings, "SMTP_FROM", "")
    monkeypatch.setattr(settings, "GOOGLE_CLIENT_ID", "")
    monkeypatch.setattr(settings, "GOOGLE_CLIENT_SECRET", "")

    cfg = client.get("/api/auth/config")
    assert cfg.status_code == 200
    assert cfg.json()["email_verification_configured"] is False
    assert cfg.json()["google_oauth_configured"] is False

    pending_email = f"pending_{uuid4().hex[:8]}@example.com"
    reg = client.post(
        "/api/auth/register/recruiter",
        json={
            "full_name": "Pending User",
            "email": pending_email,
            "password": "StrongPass123!",
            "confirm_password": "StrongPass123!",
            "accepted_terms": True,
        },
    )
    assert reg.status_code == 201
    assert reg.json()["user"]["role"] == "recruiter"
    assert reg.json()["access_token"]
    assert auth_routes.auth_store.get_user_by_email(pending_email) is not None

    assert client.post("/api/auth/forgot-password", json={"email": pending_email}).status_code == 503
    assert client.get("/api/auth/google/login", follow_redirects=False).status_code == 503


def test_registration_validation_and_role_restrictions(client: TestClient):
    # Admin self-assignment blocked
    bad_role = client.post(
        "/api/auth/register",
        json={
            "full_name": "Eve Admin",
            "email": "eve@example.com",
            "password": "StrongPass123!",
            "confirm_password": "StrongPass123!",
            "role": "admin",
            "accepted_terms": True,
        },
    )
    assert bad_role.status_code == 422

    # Weak password (missing multiple scenarios reports each violation)
    weak_pw = client.post(
        "/api/auth/register",
        json={
            "full_name": "Weak Pw",
            "email": "weak@example.com",
            "password": "abc",
            "confirm_password": "abc",
            "role": "recruiter",
            "accepted_terms": True,
        },
    )
    assert weak_pw.status_code == 422
    weak_detail = weak_pw.json()["detail"].lower()
    assert "8 characters" in weak_detail
    assert "uppercase" in weak_detail
    assert "number" in weak_detail
    assert "special character" in weak_detail

    # Missing special character only
    no_special = client.post(
        "/api/auth/register",
        json={
            "full_name": "No Special",
            "email": "nospecial@example.com",
            "password": "StrongPass123",
            "confirm_password": "StrongPass123",
            "role": "recruiter",
            "accepted_terms": True,
        },
    )
    assert no_special.status_code == 422
    assert "special character" in no_special.json()["detail"].lower()

    # Mismatched password
    mismatch = client.post(
        "/api/auth/register",
        json={
            "full_name": "Mismatch Pw",
            "email": "mismatch@example.com",
            "password": "StrongPass123!",
            "confirm_password": "OtherPass123!",
            "role": "recruiter",
            "accepted_terms": True,
        },
    )
    assert mismatch.status_code == 422

    # Missing terms acceptance
    no_terms = client.post(
        "/api/auth/register",
        json={
            "full_name": "No Terms",
            "email": "noterms@example.com",
            "password": "StrongPass123!",
            "confirm_password": "StrongPass123!",
            "role": "recruiter",
            "accepted_terms": False,
        },
    )
    assert no_terms.status_code == 422


def test_full_email_verification_login_csrf_logout_and_password_reset(client: TestClient, monkeypatch):
    sent_emails = []

    def _capture_email(to_email: str, full_name: str, url: str, expires_minutes: int):
        sent_emails.append({"to": to_email, "url": url})

    monkeypatch.setattr(auth_routes.email_service, "is_configured", lambda: True)
    monkeypatch.setattr(auth_routes.email_service, "send_verification_email", _capture_email)
    monkeypatch.setattr(auth_routes.email_service, "send_password_reset_email", _capture_email)

    email = f"verify_{uuid4().hex[:8]}@nexushire.test"
    reg = client.post(
        "/api/auth/register/recruiter",
        json={
            "full_name": "Alex Morgan",
            "email": email,
            "password": "StrongPass123!",
            "confirm_password": "StrongPass123!",
            "accepted_terms": True,
        },
    )
    assert reg.status_code == 201
    assert reg.json()["user"]["role"] == "recruiter"
    assert reg.json()["access_token"]
    assert len(sent_emails) == 1
    verify_token = parse_qs(urlparse(sent_emails[0]["url"]).query)["token"][0]

    # Duplicate email conflict returns 409 immediately without overwriting existing account or sending extra verification mail
    dup_first = client.post(
        "/api/auth/register/applicant",
        json={
            "full_name": "Alex Morgan Duplicate",
            "email": email,
            "password": "StrongPass123!",
            "confirm_password": "StrongPass123!",
            "accepted_terms": True,
        },
    )
    assert dup_first.status_code == 409
    assert len(sent_emails) == 1

    # Optional verification link still marks email_verified=True cleanly & stays single-use
    assert client.post("/api/auth/verify-email", json={"token": verify_token}).status_code == 200
    assert client.post("/api/auth/verify-email", json={"token": verify_token}).status_code == 400

    # Login with mismatched role is rejected with 403
    wrong_role_login = client.post(
        "/api/auth/login",
        json={"email": email, "password": "StrongPass123!", "role": "applicant"},
    )
    assert wrong_role_login.status_code == 403

    # Wrong password rejected
    assert client.post("/api/auth/login", json={"email": email, "password": "Wrong123!", "role": "recruiter"}).status_code == 401

    # Valid login sets HttpOnly cookies + CSRF cookie
    login_ok = client.post(
        "/api/auth/login",
        json={"email": email, "password": "StrongPass123!", "role": "recruiter", "remember_me": True},
    )
    assert login_ok.status_code == 200
    bearer_token = login_ok.json()["access_token"]
    assert "nexus_access" in client.cookies
    assert "nexus_refresh" in client.cookies
    csrf_tok = client.cookies.get("nexus_csrf")
    assert csrf_tok

    # Cookie-authenticated POST without X-CSRF-Token must fail with 403
    no_csrf = client.post("/api/auth/logout")
    assert no_csrf.status_code == 403

    # Cookie-authenticated POST with valid X-CSRF-Token succeeds and revokes session
    with_csrf = client.post("/api/auth/logout", headers={"X-CSRF-Token": csrf_tok})
    assert with_csrf.status_code == 200

    # Revoked session token must now be rejected
    assert client.get("/api/auth/me", headers={"Authorization": f"Bearer {bearer_token}"}).status_code == 401

    # Forgot password (generic response even for unknown emails)
    assert client.post("/api/auth/forgot-password", json={"email": "unknown@example.com"}).status_code == 200
    assert len(sent_emails) == 1  # no email sent for unknown account

    fp = client.post("/api/auth/forgot-password", json={"email": email})
    assert fp.status_code == 200
    assert len(sent_emails) == 2
    reset_token = parse_qs(urlparse(sent_emails[1]["url"]).query)["token"][0]

    # Expired token test
    user = auth_routes.auth_store.get_user_by_email(email)
    expired_raw = f"expired_token_{uuid4().hex}"
    auth_routes.auth_store.save_auth_token(
        hash_token(expired_raw),
        user["user_id"],
        "reset_password",
        (datetime.now(timezone.utc) - timedelta(minutes=1)).isoformat(),
    )
    assert (
        client.post(
            "/api/auth/reset-password",
            json={"token": expired_raw, "new_password": "NewPass123!", "confirm_password": "NewPass123!"},
        ).status_code
        == 400
    )
    assert client.post("/api/auth/forgot-password", json={"email": email}).status_code == 200
    reset_token = parse_qs(urlparse(sent_emails[2]["url"]).query)["token"][0]

    reset_ok = client.post(
        "/api/auth/reset-password",
        json={"token": reset_token, "new_password": "NewPass123!", "confirm_password": "NewPass123!"},
    )
    assert reset_ok.status_code == 200
    # Single-use reset token cannot be reused
    assert (
        client.post(
            "/api/auth/reset-password",
            json={"token": reset_token, "new_password": "NewPass456!", "confirm_password": "NewPass456!"},
        ).status_code
        == 400
    )

    assert client.post("/api/auth/login", json={"email": email, "password": "StrongPass123!", "role": "recruiter"}).status_code == 401
    re_login = client.post("/api/auth/login", json={"email": email, "password": "NewPass123!", "role": "recruiter"})
    assert re_login.status_code == 200
    re_csrf = client.cookies.get("nexus_csrf")
    prof_up = client.patch(
        "/api/auth/me",
        headers={"X-CSRF-Token": re_csrf},
        json={"full_name": "Alex M. Updated"},
    )
    assert prof_up.status_code == 200
    assert prof_up.json()["full_name"] == "Alex M. Updated"
    pw_chg = client.post(
        "/api/auth/change-password",
        headers={"X-CSRF-Token": re_csrf},
        json={
            "current_password": "NewPass123!",
            "new_password": "ChangedPass123!",
            "confirm_password": "ChangedPass123!",
        },
    )
    assert pw_chg.status_code == 200
    assert client.post("/api/auth/login", json={"email": email, "password": "ChangedPass123!", "role": "recruiter"}).status_code == 200


def test_google_oauth_flow_cancellation_and_token_validation(client: TestClient, monkeypatch):
    monkeypatch.setattr(settings, "GOOGLE_CLIENT_ID", "test-client-id.apps.googleusercontent.com")
    monkeypatch.setattr(settings, "GOOGLE_CLIENT_SECRET", "test-client-secret")

    # Start official Google OAuth flow
    start = client.get("/api/auth/google/login?role=recruiter", follow_redirects=False)
    assert start.status_code == 302
    loc = start.headers["location"]
    assert loc.startswith("https://accounts.google.com/o/oauth2/v2/auth?")
    qs = parse_qs(urlparse(loc).query)
    state = qs["state"][0]
    nonce = qs["nonce"][0]

    # User cancelled
    cancelled = client.get("/api/auth/google/callback?error=access_denied", follow_redirects=False)
    assert cancelled.status_code == 302
    assert "error=google_cancelled" in cancelled.headers["location"]

    # Bad state rejected
    bad_state = client.get(f"/api/auth/google/callback?code=abc&state=wrong", follow_redirects=False)
    assert bad_state.status_code == 302
    assert "error=google_invalid_state" in bad_state.headers["location"]

    # Mock token exchange + google.oauth2.id_token.verify_oauth2_token
    class _FakeResp:
        status_code = 200

        @staticmethod
        def json():
            return {"id_token": "fake.jwt.token"}

    class _FakeHttpxClient:
        def __init__(self, *args, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        @staticmethod
        def post(*args, **kwargs):
            return _FakeResp()

    google_email = f"guser_{uuid4().hex[:8]}@gmail.com"
    monkeypatch.setattr(auth_routes.httpx, "Client", _FakeHttpxClient)
    monkeypatch.setattr(
        auth_routes.google_id_token,
        "verify_oauth2_token",
        lambda tok, req, aud: {
            "iss": "https://accounts.google.com",
            "aud": aud,
            "sub": "google-sub-12345",
            "email": google_email,
            "email_verified": True,
            "name": "Google Recruiter",
            "nonce": nonce,
        },
    )

    ok_cb = client.get(f"/api/auth/google/callback?code=valid_code&state={state}", follow_redirects=False)
    assert ok_cb.status_code == 302
    assert ok_cb.headers["location"].endswith("/dashboard")
    me = client.get("/api/auth/me")
    assert me.status_code == 200
    assert me.json()["email"] == google_email
    assert me.json()["auth_provider"] == "google"

    # Password login attempt on Google-only account explains to use Google or reset password
    pw_attempt = client.post(
        "/api/auth/login",
        json={"email": google_email, "password": "SomePassword123!"},
    )
    assert pw_attempt.status_code == 401
    assert "Google Sign-In" in pw_attempt.json()["detail"]

    # Loopback canonicalization (127.0.0.1 -> localhost when GOOGLE_REDIRECT_URI uses localhost)
    monkeypatch.setattr(settings, "GOOGLE_REDIRECT_URI", "http://localhost:8001/api/auth/google/callback")
    canon = client.get(
        "/api/auth/google/login?role=recruiter",
        headers={"host": "127.0.0.1:8001"},
        follow_redirects=False,
    )
    assert canon.status_code == 302
    assert canon.headers["location"].startswith("http://localhost:8001/api/auth/google/login?")

    # Single-use server-side oauth_state fallback when cookie is missing/cleared
    start2 = client.get(
        "/api/auth/google/login?role=recruiter",
        headers={"host": "localhost:8001"},
        follow_redirects=False,
    )
    assert start2.status_code == 302
    qs2 = parse_qs(urlparse(start2.headers["location"]).query)
    state2 = qs2["state"][0]
    nonce2 = qs2["nonce"][0]
    client.cookies.clear()

    monkeypatch.setattr(
        auth_routes.google_id_token,
        "verify_oauth2_token",
        lambda tok, req, aud: {
            "iss": "https://accounts.google.com",
            "aud": aud,
            "sub": "google-sub-12345",
            "email": google_email,
            "email_verified": True,
            "name": "Google Recruiter",
            "nonce": nonce2,
        },
    )
    cb_no_cookie = client.get(f"/api/auth/google/callback?code=valid_code&state={state2}", follow_redirects=False)
    assert cb_no_cookie.status_code == 302
    assert cb_no_cookie.headers["location"].endswith("/dashboard")

    # Replaying consumed state fails
    replay = client.get(f"/api/auth/google/callback?code=valid_code&state={state2}", follow_redirects=False)
    assert replay.status_code == 302
    assert "error=google_invalid_state" in replay.headers["location"]

    # Selecting Applicant role with Google Sign-In for an existing Recruiter email must NOT redirect to /dashboard
    mismatch_start = client.get("/api/auth/google/login?role=applicant&mode=login", follow_redirects=False)
    assert mismatch_start.status_code == 302
    mismatch_qs = parse_qs(urlparse(mismatch_start.headers["location"]).query)
    monkeypatch.setattr(
        auth_routes.google_id_token,
        "verify_oauth2_token",
        lambda tok, req, aud: {
            "iss": "https://accounts.google.com",
            "aud": aud,
            "sub": "google-sub-12345",
            "email": google_email,
            "email_verified": True,
            "name": "Google Recruiter",
            "nonce": mismatch_qs["nonce"][0],
        },
    )
    mismatch_cb = client.get(
        f"/api/auth/google/callback?code=valid_code&state={mismatch_qs['state'][0]}",
        follow_redirects=False,
    )
    assert mismatch_cb.status_code == 302
    assert "error=google_role_mismatch" in mismatch_cb.headers["location"]


def test_rate_limiting_and_authorization_isolation(client: TestClient):
    # Unauthenticated private route rejected
    assert client.get("/api/screening/sessions").status_code == 401
    assert client.post("/api/screening/jobs", json={"job_description": "Senior Python Engineer"}).status_code == 401

    # Applicant cannot access recruiter screening operations (403)
    applicant_headers, _ = create_verified_user_headers(role="applicant", email_prefix="app")
    assert client.get("/api/screening/sessions", headers=applicant_headers).status_code == 403

    # Recruiter A vs Recruiter B cross-user isolation
    rec_a_headers, _ = create_verified_user_headers(role="recruiter", email_prefix="reca")
    rec_b_headers, _ = create_verified_user_headers(role="recruiter", email_prefix="recb")

    res = client.post(
        "/api/screening/screen",
        headers=rec_a_headers,
        data={"job_description": "Python Data Scientist with SQL and Machine Learning."},
        files=[("files", ("cand.txt", b"Python, SQL, Machine Learning, 4 years of experience", "text/plain"))],
    )
    assert res.status_code == 200
    sess_id = res.json()["session_id"]

    # Recruiter B cannot read, export, or delete Recruiter A's session
    assert client.get(f"/api/screening/results/{sess_id}", headers=rec_b_headers).status_code == 403
    assert client.get(f"/api/screening/results/{sess_id}/export", headers=rec_b_headers).status_code == 403
    assert client.delete(f"/api/screening/sessions/{sess_id}", headers=rec_b_headers).status_code == 403

    # Rate limit check on login
    for _ in range(12):
        client.post("/api/auth/login", json={"email": "nobody@example.com", "password": "wrong"})
    throttled = client.post("/api/auth/login", json={"email": "nobody@example.com", "password": "wrong"})
    assert throttled.status_code == 429


def test_unverified_pending_account_recovers_via_password_reset(client: TestClient, monkeypatch):
    """Pending unverified account (e.g. missed inbox link) must recover cleanly via reset or re-registration."""
    sent_emails = []

    def _capture_email(to_email: str, full_name: str, url: str, expires_minutes: int):
        sent_emails.append({"to": to_email, "url": url})

    monkeypatch.setattr(auth_routes.email_service, "is_configured", lambda: True)
    monkeypatch.setattr(auth_routes.email_service, "send_verification_email", _capture_email)
    monkeypatch.setattr(auth_routes.email_service, "send_password_reset_email", _capture_email)

    email = f"raj_{uuid4().hex[:8]}@nexushire.test"
    reg = client.post(
        "/api/auth/register",
        json={
            "full_name": "Raj",
            "email": email,
            "password": "Mubashir@3786",
            "confirm_password": "Mubashir@3786",
            "role": "applicant",
            "accepted_terms": True,
        },
    )
    assert reg.status_code == 201
    assert len(sent_emails) == 1

    # Unverified account requests password reset -> receives reset token and confirms email upon reset
    fp = client.post("/api/auth/forgot-password", json={"email": email})
    assert fp.status_code == 200
    assert len(sent_emails) == 2
    reset_token = parse_qs(urlparse(sent_emails[1]["url"]).query)["token"][0]

    rst = client.post(
        "/api/auth/reset-password",
        json={"token": reset_token, "new_password": "Mubashir@3786", "confirm_password": "Mubashir@3786"},
    )
    assert rst.status_code == 200
    assert rst.json()["reset"] is True

    # User is now verified and can sign in immediately
    login_res = client.post("/api/auth/login", json={"email": email, "password": "Mubashir@3786"})
    assert login_res.status_code == 200
    assert login_res.json()["user"]["email_verified"] is True
    assert login_res.json()["user"]["role"] == "applicant"


def test_role_locked_registration_google_duplicate_and_portal_pages(client: TestClient):
    # Role tampering rejected on dedicated endpoints (422 due to extra="forbid")
    tamper = client.post(
        "/api/auth/register/applicant",
        json={
            "full_name": "Tamper User",
            "email": f"tamper_{uuid4().hex[:6]}@nexushire.test",
            "password": "StrongPass123!",
            "confirm_password": "StrongPass123!",
            "role": "recruiter",
            "accepted_terms": True,
        },
    )
    assert tamper.status_code == 422

    # Valid applicant registration via dedicated entry endpoint
    app_email = f"newapp_{uuid4().hex[:8]}@nexushire.test"
    app_reg = client.post(
        "/api/auth/register/applicant",
        json={
            "full_name": "Priya Nair",
            "email": app_email,
            "password": "StrongPass123!",
            "confirm_password": "StrongPass123!",
            "accepted_terms": True,
            "terms_version": "2026-12-15",
        },
    )
    assert app_reg.status_code == 201
    assert app_reg.json()["user"]["role"] == "applicant"
    stored_app = auth_routes.auth_store.get_user_by_email(app_email)
    assert stored_app["terms_version"] == "2026-12-15"

    # Applicant logging in with Recruiter role must be rejected
    assert (
        client.post(
            "/api/auth/login",
            json={"email": app_email, "password": "StrongPass123!", "role": "recruiter"},
        ).status_code
        == 403
    )
    assert (
        client.post(
            "/api/auth/login",
            json={"email": app_email, "password": "StrongPass123!", "role": "applicant"},
        ).status_code
        == 200
    )

    # Google existing account duplicate prevention with exact Part 1.2 error text
    g_email = f"google_{uuid4().hex[:8]}@gmail.com"
    auth_routes.auth_store.create_user(
        user_id=uuid4().hex[:12],
        full_name="Google User",
        email=g_email,
        password_hash=None,
        role="applicant",
        email_verified=True,
        auth_provider="google",
        google_sub=f"sub_{uuid4().hex}",
    )
    g_dup = client.post(
        "/api/auth/register/applicant",
        json={
            "full_name": "Google Dup",
            "email": g_email,
            "password": "StrongPass123!",
            "confirm_password": "StrongPass123!",
            "accepted_terms": True,
        },
    )
    assert g_dup.status_code == 409
    assert g_dup.json()["detail"] == "An account with this email already uses Google Sign-In. Click 'Continue with Google'."

    # Dedicated entry & workspace HTML pages render cleanly
    for path in (
        "/register/recruiter",
        "/register/applicant",
        "/post-job",
        "/manage-jobs",
        "/applications",
        "/browse-jobs",
        "/saved-jobs",
        "/my-applications",
    ):
        assert client.get(path).status_code == 200
