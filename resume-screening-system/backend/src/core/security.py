import base64
import hashlib
import hmac
import json
import re
import secrets
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Optional

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerifyMismatchError

from ..config import settings

_ARGON2_HASHER = PasswordHasher(time_cost=2, memory_cost=65536, parallelism=2)


def _b64url_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64url_decode(segment: str) -> bytes:
    padding = "=" * (-len(segment) % 4)
    return base64.urlsafe_b64decode(segment + padding)


def hash_password(password: str) -> str:
    """Hash password using Argon2id."""
    return _ARGON2_HASHER.hash(password)


def verify_password(plain_password: str, hashed_password: str) -> bool:
    """Verify password against Argon2id hash (with legacy PBKDF2 migration compatibility)."""
    if not hashed_password:
        return False
    if hashed_password.startswith("$argon2"):
        try:
            return _ARGON2_HASHER.verify(hashed_password, plain_password)
        except (VerifyMismatchError, InvalidHashError):
            return False
    try:
        scheme, salt, expected_hex = hashed_password.split("$", 2)
        if scheme != "pbkdf2_sha256":
            return False
        dk = hashlib.pbkdf2_hmac("sha256", plain_password.encode("utf-8"), salt.encode("ascii"), 120_000)
        return hmac.compare_digest(dk.hex(), expected_hex)
    except Exception:
        return False


def validate_password_strength(password: str) -> Optional[str]:
    violations = []
    if len(password) < 8:
        violations.append("at least 8 characters")
    if not re.search(r"[A-Z]", password):
        violations.append("an uppercase letter (A-Z)")
    if not re.search(r"[a-z]", password):
        violations.append("a lowercase letter (a-z)")
    if not re.search(r"\d", password):
        violations.append("a number (0-9)")
    if not re.search(r"[^A-Za-z0-9\s]", password):
        violations.append("a special character (e.g. !@#$%^&*)")
    if violations:
        return "Incorrect password: missing " + ", ".join(violations) + "."
    return None


def generate_token(nbytes: int = 32) -> str:
    return secrets.token_urlsafe(nbytes)


def hash_token(raw_token: str) -> str:
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def create_access_token(data: Dict[str, Any], expires_delta: Optional[timedelta] = None) -> str:
    """Create a short-lived HS256-signed JWT."""
    header = {"alg": "HS256", "typ": "JWT"}
    expire = datetime.now(timezone.utc) + (
        expires_delta or timedelta(minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES)
    )
    payload = {**data, "exp": int(expire.timestamp())}

    header_b64 = _b64url_encode(json.dumps(header, separators=(",", ":")).encode("utf-8"))
    payload_b64 = _b64url_encode(json.dumps(payload, separators=(",", ":")).encode("utf-8"))
    signing_input = f"{header_b64}.{payload_b64}".encode("ascii")
    sig = hmac.new(settings.SECRET_KEY.encode("utf-8"), signing_input, hashlib.sha256).digest()
    return f"{header_b64}.{payload_b64}.{_b64url_encode(sig)}"


def decode_access_token(token: str) -> Dict[str, Any]:
    """Verify HS256 JWT signature and expiration; return {} if invalid."""
    try:
        parts = token.split(".")
        if len(parts) != 3:
            return {}
        header_b64, payload_b64, sig_b64 = parts
        signing_input = f"{header_b64}.{payload_b64}".encode("ascii")
        expected_sig = hmac.new(settings.SECRET_KEY.encode("utf-8"), signing_input, hashlib.sha256).digest()
        if not hmac.compare_digest(_b64url_decode(sig_b64), expected_sig):
            return {}
        payload = json.loads(_b64url_decode(payload_b64).decode("utf-8"))
        exp = payload.get("exp")
        if exp is None or int(datetime.now(timezone.utc).timestamp()) > int(exp):
            return {}
        return payload
    except Exception:
        return {}
