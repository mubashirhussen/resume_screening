import base64
import json
import re
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Literal, Optional

from fastapi import APIRouter, Depends, File, HTTPException, Response, UploadFile, status
from pydantic import BaseModel, ConfigDict, Field

from ...config import settings
from ...core.security import generate_token, hash_token, verify_password
from ...services.email_service import EmailService
from ...utils.logger import setup_logger
from .auth import ACCESS_COOKIE, CSRF_COOKIE, EMAIL_REGEX, REFRESH_COOKIE, auth_store, get_current_user

logger = setup_logger("nexus_hire.routes.profile")
router = APIRouter(prefix="/api/profile", tags=["profile"])
email_service = EmailService()

PHONE_REGEX = re.compile(r"^[+\d\s().-]{7,20}$")
MAX_AVATAR_BYTES = 350 * 1024


class PreferencesPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    theme: Literal["light", "dark"] = "light"
    email_notifications: bool = True
    application_updates: bool = True
    security_alerts: bool = True
    default_keyword_weight: float = Field(0.55, ge=0.0, le=1.0)


class ProfileUpdatePayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    full_name: str = Field(..., min_length=2, max_length=120)
    email: Optional[str] = Field(None, min_length=5, max_length=160)
    current_password: Optional[str] = Field(None, max_length=128)
    phone: str = Field("", max_length=24)
    job_title: str = Field("", max_length=100)
    company: str = Field("", max_length=120)
    department: str = Field("", max_length=100)
    designation: str = Field("", max_length=100)
    location: str = Field("", max_length=120)
    bio: str = Field("", max_length=500)
    preferences: PreferencesPayload = Field(default_factory=PreferencesPayload)


class DeleteAccountPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    confirm_text: str = Field(..., min_length=1, max_length=32)
    current_password: Optional[str] = Field(None, max_length=128)


def _normalize_preferences(raw: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    raw = raw or {}
    theme = raw.get("theme") if raw.get("theme") in {"light", "dark"} else "light"
    try:
        kw = float(raw.get("default_keyword_weight", 0.55))
    except (TypeError, ValueError):
        kw = 0.55
    kw = max(0.0, min(1.0, kw))
    return {
        "theme": theme,
        "email_notifications": bool(raw.get("email_notifications", True)),
        "application_updates": bool(raw.get("application_updates", True)),
        "security_alerts": bool(raw.get("security_alerts", True)),
        "default_keyword_weight": kw,
    }


def _serialize_profile(user: Dict[str, Any], current_session_id: Optional[str] = None) -> Dict[str, Any]:
    sessions = auth_store.list_active_auth_sessions(user["user_id"])
    return {
        "user_id": user["user_id"],
        "full_name": user.get("full_name") or user.get("username") or "",
        "email": user["email"],
        "phone": user.get("phone", ""),
        "job_title": user.get("job_title", ""),
        "company": user.get("company", ""),
        "department": user.get("department", ""),
        "designation": user.get("designation", ""),
        "location": user.get("location", ""),
        "bio": user.get("bio", ""),
        "avatar_data": user.get("avatar_data", ""),
        "role": user["role"],
        "created_at": user.get("created_at", ""),
        "email_verified": bool(user.get("email_verified", False)),
        "auth_provider": user.get("auth_provider", "local"),
        "google_connected": bool(user.get("google_sub")) or user.get("auth_provider") == "google",
        "preferences": _normalize_preferences(user.get("preferences")),
        "active_sessions": [
            {
                "session_id": s["session_id"],
                "remember_me": s["remember_me"],
                "created_at": s["created_at"],
                "expires_at": s["expires_at"],
                "is_current": s["session_id"] == current_session_id,
            }
            for s in sessions
        ],
    }


@router.get("")
def get_profile(user: Dict[str, Any] = Depends(get_current_user)):
    return _serialize_profile(user, current_session_id=user.get("session_id"))


@router.patch("")
def update_profile(payload: ProfileUpdatePayload, user: Dict[str, Any] = Depends(get_current_user)):
    clean_phone = payload.phone.strip()
    if clean_phone and not PHONE_REGEX.match(clean_phone):
        raise HTTPException(
            status_code=422,
            detail="Enter a valid optional phone number (7–20 digits/characters such as +1 555-0199) or leave it blank.",
        )

    new_email: Optional[str] = None
    verification_sent = False
    if payload.email is not None:
        candidate_email = payload.email.strip().lower()
        if not EMAIL_REGEX.match(candidate_email):
            raise HTTPException(status_code=422, detail="Enter a valid email address.")
        if candidate_email != user["email"]:
            if not email_service.is_configured():
                raise HTTPException(
                    status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                    detail="SMTP email delivery must be configured before changing your email address so ownership of the new address can be verified.",
                )
            full_auth = auth_store.get_user_by_email(user["email"])
            if full_auth and full_auth.get("password_hash"):
                if not payload.current_password or not verify_password(payload.current_password, full_auth["password_hash"]):
                    raise HTTPException(
                        status_code=status.HTTP_401_UNAUTHORIZED,
                        detail="Current password is required to change your email address.",
                    )
            conflict = auth_store.get_user_by_email(candidate_email)
            if conflict and conflict["user_id"] != user["user_id"]:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="That email address is already associated with another account.",
                )
            new_email = candidate_email

    updated = auth_store.update_user_profile(
        user["user_id"],
        full_name=payload.full_name,
        phone=clean_phone,
        job_title=payload.job_title,
        company=payload.company,
        department=payload.department,
        designation=payload.designation,
        location=payload.location,
        bio=payload.bio,
        preferences=payload.preferences.model_dump(),
        new_email=new_email,
    )
    if not updated:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Account not found.")

    if new_email is not None:
        raw_token = generate_token(32)
        expires_at = (
            datetime.now(timezone.utc) + timedelta(minutes=settings.EMAIL_TOKEN_EXPIRE_MINUTES)
        ).isoformat()
        auth_store.save_auth_token(hash_token(raw_token), user["user_id"], "verify_email", expires_at)
        verify_url = f"{settings.FRONTEND_BASE_URL.rstrip('/')}/verify-email.html?token={raw_token}"
        try:
            email_service.send_verification_email(
                new_email, updated["full_name"], verify_url, settings.EMAIL_TOKEN_EXPIRE_MINUTES
            )
            verification_sent = True
        except Exception:
            logger.exception("SMTP verification failed on email change")
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail="Email updated in unverified state, but verification delivery failed.",
            )

    out = _serialize_profile(updated, current_session_id=user.get("session_id"))
    out["email_verification_sent"] = verification_sent
    return out


