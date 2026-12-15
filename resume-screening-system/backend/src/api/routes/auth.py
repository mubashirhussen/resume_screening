import json
import re
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Literal, Optional
from urllib.parse import urlencode, urlparse
from uuid import uuid4

import httpx
from fastapi import APIRouter, Depends, Header, HTTPException, Request, Response, status
from fastapi.responses import RedirectResponse
from google.auth.transport import requests as google_requests
from google.oauth2 import id_token as google_id_token
from pydantic import BaseModel, ConfigDict, Field

from ...config import settings
from ...core.rate_limit import client_ip, rate_limiter
from ...core.security import (
    create_access_token,
    decode_access_token,
    generate_token,
    hash_password,
    hash_token,
    validate_password_strength,
    verify_password,
)
from ...repositories.screening_store import ScreeningStore
from ...services.email_service import EmailNotConfiguredError, EmailService
from ...utils.logger import setup_logger

logger = setup_logger("nexus_hire.auth")
router = APIRouter(prefix="/api/auth", tags=["auth"])

auth_store = ScreeningStore(settings.SCREENING_DB_PATH)
email_service = EmailService()

EMAIL_REGEX = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
ACCESS_COOKIE = "nexus_access"
REFRESH_COOKIE = "nexus_refresh"
CSRF_COOKIE = "nexus_csrf"
OAUTH_STATE_COOKIE = "nexus_oauth_state"


class RegisterRequest(BaseModel):
    full_name: str = Field(..., min_length=2, max_length=100)
    email: str = Field(..., min_length=5, max_length=160)
    password: str = Field(..., min_length=1, max_length=128)
    confirm_password: str = Field(..., min_length=1, max_length=128)
    role: Literal["recruiter", "applicant"] = "recruiter"
    accepted_terms: bool
    terms_version: str = Field("2026-12-15", min_length=1, max_length=32)


class RoleLockedRegisterRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    full_name: str = Field(..., min_length=2, max_length=100)
    email: str = Field(..., min_length=5, max_length=160)
    password: str = Field(..., min_length=1, max_length=128)
    confirm_password: str = Field(..., min_length=1, max_length=128)
    accepted_terms: bool
    terms_version: str = Field("2026-12-15", min_length=1, max_length=32)


class VerifyEmailRequest(BaseModel):
    token: str = Field(..., min_length=10, max_length=256)


class EmailOnlyRequest(BaseModel):
    email: str = Field(..., min_length=5, max_length=160)


class LoginRequest(BaseModel):
    email: str = Field(..., min_length=3, max_length=160)
    password: str = Field(..., min_length=1, max_length=128)
    role: Optional[Literal["recruiter", "applicant"]] = None
    remember_me: bool = False


class ResetPasswordRequest(BaseModel):
    token: str = Field(..., min_length=10, max_length=256)
    new_password: str = Field(..., min_length=1, max_length=128)
    confirm_password: str = Field(..., min_length=1, max_length=128)


class ProfileUpdateRequest(BaseModel):
    full_name: str = Field(..., min_length=2, max_length=120)


class ChangePasswordRequest(BaseModel):
    current_password: str = Field(..., min_length=1, max_length=128)
    new_password: str = Field(..., min_length=1, max_length=128)
    confirm_password: str = Field(..., min_length=1, max_length=128)


class UserPublic(BaseModel):
    user_id: str
    full_name: str
    username: str
    email: str
    role: str
    email_verified: bool
    auth_provider: str


class AuthTokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: UserPublic


class AuthConfigResponse(BaseModel):
    email_verification_configured: bool
    google_oauth_configured: bool
    require_auth: bool
    oauth_origin: Optional[str] = None


def _google_configured() -> bool:
    return bool(settings.GOOGLE_CLIENT_ID.strip() and settings.GOOGLE_CLIENT_SECRET.strip())


def _extract_bearer_token(authorization: Optional[str]) -> Optional[str]:
    if not authorization:
        return None
    parts = authorization.split(" ", 1)
    if len(parts) == 2 and parts[0].lower() == "bearer" and parts[1].strip():
        return parts[1].strip()
    return None


