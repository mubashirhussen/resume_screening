from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from src.api.routes.auth import auth_store
from src.core.rate_limit import rate_limiter
from src.core.security import create_access_token, hash_password, hash_token
from src.main import app


@pytest.fixture(autouse=True)
def _reset_rate_limiter():
    rate_limiter.reset()
    yield
    rate_limiter.reset()


def create_verified_user_headers(role: str = "recruiter", email_prefix: str = "user") -> dict:
    user_id = uuid4().hex[:12]
    email = f"{email_prefix}_{user_id}@nexushire.test"
    auth_store.create_user(
        user_id=user_id,
        full_name=f"Test {role.title()}",
        email=email,
        password_hash=hash_password("StrongPass123!"),
        role=role,
        email_verified=True,
        auth_provider="local",
        terms_accepted_at=datetime.now(timezone.utc).isoformat(),
    )
    sid = uuid4().hex[:16]
    auth_store.create_auth_session(
        session_id=sid,
        user_id=user_id,
        refresh_token_hash=hash_token(uuid4().hex),
        remember_me=False,
        expires_at=(datetime.now(timezone.utc) + timedelta(days=1)).isoformat(),
    )
    token = create_access_token({"sub": user_id, "sid": sid, "role": role, "email": email})
    return {"Authorization": f"Bearer {token}"}, user_id


@pytest.fixture()
def recruiter_headers():
    headers, _ = create_verified_user_headers(role="recruiter", email_prefix="recruiter")
    return headers


@pytest.fixture()
def client():
    return TestClient(app)