@router.post("/avatar")
async def upload_profile_avatar(
    file: UploadFile = File(...),
    user: Dict[str, Any] = Depends(get_current_user),
):
    raw = await file.read()
    if not raw:
        raise HTTPException(status_code=422, detail="Please select an image file.")
    if len(raw) > MAX_AVATAR_BYTES:
        raise HTTPException(status_code=422, detail="Profile image must be 350 KB or smaller.")

    mime: Optional[str] = None
    if raw.startswith(b"\x89PNG\r\n\x1a\n"):
        mime = "image/png"
    elif raw.startswith(b"\xff\xd8\xff"):
        mime = "image/jpeg"
    elif raw.startswith(b"RIFF") and b"WEBP" in raw[:16]:
        mime = "image/webp"

    if not mime:
        raise HTTPException(status_code=422, detail="Supported profile images are PNG, JPEG, or WebP.")

    data_url = f"data:{mime};base64,{base64.b64encode(raw).decode('ascii')}"
    updated = auth_store.update_user_avatar(user["user_id"], data_url)
    return _serialize_profile(updated, current_session_id=user.get("session_id"))


@router.delete("/avatar")
def remove_profile_avatar(user: Dict[str, Any] = Depends(get_current_user)):
    updated = auth_store.update_user_avatar(user["user_id"], "")
    return _serialize_profile(updated, current_session_id=user.get("session_id"))


@router.get("/sessions")
def list_sessions(user: Dict[str, Any] = Depends(get_current_user)):
    sessions = auth_store.list_active_auth_sessions(user["user_id"])
    return {
        "sessions": [
            {
                "session_id": s["session_id"],
                "remember_me": s["remember_me"],
                "created_at": s["created_at"],
                "expires_at": s["expires_at"],
                "is_current": s["session_id"] == user.get("session_id"),
            }
            for s in sessions
        ]
    }


@router.post("/sessions/revoke-others")
def revoke_other_sessions(user: Dict[str, Any] = Depends(get_current_user)):
    count = auth_store.revoke_other_user_sessions(user["user_id"], user.get("session_id", ""))
    return {"revoked_count": count, "message": f"Signed out of {count} other active session(s)."}


@router.get("/export")
def export_my_account_data(user: Dict[str, Any] = Depends(get_current_user)):
    # Deliberately exports ONLY the authenticated user's own account & profile data,
    # never candidate resumes or screening session payloads.
    profile_payload = _serialize_profile(user, current_session_id=user.get("session_id"))
    body = json.dumps(
        {
            "exported_at": datetime.now(timezone.utc).isoformat(),
            "account_profile": profile_payload,
        },
        indent=2,
    )
    return Response(
        content=body,
        media_type="application/json",
        headers={"Content-Disposition": 'attachment; filename="NexusHire_Account_Data.json"'},
    )


@router.delete("")
def delete_my_account(
    payload: DeleteAccountPayload,
    response: Response,
    user: Dict[str, Any] = Depends(get_current_user),
):
    if payload.confirm_text.strip() != "DELETE":
        raise HTTPException(status_code=422, detail='Type DELETE exactly to confirm account removal.')

    full_auth = auth_store.get_user_by_email(user["email"])
    if full_auth and full_auth.get("password_hash"):
        if not payload.current_password or not verify_password(payload.current_password, full_auth["password_hash"]):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Current password is required to delete your account.",
            )

    auth_store.delete_user_account(user["user_id"])
    response.delete_cookie(key=ACCESS_COOKIE, path="/")
    response.delete_cookie(key=REFRESH_COOKIE, path="/")
    response.delete_cookie(key=CSRF_COOKIE, path="/")
    return {"deleted": True, "message": "Your Nexus Hire account and personal data have been permanently deleted."}