def _issue_session_and_cookies(
    response: Response, user: Dict[str, Any], remember_me: bool = False
) -> str:
    session_id = uuid4().hex[:16]
    raw_refresh = generate_token(32)
    days = settings.REMEMBER_ME_DAYS if remember_me else settings.REFRESH_TOKEN_EXPIRE_DAYS
    refresh_exp = datetime.now(timezone.utc) + timedelta(days=days)

    auth_store.create_auth_session(
        session_id=session_id,
        user_id=user["user_id"],
        refresh_token_hash=hash_token(raw_refresh),
        remember_me=remember_me,
        expires_at=refresh_exp.isoformat(),
    )

    access_token = create_access_token(
        {
            "sub": user["user_id"],
            "sid": session_id,
            "role": user["role"],
            "email": user["email"],
        }
    )
    csrf_token = generate_token(24)

    access_max_age = settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60
    refresh_max_age = days * 86400

    response.set_cookie(
        key=ACCESS_COOKIE,
        value=access_token,
        httponly=True,
        secure=settings.COOKIE_SECURE,
        samesite="lax",
        max_age=access_max_age,
        path="/",
    )
    response.set_cookie(
        key=REFRESH_COOKIE,
        value=f"{session_id}.{raw_refresh}",
        httponly=True,
        secure=settings.COOKIE_SECURE,
        samesite="lax",
        max_age=refresh_max_age,
        path="/",
    )
    response.set_cookie(
        key=CSRF_COOKIE,
        value=csrf_token,
        httponly=False,
        secure=settings.COOKIE_SECURE,
        samesite="lax",
        max_age=refresh_max_age,
        path="/",
    )
    return access_token


def _clear_auth_cookies(response: Response) -> None:
    for name in (ACCESS_COOKIE, REFRESH_COOKIE, CSRF_COOKIE):
        response.delete_cookie(key=name, path="/")


def _enforce_csrf_if_cookie_auth(request: Request, using_cookie: bool) -> None:
    if not using_cookie:
        return
    if request.method in {"POST", "PUT", "PATCH", "DELETE"}:
        cookie_csrf = request.cookies.get(CSRF_COOKIE) or ""
        header_csrf = request.headers.get("x-csrf-token") or ""
        if not cookie_csrf or not header_csrf or cookie_csrf != header_csrf:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="CSRF validation failed.",
            )


def get_current_user(
    request: Request,
    authorization: Optional[str] = Header(None),
) -> Dict[str, Any]:
    bearer = _extract_bearer_token(authorization)
    cookie_tok = request.cookies.get(ACCESS_COOKIE)
    using_cookie = bool(not bearer and cookie_tok)
    token = bearer or cookie_tok

    if not token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    _enforce_csrf_if_cookie_auth(request, using_cookie)

    payload = decode_access_token(token)
    user_id = payload.get("sub")
    session_id = payload.get("sid")
    if not user_id or not session_id:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired access token.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    active_session = auth_store.get_active_auth_session(session_id)
    if not active_session or active_session["user_id"] != user_id:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Session expired or revoked.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    user = auth_store.get_user_by_id(user_id)
    if not user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authenticated user no longer exists.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    user["session_id"] = session_id
    return user


def require_recruiter(user: Dict[str, Any] = Depends(get_current_user)) -> Dict[str, Any]:
    if user.get("role") != "recruiter":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Recruiter role is required for screening operations.",
        )
    return user


def require_applicant(user: Dict[str, Any] = Depends(get_current_user)) -> Dict[str, Any]:
    if user.get("role") != "applicant":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Applicant account is required to submit job applications.",
        )
    return user


def require_recruiter_if_enabled(
    request: Request,
    authorization: Optional[str] = Header(None),
) -> Optional[Dict[str, Any]]:
    if not settings.REQUIRE_AUTH:
        bearer = _extract_bearer_token(authorization)
        cookie_tok = request.cookies.get(ACCESS_COOKIE)
        if not bearer and not cookie_tok:
            return None
        user = get_current_user(request, authorization)
        return require_recruiter(user)
    user = get_current_user(request, authorization)
    return require_recruiter(user)


@router.get("/config", response_model=AuthConfigResponse)
def get_auth_config():
    parsed = urlparse(settings.GOOGLE_REDIRECT_URI)
    oauth_origin = f"{parsed.scheme}://{parsed.netloc}" if parsed.scheme and parsed.netloc else settings.APP_BASE_URL
    return AuthConfigResponse(
        email_verification_configured=email_service.is_configured(),
        google_oauth_configured=_google_configured(),
        require_auth=settings.REQUIRE_AUTH,
        oauth_origin=oauth_origin,
    )


def _complete_registration(
    *,
    full_name: str,
    email: str,
    password: str,
    confirm_password: str,
    role: Literal["recruiter", "applicant"],
    accepted_terms: bool,
    terms_version: str,
    request: Request,
    response: Response,
) -> AuthTokenResponse:
    rate_limiter.check(f"register:{client_ip(request)}", max_requests=10, window_seconds=600)

    clean_email = email.strip().lower()
    if not EMAIL_REGEX.match(clean_email):
        raise HTTPException(status_code=422, detail="Enter a valid email address.")
    if password != confirm_password:
        raise HTTPException(status_code=422, detail="Passwords do not match.")
    pw_error = validate_password_strength(password)
    if pw_error:
        raise HTTPException(status_code=422, detail=pw_error)
    if not accepted_terms:
        raise HTTPException(
            status_code=422,
            detail="You must agree to the Terms of Service and Privacy Policy.",
        )

    existing = auth_store.get_user_by_email(clean_email)
    if existing:
        if existing.get("auth_provider") == "google":
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="An account with this email already uses Google Sign-In. Click 'Continue with Google'.",
            )
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An account with this email already exists. Please sign in to continue.",
        )

    pw_hash = hash_password(password)
    now_iso = datetime.now(timezone.utc).isoformat()
    user_id = uuid4().hex[:12]
    user = auth_store.create_user(
        user_id=user_id,
        full_name=full_name.strip(),
        email=clean_email,
        password_hash=pw_hash,
        role=role,
        email_verified=False,
        auth_provider="local",
        terms_accepted_at=now_iso,
        terms_version=terms_version or "2026-12-15",
    )

    # Optionally dispatch verification link silently if SMTP is configured without blocking signup
    if email_service.is_configured():
        raw_token = generate_token(32)
        expires_at = (
            datetime.now(timezone.utc) + timedelta(minutes=settings.EMAIL_TOKEN_EXPIRE_MINUTES)
        ).isoformat()
        auth_store.save_auth_token(hash_token(raw_token), user_id, "verify_email", expires_at)
        verify_url = f"{settings.frontend_url('/verify-email')}?token={raw_token}"
        try:
            email_service.send_verification_email(
                clean_email, user["full_name"], verify_url, settings.EMAIL_TOKEN_EXPIRE_MINUTES
            )
        except Exception:
            logger.warning("Silent verification email skipped during registration for %s", clean_email)

    access_token = _issue_session_and_cookies(response, user, remember_me=False)
    return AuthTokenResponse(
        access_token=access_token,
        user=UserPublic(
            user_id=user["user_id"],
            full_name=user["full_name"] or user["username"],
            username=user["username"],
            email=user["email"],
            role=user["role"],
            email_verified=user["email_verified"],
            auth_provider=user["auth_provider"],
        ),
    )


@router.post("/register", status_code=status.HTTP_201_CREATED, response_model=AuthTokenResponse)
def register_account(payload: RegisterRequest, request: Request, response: Response):
    return _complete_registration(
        full_name=payload.full_name,
        email=payload.email,
        password=payload.password,
        confirm_password=payload.confirm_password,
        role=payload.role,
        accepted_terms=payload.accepted_terms,
        terms_version=payload.terms_version,
        request=request,
        response=response,
    )


@router.post("/register/recruiter", status_code=status.HTTP_201_CREATED, response_model=AuthTokenResponse)
def register_recruiter_account(payload: RoleLockedRegisterRequest, request: Request, response: Response):
    return _complete_registration(
        full_name=payload.full_name,
        email=payload.email,
        password=payload.password,
        confirm_password=payload.confirm_password,
        role="recruiter",
        accepted_terms=payload.accepted_terms,
        terms_version=payload.terms_version,
        request=request,
        response=response,
    )


@router.post("/register/applicant", status_code=status.HTTP_201_CREATED, response_model=AuthTokenResponse)
def register_applicant_account(payload: RoleLockedRegisterRequest, request: Request, response: Response):
    return _complete_registration(
        full_name=payload.full_name,
        email=payload.email,
        password=payload.password,
        confirm_password=payload.confirm_password,
        role="applicant",
        accepted_terms=payload.accepted_terms,
        terms_version=payload.terms_version,
        request=request,
        response=response,
    )


@router.post("/verify-email")
def verify_email(payload: VerifyEmailRequest, request: Request):
    rate_limiter.check(f"verify:{client_ip(request)}", max_requests=12, window_seconds=300)
    user_id = auth_store.consume_auth_token(hash_token(payload.token.strip()), "verify_email")
    if not user_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Verification link is invalid, expired, or has already been used.",
        )
    auth_store.mark_email_verified(user_id)
    return {"verified": True, "message": "Email verified successfully. You can now sign in."}


@router.post("/resend-verification")
def resend_verification(payload: EmailOnlyRequest, request: Request):
    clean_email = payload.email.strip().lower()
    rate_limiter.check(f"resend:{client_ip(request)}:{clean_email}", max_requests=3, window_seconds=600)

    if not email_service.is_configured():
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Email delivery provider (SMTP_HOST / SMTP_FROM) is not configured.",
        )

    user = auth_store.get_user_by_email(clean_email)
    if user and not user["email_verified"] and user["auth_provider"] == "local":
        raw_token = generate_token(32)
        expires_at = (
            datetime.now(timezone.utc) + timedelta(minutes=settings.EMAIL_TOKEN_EXPIRE_MINUTES)
        ).isoformat()
        auth_store.save_auth_token(hash_token(raw_token), user["user_id"], "verify_email", expires_at)
        verify_url = f"{settings.frontend_url('/verify-email')}?token={raw_token}"
        try:
            email_service.send_verification_email(
                clean_email, user["full_name"] or user["username"], verify_url, settings.EMAIL_TOKEN_EXPIRE_MINUTES
            )
        except Exception:
            logger.exception("SMTP resend verification failed")
            raise HTTPException(status_code=502, detail="Could not send verification email.")

    return {
        "message": "If an unverified account matches that email, a new verification link has been sent."
    }


@router.post("/login", response_model=AuthTokenResponse)
def login_account(payload: LoginRequest, request: Request, response: Response):
    clean_email = payload.email.strip().lower()
    rate_limiter.check(f"login:{client_ip(request)}", max_requests=12, window_seconds=300)

    user = auth_store.get_user_by_email(clean_email)
    if user and not user.get("password_hash") and user.get("auth_provider") == "google":
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="This account uses Google Sign-In. Click 'Continue with Google' below (or use 'Forgot password?' to add a password).",
            headers={"WWW-Authenticate": "Bearer"},
        )
    if not user or not user.get("password_hash") or not verify_password(payload.password, user["password_hash"]):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    if payload.role is not None and payload.role != user["role"]:
        role_label = "Recruiter" if user["role"] == "recruiter" else "Job Applicant"
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Selected account type does not match this registered {role_label} account. Choose '{role_label}' to sign in.",
        )

    access_token = _issue_session_and_cookies(response, user, remember_me=payload.remember_me)
    return AuthTokenResponse(
        access_token=access_token,
        user=UserPublic(
            user_id=user["user_id"],
            full_name=user["full_name"] or user["username"],
            username=user["username"],
            email=user["email"],
            role=user["role"],
            email_verified=user["email_verified"],
            auth_provider=user["auth_provider"],
        ),
    )


@router.post("/refresh", response_model=AuthTokenResponse)
def refresh_session(request: Request, response: Response):
    raw_cookie = request.cookies.get(REFRESH_COOKIE)
    if not raw_cookie or "." not in raw_cookie:
        raise HTTPException(status_code=401, detail="Missing refresh session.")
    _enforce_csrf_if_cookie_auth(request, using_cookie=True)

    session_id, raw_refresh = raw_cookie.split(".", 1)
    session = auth_store.get_active_auth_session(session_id)
    if not session or session["refresh_token_hash"] != hash_token(raw_refresh):
        raise HTTPException(status_code=401, detail="Invalid or expired refresh session.")

    user = auth_store.get_user_by_id(session["user_id"])
    if not user:
        raise HTTPException(status_code=401, detail="User not found.")

    auth_store.revoke_auth_session(session_id)
    new_access = _issue_session_and_cookies(response, user, remember_me=bool(session["remember_me"]))
    return AuthTokenResponse(
        access_token=new_access,
        user=UserPublic(
            user_id=user["user_id"],
            full_name=user["full_name"] or user["username"],
            username=user["username"],
            email=user["email"],
            role=user["role"],
            email_verified=user["email_verified"],
            auth_provider=user["auth_provider"],
        ),
    )


@router.post("/logout")
def logout_account(
    request: Request,
    response: Response,
    authorization: Optional[str] = Header(None),
):
    bearer = _extract_bearer_token(authorization)
    cookie_tok = request.cookies.get(ACCESS_COOKIE)
    if not bearer and cookie_tok:
        _enforce_csrf_if_cookie_auth(request, using_cookie=True)

    token = bearer or cookie_tok
    if token:
        payload = decode_access_token(token)
        sid = payload.get("sid")
        if sid:
            auth_store.revoke_auth_session(sid)

    raw_refresh = request.cookies.get(REFRESH_COOKIE)
    if raw_refresh and "." in raw_refresh:
        auth_store.revoke_auth_session(raw_refresh.split(".", 1)[0])

    _clear_auth_cookies(response)
    return {"logged_out": True}


@router.post("/forgot-password")
def forgot_password(payload: EmailOnlyRequest, request: Request):
    clean_email = payload.email.strip().lower()
    rate_limiter.check(f"forgot:{client_ip(request)}:{clean_email}", max_requests=4, window_seconds=600)

    if not email_service.is_configured():
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Email delivery provider (SMTP_HOST / SMTP_FROM) is not configured.",
        )

    user = auth_store.get_user_by_email(clean_email)
    if user:
        raw_token = generate_token(32)
        expires_at = (
            datetime.now(timezone.utc) + timedelta(minutes=settings.RESET_TOKEN_EXPIRE_MINUTES)
        ).isoformat()
        auth_store.save_auth_token(hash_token(raw_token), user["user_id"], "reset_password", expires_at)
        reset_url = f"{settings.frontend_url('/forgot-password')}?token={raw_token}"
        try:
            email_service.send_password_reset_email(
                clean_email, user["full_name"] or user["username"], reset_url, settings.RESET_TOKEN_EXPIRE_MINUTES
            )
        except Exception:
            logger.exception("SMTP password reset delivery failed")
            raise HTTPException(status_code=502, detail="Could not send password reset email.")

    return {
        "message": "If an account with that email exists, a password reset and activation link has been sent."
    }


@router.post("/reset-password")
def reset_password(payload: ResetPasswordRequest, request: Request):
    rate_limiter.check(f"reset:{client_ip(request)}", max_requests=8, window_seconds=600)

    if payload.new_password != payload.confirm_password:
        raise HTTPException(status_code=422, detail="Passwords do not match.")
    pw_error = validate_password_strength(payload.new_password)
    if pw_error:
        raise HTTPException(status_code=422, detail=pw_error)

    user_id = auth_store.consume_auth_token(hash_token(payload.token.strip()), "reset_password")
    if not user_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Reset token is invalid, expired, or has already been used.",
        )

    auth_store.update_password_hash(user_id, hash_password(payload.new_password))
    auth_store.mark_email_verified(user_id)
    auth_store.revoke_all_user_sessions(user_id)
    return {"reset": True, "message": "Password updated and email confirmed. Please sign in with your new password."}


@router.get("/google/login")
def google_oauth_login(
    request: Request,
    role: Literal["recruiter", "applicant"] = "recruiter",
    remember_me: bool = False,
    mode: Optional[Literal["login", "register"]] = None,
):
    if not _google_configured():
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=(
                "Google OAuth is not configured on this server. "
                "Set GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET in .env."
            ),
        )

    parsed_redirect = urlparse(settings.GOOGLE_REDIRECT_URI)
    if (
        parsed_redirect.hostname in {"localhost", "127.0.0.1"}
        and request.url.hostname in {"localhost", "127.0.0.1"}
        and request.url.netloc != parsed_redirect.netloc
    ):
        canonical_qs = urlencode({"role": role, "remember_me": str(remember_me).lower(), **({"mode": mode} if mode else {})})
        return RedirectResponse(
            url=f"{parsed_redirect.scheme}://{parsed_redirect.netloc}/api/auth/google/login?{canonical_qs}",
            status_code=302,
        )

    state = generate_token(24)
    nonce = generate_token(24)
    state_data = {"state": state, "nonce": nonce, "role": role, "remember_me": remember_me, "mode": mode}
    state_jwt = create_access_token(
        state_data,
        expires_delta=timedelta(minutes=10),
    )
    state_expires = (datetime.now(timezone.utc) + timedelta(minutes=10)).isoformat()
    auth_store.save_auth_token(
        hash_token(state),
        json.dumps(state_data),
        "oauth_state",
        state_expires,
    )

    params = urlencode(
        {
            "client_id": settings.GOOGLE_CLIENT_ID,
            "redirect_uri": settings.GOOGLE_REDIRECT_URI,
            "response_type": "code",
            "scope": "openid email profile",
            "state": state,
            "nonce": nonce,
            "prompt": "select_account",
        }
    )
    resp = RedirectResponse(url=f"https://accounts.google.com/o/oauth2/v2/auth?{params}", status_code=302)
    resp.set_cookie(
        key=OAUTH_STATE_COOKIE,
        value=state_jwt,
        httponly=True,
        secure=settings.COOKIE_SECURE or parsed_redirect.scheme == "https",
        samesite="lax",
        max_age=600,
        path="/",
    )
    return resp


@router.get("/google/callback")
def google_oauth_callback(
    request: Request,
    code: Optional[str] = None,
    state: Optional[str] = None,
    error: Optional[str] = None,
):
    login_url = settings.frontend_url("/login")
    if error:
        return RedirectResponse(url=f"{login_url}?error=google_cancelled", status_code=302)

    if not code or not state:
        return RedirectResponse(url=f"{login_url}?error=google_invalid_state", status_code=302)

    state_cookie = request.cookies.get(OAUTH_STATE_COOKIE)
    cookie_payload = decode_access_token(state_cookie) if state_cookie else {}
    db_state_raw = auth_store.consume_auth_token(hash_token(state), "oauth_state")
    db_payload: Dict[str, Any] = {}
    if db_state_raw:
        try:
            db_payload = json.loads(db_state_raw)
        except Exception:
            db_payload = {}

    if cookie_payload.get("state") == state and db_payload.get("state") == state:
        state_payload = cookie_payload
    elif db_payload.get("state") == state and (not cookie_payload or cookie_payload.get("state") != state):
        # Fallback to single-use server-issued OAuth state when loopback hostnames or strict
        # cookie policies prevented the cookie from accompanying the Google redirect.
        state_payload = db_payload
    else:
        return RedirectResponse(url=f"{login_url}?error=google_invalid_state", status_code=302)

    if not _google_configured():
        return RedirectResponse(url=f"{login_url}?error=google_not_configured", status_code=302)

    try:
        with httpx.Client(timeout=10.0) as client:
            token_resp = client.post(
                "https://oauth2.googleapis.com/token",
                data={
                    "code": code,
                    "client_id": settings.GOOGLE_CLIENT_ID,
                    "client_secret": settings.GOOGLE_CLIENT_SECRET,
                    "redirect_uri": settings.GOOGLE_REDIRECT_URI,
                    "grant_type": "authorization_code",
                },
            )
        if token_resp.status_code != 200:
            err_kind = token_resp.json().get("error") if token_resp.headers.get("content-type", "").startswith("application/json") else None
            logger.warning("Google OAuth token exchange failed: status=%s error=%s", token_resp.status_code, err_kind)
            return RedirectResponse(url=f"{login_url}?error=google_token_exchange_failed", status_code=302)
        raw_id_token = token_resp.json().get("id_token")
        if not raw_id_token:
            return RedirectResponse(url=f"{login_url}?error=google_missing_id_token", status_code=302)

        idinfo = google_id_token.verify_oauth2_token(
            raw_id_token,
            google_requests.Request(),
            settings.GOOGLE_CLIENT_ID,
        )
    except Exception:
        logger.warning("Google ID token validation failed")
        return RedirectResponse(url=f"{login_url}?error=google_invalid_token", status_code=302)

    if idinfo.get("iss") not in {"accounts.google.com", "https://accounts.google.com"}:
        return RedirectResponse(url=f"{login_url}?error=google_invalid_issuer", status_code=302)
    if idinfo.get("nonce") != state_payload.get("nonce"):
        return RedirectResponse(url=f"{login_url}?error=google_invalid_nonce", status_code=302)
    if idinfo.get("email_verified") is not True:
        return RedirectResponse(url=f"{login_url}?error=google_unverified_email", status_code=302)

    google_sub = str(idinfo["sub"])
    google_email = str(idinfo["email"]).strip().lower()
    google_name = str(idinfo.get("name") or google_email.split("@")[0]).strip()
    requested_role = state_payload.get("role") if state_payload.get("role") in {"recruiter", "applicant"} else "recruiter"
    remember_me = bool(state_payload.get("remember_me", False))

    existing = auth_store.get_user_by_email(google_email)
    if existing:
        oauth_mode = state_payload.get("mode")
        if oauth_mode in {"login", "register"} and existing.get("role") != requested_role:
            return RedirectResponse(
                url=f"{login_url}?error=google_role_mismatch&expected={existing.get('role', 'recruiter')}&selected={requested_role}",
                status_code=302,
            )
        if not existing["email_verified"]:
            auth_store.upgrade_unverified_local_to_google(existing["user_id"], google_name, google_sub)
            user = auth_store.get_user_by_id(existing["user_id"])
        elif existing.get("google_sub") and existing["google_sub"] != google_sub:
            return RedirectResponse(url=f"{login_url}?error=account_conflict", status_code=302)
        else:
            if not existing.get("google_sub"):
                auth_store.link_google_sub(existing["user_id"], google_sub)
            user = auth_store.get_user_by_id(existing["user_id"])
    else:
        user = auth_store.create_user(
            user_id=uuid4().hex[:12],
            full_name=google_name,
            email=google_email,
            password_hash=None,
            role=requested_role,
            email_verified=True,
            auth_provider="google",
            google_sub=google_sub,
            terms_accepted_at=datetime.now(timezone.utc).isoformat(),
        )

    redirect_target = (
        settings.frontend_url("/dashboard")
        if user["role"] == "recruiter"
        else settings.frontend_url("/applicant")
    )
    resp = RedirectResponse(url=redirect_target, status_code=302)
    resp.delete_cookie(key=OAUTH_STATE_COOKIE, path="/")
    _issue_session_and_cookies(resp, user, remember_me=remember_me)
    return resp


@router.get("/me", response_model=UserPublic)
def read_current_user(user: Dict[str, Any] = Depends(get_current_user)):
    return UserPublic(
        user_id=user["user_id"],
        full_name=user["full_name"] or user["username"],
        username=user["username"],
        email=user["email"],
        role=user["role"],
        email_verified=user["email_verified"],
        auth_provider=user["auth_provider"],
    )


@router.patch("/me", response_model=UserPublic)
def update_current_user_profile(
    payload: ProfileUpdateRequest,
    user: Dict[str, Any] = Depends(get_current_user),
):
    updated = auth_store.update_user_full_name(user["user_id"], payload.full_name)
    if not updated:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Account not found.")
    return UserPublic(
        user_id=updated["user_id"],
        full_name=updated["full_name"] or updated["username"],
        username=updated["username"],
        email=updated["email"],
        role=updated["role"],
        email_verified=updated["email_verified"],
        auth_provider=updated["auth_provider"],
    )


@router.post("/change-password")
def change_password(
    payload: ChangePasswordRequest,
    request: Request,
    user: Dict[str, Any] = Depends(get_current_user),
):
    rate_limiter.check(f"changepw:{user['user_id']}", max_requests=8, window_seconds=600)
    full_user = auth_store.get_user_by_email(user["email"])
    if not full_user or not full_user.get("password_hash"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Google-authenticated accounts manage passwords directly in Google Account settings.",
        )
    if not verify_password(payload.current_password, full_user["password_hash"]):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Current password is incorrect.")
    if payload.new_password != payload.confirm_password:
        raise HTTPException(status_code=422, detail="New passwords do not match.")
    pw_error = validate_password_strength(payload.new_password)
    if pw_error:
        raise HTTPException(status_code=422, detail=pw_error)

    auth_store.update_password_hash(user["user_id"], hash_password(payload.new_password))
    return {"changed": True, "message": "Password updated successfully."}
