import json
import os
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

from ..config import settings

try:
    import psycopg
    from psycopg.rows import dict_row
except ImportError:  # pragma: no cover
    psycopg = None  # type: ignore[assignment]
    dict_row = None  # type: ignore[assignment]


class _DbConnection:
    """Thin DB-API wrapper unifying SQLite (local/tests) and PostgreSQL (Neon/Vercel)."""

    def __init__(self, conn: Any, is_postgres: bool):
        self._conn = conn
        self.is_postgres = is_postgres

    def __enter__(self) -> "_DbConnection":
        self._conn.__enter__()
        return self

    def __exit__(self, exc_type: Any, exc_val: Any, exc_tb: Any) -> Any:
        try:
            return self._conn.__exit__(exc_type, exc_val, exc_tb)
        finally:
            if not self.is_postgres:
                self._conn.close()

    def execute(self, sql: str, params: Sequence[Any] = ()) -> Any:
        if not self.is_postgres:
            return self._conn.execute(sql, params)
        query = sql.replace("?", "%s")
        if params:
            return self._conn.execute(query, params)
        return self._conn.execute(query)

    def executescript(self, script: str) -> None:
        if not self.is_postgres:
            self._conn.executescript(script)
            return
        for stmt in script.split(";"):
            cleaned = stmt.strip()
            if cleaned:
                self._conn.execute(cleaned)


def _resolve_postgres_url(db_path: str, explicit_url: Optional[str] = None) -> Optional[str]:
    candidates = [explicit_url] if explicit_url else []
    if not explicit_url and str(db_path) == str(settings.SCREENING_DB_PATH):
        candidates.extend(
            [
                os.environ.get("POSTGRES_URL"),
                settings.POSTGRES_URL,
                os.environ.get("DATABASE_URL"),
                settings.DATABASE_URL,
            ]
        )
    for url in candidates:
        clean = (url or "").strip()
        if clean.startswith("postgres://") or clean.startswith("postgresql://"):
            if clean.startswith("postgres://"):
                return "postgresql://" + clean[len("postgres://") :]
            return clean
    return None


class ScreeningStore:
    """SQLite & PostgreSQL persistence for users, auth tokens/sessions, batches, jobs, and screening runs."""

    def __init__(self, db_path: str, database_url: Optional[str] = None):
        self.postgres_url = _resolve_postgres_url(db_path, database_url)
        self.is_postgres = bool(self.postgres_url)
        self.db_path = Path(db_path)
        if not self.is_postgres:
            self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    def _connect(self) -> _DbConnection:
        if self.is_postgres:
            if psycopg is None:  # pragma: no cover
                raise RuntimeError("psycopg is required for PostgreSQL connections.")
            conn = psycopg.connect(self.postgres_url, row_factory=dict_row)
            return _DbConnection(conn, is_postgres=True)
        conn = sqlite3.connect(str(self.db_path), check_same_thread=False)
        conn.row_factory = sqlite3.Row
        return _DbConnection(conn, is_postgres=False)

    @staticmethod
    def _ensure_columns(conn: _DbConnection, table: str, columns: Dict[str, str]) -> None:
        if conn.is_postgres:
            rows = conn.execute(
                "SELECT column_name FROM information_schema.columns WHERE table_schema = 'public' AND table_name = ?",
                (table,),
            ).fetchall()
            existing = {row["column_name"] for row in rows}
            for col, col_def in columns.items():
                if col not in existing:
                    conn.execute(f"ALTER TABLE {table} ADD COLUMN IF NOT EXISTS {col} {col_def}")
            return

        existing = {row["name"] for row in conn.execute(f"PRAGMA table_info({table})").fetchall()}
        for col, col_def in columns.items():
            if col not in existing:
                conn.execute(f"ALTER TABLE {table} ADD COLUMN {col} {col_def}")

    def _init_schema(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS upload_batches (
                    batch_id TEXT PRIMARY KEY,
                    owner_user_id TEXT,
                    total_uploaded INTEGER NOT NULL,
                    candidates_json TEXT NOT NULL,
                    skipped_json TEXT NOT NULL,
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                );
                CREATE TABLE IF NOT EXISTS submitted_jobs (
                    job_id TEXT PRIMARY KEY,
                    owner_user_id TEXT,
                    job_description TEXT NOT NULL,
                    required_skills_json TEXT NOT NULL,
                    keyword_weight REAL NOT NULL,
                    semantic_weight REAL NOT NULL,
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                );
                CREATE TABLE IF NOT EXISTS screening_sessions (
                    session_id TEXT PRIMARY KEY,
                    owner_user_id TEXT,
                    job_description TEXT NOT NULL,
                    required_skills_json TEXT NOT NULL,
                    keyword_weight REAL NOT NULL,
                    semantic_weight REAL NOT NULL,
                    scoring_backend TEXT NOT NULL,
                    total_uploaded INTEGER NOT NULL,
                    processed_count INTEGER NOT NULL,
                    skipped_count INTEGER NOT NULL,
                    ranked_json TEXT NOT NULL,
                    skipped_json TEXT NOT NULL,
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                );
                CREATE TABLE IF NOT EXISTS users (
                    user_id TEXT PRIMARY KEY,
                    full_name TEXT NOT NULL DEFAULT '',
                    username TEXT NOT NULL,
                    email TEXT UNIQUE NOT NULL,
                    password_hash TEXT,
                    role TEXT NOT NULL DEFAULT 'recruiter',
                    email_verified INTEGER NOT NULL DEFAULT 0,
                    auth_provider TEXT NOT NULL DEFAULT 'local',
                    google_sub TEXT,
                    terms_accepted_at TEXT,
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                );
                CREATE TABLE IF NOT EXISTS auth_tokens (
                    token_hash TEXT PRIMARY KEY,
                    user_id TEXT NOT NULL,
                    purpose TEXT NOT NULL,
                    expires_at TEXT NOT NULL,
                    used_at TEXT,
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                );
                CREATE TABLE IF NOT EXISTS auth_sessions (
                    session_id TEXT PRIMARY KEY,
                    user_id TEXT NOT NULL,
                    refresh_token_hash TEXT NOT NULL,
                    remember_me INTEGER NOT NULL DEFAULT 0,
                    expires_at TEXT NOT NULL,
                    revoked_at TEXT,
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                );
                CREATE TABLE IF NOT EXISTS job_postings (
                    posting_id TEXT PRIMARY KEY,
                    owner_user_id TEXT NOT NULL,
                    owner_name TEXT NOT NULL DEFAULT '',
                    title TEXT NOT NULL,
                    department TEXT NOT NULL DEFAULT 'General',
                    job_description TEXT NOT NULL,
                    required_skills_json TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'open',
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                );
                CREATE TABLE IF NOT EXISTS job_applications (
                    application_id TEXT PRIMARY KEY,
                    posting_id TEXT NOT NULL,
                    applicant_user_id TEXT NOT NULL,
                    applicant_name TEXT NOT NULL,
                    applicant_email TEXT NOT NULL,
                    resume_filename TEXT NOT NULL,
                    parsed_candidate_json TEXT NOT NULL,
                    ai_match_score REAL NOT NULL,
                    predicted_role TEXT NOT NULL,
                    matched_skills_json TEXT NOT NULL,
                    missing_skills_json TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'applied',
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    UNIQUE(posting_id, applicant_user_id)
                );
                CREATE TABLE IF NOT EXISTS saved_jobs (
                    applicant_user_id TEXT NOT NULL,
                    posting_id TEXT NOT NULL,
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    PRIMARY KEY (applicant_user_id, posting_id)
                );
                """
            )
            self._ensure_columns(conn, "upload_batches", {"owner_user_id": "TEXT"})
            self._ensure_columns(conn, "submitted_jobs", {"owner_user_id": "TEXT"})
            self._ensure_columns(
                conn,
                "screening_sessions",
                {
                    "owner_user_id": "TEXT",
                    "meta_json": "TEXT NOT NULL DEFAULT '{}'",
                },
            )
            self._ensure_columns(
                conn,
                "users",
                {
                    "full_name": "TEXT NOT NULL DEFAULT ''",
                    "role": "TEXT NOT NULL DEFAULT 'recruiter'",
                    "email_verified": "INTEGER NOT NULL DEFAULT 0",
                    "auth_provider": "TEXT NOT NULL DEFAULT 'local'",
                    "google_sub": "TEXT",
                    "terms_accepted_at": "TEXT",
                    "phone": "TEXT NOT NULL DEFAULT ''",
                    "job_title": "TEXT NOT NULL DEFAULT ''",
                    "company": "TEXT NOT NULL DEFAULT ''",
                    "department": "TEXT NOT NULL DEFAULT ''",
                    "designation": "TEXT NOT NULL DEFAULT ''",
                    "location": "TEXT NOT NULL DEFAULT ''",
                    "bio": "TEXT NOT NULL DEFAULT ''",
                    "avatar_data": "TEXT NOT NULL DEFAULT ''",
                    "preferences_json": "TEXT NOT NULL DEFAULT '{}'",
                    "terms_version": "TEXT NOT NULL DEFAULT '1.0'",
                },
            )
            self._ensure_columns(
                conn,
                "job_postings",
                {
                    "company_name": "TEXT NOT NULL DEFAULT ''",
                    "company_logo": "TEXT NOT NULL DEFAULT ''",
                    "employment_type": "TEXT NOT NULL DEFAULT 'Full-Time'",
                    "experience_level": "TEXT NOT NULL DEFAULT ''",
                    "vacancies": "INTEGER NOT NULL DEFAULT 1",
                    "country": "TEXT NOT NULL DEFAULT ''",
                    "state": "TEXT NOT NULL DEFAULT ''",
                    "city": "TEXT NOT NULL DEFAULT ''",
                    "work_mode": "TEXT NOT NULL DEFAULT 'Remote'",
                    "overview": "TEXT NOT NULL DEFAULT ''",
                    "responsibilities": "TEXT NOT NULL DEFAULT ''",
                    "required_qualifications": "TEXT NOT NULL DEFAULT ''",
                    "preferred_qualifications": "TEXT NOT NULL DEFAULT ''",
                    "preferred_skills_json": "TEXT NOT NULL DEFAULT '[]'",
                    "salary_range": "TEXT NOT NULL DEFAULT ''",
                    "benefits": "TEXT NOT NULL DEFAULT ''",
                    "company_website": "TEXT NOT NULL DEFAULT ''",
                    "apply_url": "TEXT NOT NULL DEFAULT ''",
                    "contact_email": "TEXT NOT NULL DEFAULT ''",
                    "application_deadline": "TEXT NOT NULL DEFAULT ''",
                    "additional_instructions": "TEXT NOT NULL DEFAULT ''",
                    "updated_at": "TEXT NOT NULL DEFAULT ''",
                },
            )
            self._ensure_columns(
                conn,
                "job_applications",
                {
                    "cover_letter": "TEXT NOT NULL DEFAULT ''",
                    "recruiter_notes": "TEXT NOT NULL DEFAULT ''",
                    "resume_data_b64": "TEXT NOT NULL DEFAULT ''",
                    "resume_mime": "TEXT NOT NULL DEFAULT ''",
                    "updated_at": "TEXT NOT NULL DEFAULT ''",
                },
            )
            # Legacy SQLite users table had `password_hash TEXT NOT NULL`, which blocks
            # OAuth-only accounts that have no local password. Rebuild table if needed.
            if not conn.is_postgres:
                user_cols = {row["name"]: row for row in conn.execute("PRAGMA table_info(users)").fetchall()}
                pw_col = user_cols.get("password_hash")
                if pw_col and pw_col["notnull"]:
                    conn.executescript(
                        """
                        CREATE TABLE users_migrated (
                            user_id TEXT PRIMARY KEY,
                            full_name TEXT NOT NULL DEFAULT '',
                            username TEXT NOT NULL,
                            email TEXT UNIQUE NOT NULL,
                            password_hash TEXT,
                            role TEXT NOT NULL DEFAULT 'recruiter',
                            email_verified INTEGER NOT NULL DEFAULT 0,
                            auth_provider TEXT NOT NULL DEFAULT 'local',
                            google_sub TEXT,
                            terms_accepted_at TEXT,
                            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                        );
                        INSERT INTO users_migrated (
                            user_id, full_name, username, email, password_hash, role,
                            email_verified, auth_provider, google_sub, terms_accepted_at, created_at
                        )
                        SELECT
                            user_id,
                            COALESCE(NULLIF(full_name, ''), username, ''),
                            username,
                            email,
                            password_hash,
                            COALESCE(role, 'recruiter'),
                            COALESCE(email_verified, 0),
                            COALESCE(auth_provider, 'local'),
                            google_sub,
                            terms_accepted_at,
                            created_at
                        FROM users;
                        DROP TABLE users;
                        ALTER TABLE users_migrated RENAME TO users;
                        """
                    )

    # ---------------- Batches, Jobs, Screening Sessions ----------------
    def save_batch(
        self,
        batch_id: str,
        total_uploaded: int,
        candidates: List[Dict],
        skipped_files: List[Dict],
        owner_user_id: Optional[str] = None,
    ) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO upload_batches
                (batch_id, owner_user_id, total_uploaded, candidates_json, skipped_json)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT (batch_id) DO UPDATE SET
                    owner_user_id = excluded.owner_user_id,
                    total_uploaded = excluded.total_uploaded,
                    candidates_json = excluded.candidates_json,
                    skipped_json = excluded.skipped_json
                """,
                (batch_id, owner_user_id, total_uploaded, json.dumps(candidates), json.dumps(skipped_files)),
            )

    def get_batch(self, batch_id: str) -> Optional[Dict[str, Any]]:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT owner_user_id, total_uploaded, candidates_json, skipped_json FROM upload_batches WHERE batch_id = ?",
                (batch_id,),
            ).fetchone()
        if not row:
            return None
        return {
            "owner_user_id": row["owner_user_id"],
            "total_uploaded": row["total_uploaded"],
            "candidates": json.loads(row["candidates_json"]),
            "skipped_files": json.loads(row["skipped_json"]),
        }

    def save_job(self, job: Dict[str, Any]) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO submitted_jobs
                (job_id, owner_user_id, job_description, required_skills_json, keyword_weight, semantic_weight)
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT (job_id) DO UPDATE SET
                    owner_user_id = excluded.owner_user_id,
                    job_description = excluded.job_description,
                    required_skills_json = excluded.required_skills_json,
                    keyword_weight = excluded.keyword_weight,
                    semantic_weight = excluded.semantic_weight
                """,
                (
                    job["job_id"],
                    job.get("owner_user_id"),
                    job["job_description"],
                    json.dumps(job["required_skills"]),
                    job["keyword_weight"],
                    job["semantic_weight"],
                ),
            )

    def get_job(self, job_id: str) -> Optional[Dict[str, Any]]:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT job_id, owner_user_id, job_description, required_skills_json, keyword_weight, semantic_weight FROM submitted_jobs WHERE job_id = ?",
                (job_id,),
            ).fetchone()
        if not row:
            return None
        return {
            "job_id": row["job_id"],
            "owner_user_id": row["owner_user_id"],
            "job_description": row["job_description"],
            "required_skills": json.loads(row["required_skills_json"]),
            "keyword_weight": row["keyword_weight"],
            "semantic_weight": row["semantic_weight"],
        }

    def list_jobs(self, limit: int = 20, owner_user_id: Optional[str] = None) -> List[Dict[str, Any]]:
        with self._connect() as conn:
            if owner_user_id:
                rows = conn.execute(
                    """
                    SELECT job_id, owner_user_id, job_description, required_skills_json, keyword_weight, semantic_weight
                    FROM submitted_jobs WHERE owner_user_id = ? ORDER BY created_at DESC LIMIT ?
                    """,
                    (owner_user_id, limit),
                ).fetchall()
            else:
                rows = conn.execute(
                    """
                    SELECT job_id, owner_user_id, job_description, required_skills_json, keyword_weight, semantic_weight
                    FROM submitted_jobs ORDER BY created_at DESC LIMIT ?
                    """,
                    (limit,),
                ).fetchall()
        return [
            {
                "job_id": r["job_id"],
                "owner_user_id": r["owner_user_id"],
                "job_description": r["job_description"],
                "required_skills": json.loads(r["required_skills_json"]),
                "keyword_weight": r["keyword_weight"],
                "semantic_weight": r["semantic_weight"],
            }
            for r in rows
        ]

    def save_session(self, session_data: Dict[str, Any]) -> None:
        meta = {
            "target_role": session_data.get("target_role", "Not specified"),
            "preferred_skills": session_data.get("preferred_skills", []),
            "professional_qualities": session_data.get("professional_qualities", []),
            "general_expectations": session_data.get("general_expectations", []),
            "requirement_weights": session_data.get("requirement_weights", {}),
            "skills_source": session_data.get("skills_source", "required_skills_section"),
            "requirements_inferred": session_data.get("requirements_inferred", False),
            "required_qualification": session_data.get("required_qualification", "Not specified"),
            "required_experience_level": session_data.get("required_experience_level", "Not specified"),
            "jd_warnings": session_data.get("jd_warnings", []),
        }
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO screening_sessions (
                    session_id, owner_user_id, job_description, required_skills_json, keyword_weight,
                    semantic_weight, scoring_backend, total_uploaded, processed_count,
                    skipped_count, ranked_json, skipped_json, meta_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT (session_id) DO UPDATE SET
                    owner_user_id = excluded.owner_user_id,
                    job_description = excluded.job_description,
                    required_skills_json = excluded.required_skills_json,
                    keyword_weight = excluded.keyword_weight,
                    semantic_weight = excluded.semantic_weight,
                    scoring_backend = excluded.scoring_backend,
                    total_uploaded = excluded.total_uploaded,
                    processed_count = excluded.processed_count,
                    skipped_count = excluded.skipped_count,
                    ranked_json = excluded.ranked_json,
                    skipped_json = excluded.skipped_json,
                    meta_json = excluded.meta_json
                """,
                (
                    session_data["session_id"],
                    session_data.get("owner_user_id"),
                    session_data["job_description"],
                    json.dumps(session_data["required_skills"]),
                    session_data["keyword_weight"],
                    session_data["semantic_weight"],
                    session_data["scoring_backend"],
                    session_data["total_uploaded"],
                    session_data["processed_count"],
                    session_data["skipped_count"],
                    json.dumps(session_data["ranked_candidates"]),
                    json.dumps(session_data["skipped_files"]),
                    json.dumps(meta),
                ),
            )

    def get_session(self, session_id: str) -> Optional[Dict[str, Any]]:
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT session_id, owner_user_id, job_description, required_skills_json, keyword_weight,
                       semantic_weight, scoring_backend, total_uploaded, processed_count,
                       skipped_count, ranked_json, skipped_json, meta_json
                FROM screening_sessions WHERE session_id = ?
                """,
                (session_id,),
            ).fetchone()
        if not row:
            return None
        try:
            meta = json.loads(row.get("meta_json") or "{}") if isinstance(row, dict) else json.loads(row["meta_json"] or "{}")
        except Exception:
            meta = {}
        return {
            "session_id": row["session_id"],
            "owner_user_id": row["owner_user_id"],
            "job_description": row["job_description"],
            "target_role": meta.get("target_role", "Not specified"),
            "required_skills": json.loads(row["required_skills_json"]),
            "preferred_skills": meta.get("preferred_skills", []),
            "professional_qualities": meta.get("professional_qualities", []),
            "general_expectations": meta.get("general_expectations", []),
            "requirement_weights": meta.get("requirement_weights", {}),
            "skills_source": meta.get("skills_source", "required_skills_section"),
            "requirements_inferred": meta.get("requirements_inferred", False),
            "required_qualification": meta.get("required_qualification", "Not specified"),
            "required_experience_level": meta.get("required_experience_level", "Not specified"),
            "jd_warnings": meta.get("jd_warnings", []),
            "keyword_weight": row["keyword_weight"],
            "semantic_weight": row["semantic_weight"],
            "scoring_backend": row["scoring_backend"],
            "total_uploaded": row["total_uploaded"],
            "processed_count": row["processed_count"],
            "skipped_count": row["skipped_count"],
            "ranked_candidates": json.loads(row["ranked_json"]),
            "skipped_files": json.loads(row["skipped_json"]),
        }

    def list_sessions(self, limit: int = 20, owner_user_id: Optional[str] = None) -> List[Dict[str, Any]]:
        with self._connect() as conn:
            if owner_user_id:
                rows = conn.execute(
                    """
                    SELECT session_id, job_description, scoring_backend, total_uploaded,
                           processed_count, skipped_count, created_at
                    FROM screening_sessions WHERE owner_user_id = ?
                    ORDER BY created_at DESC LIMIT ?
                    """,
                    (owner_user_id, limit),
                ).fetchall()
            else:
                rows = conn.execute(
                    """
                    SELECT session_id, job_description, scoring_backend, total_uploaded,
                           processed_count, skipped_count, created_at
                    FROM screening_sessions
                    ORDER BY created_at DESC LIMIT ?
                    """,
                    (limit,),
                ).fetchall()
        out = []
        for r in rows:
            first_line = next((ln.strip("#* ") for ln in r["job_description"].splitlines() if ln.strip()), "Job Description")
            out.append(
                {
                    "session_id": r["session_id"],
                    "title_preview": first_line[:70],
                    "scoring_backend": r["scoring_backend"],
                    "total_uploaded": r["total_uploaded"],
                    "processed_count": r["processed_count"],
                    "skipped_count": r["skipped_count"],
                    "created_at": r["created_at"],
                }
            )
        return out

    def delete_session(self, session_id: str) -> bool:
        with self._connect() as conn:
            cur = conn.execute("DELETE FROM screening_sessions WHERE session_id = ?", (session_id,))
        return cur.rowcount > 0

    # ---------------- Users, Tokens, Auth Sessions ----------------
    def create_user(
        self,
        user_id: str,
        full_name: str,
        email: str,
        password_hash: Optional[str],
        role: str = "recruiter",
        email_verified: bool = False,
        auth_provider: str = "local",
        google_sub: Optional[str] = None,
        terms_accepted_at: Optional[str] = None,
        terms_version: str = "2026-12-15",
    ) -> Dict[str, Any]:
        clean_email = email.strip().lower()
        clean_name = full_name.strip()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO users (
                    user_id, full_name, username, email, password_hash, role,
                    email_verified, auth_provider, google_sub, terms_accepted_at, terms_version
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    user_id,
                    clean_name,
                    clean_name,
                    clean_email,
                    password_hash,
                    role,
                    1 if email_verified else 0,
                    auth_provider,
                    google_sub,
                    terms_accepted_at,
                    terms_version,
                ),
            )
        return {
            "user_id": user_id,
            "full_name": clean_name,
            "username": clean_name,
            "email": clean_email,
            "role": role,
            "email_verified": bool(email_verified),
            "auth_provider": auth_provider,
            "terms_accepted_at": terms_accepted_at,
            "terms_version": terms_version,
        }

    def get_user_by_email(self, email: str) -> Optional[Dict[str, Any]]:
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT user_id, full_name, username, email, password_hash, role,
                       email_verified, auth_provider, google_sub, terms_accepted_at,
                       terms_version, created_at
                FROM users WHERE email = ?
                """,
                (email.strip().lower(),),
            ).fetchone()
        if not row:
            return None
        d = dict(row)
        d["email_verified"] = bool(d["email_verified"])
        return d

    def get_user_by_id(self, user_id: str) -> Optional[Dict[str, Any]]:
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT user_id, full_name, username, email, role,
                       email_verified, auth_provider, google_sub, terms_accepted_at,
                       terms_version, created_at,
                       phone, job_title, company, department, designation,
                       location, bio, avatar_data, preferences_json
                FROM users WHERE user_id = ?
                """,
                (user_id,),
            ).fetchone()
        if not row:
            return None
        d = dict(row)
        d["email_verified"] = bool(d["email_verified"])
        try:
            d["preferences"] = json.loads(d.pop("preferences_json") or "{}")
        except Exception:
            d["preferences"] = {}
        return d

    def update_user_profile(
        self,
        user_id: str,
        *,
        full_name: str,
        phone: str = "",
        job_title: str = "",
        company: str = "",
        department: str = "",
        designation: str = "",
        location: str = "",
        bio: str = "",
        preferences: Optional[Dict[str, Any]] = None,
        new_email: Optional[str] = None,
    ) -> Optional[Dict[str, Any]]:
        clean_name = full_name.strip()
        prefs_str = json.dumps(preferences or {})
        with self._connect() as conn:
            if new_email is not None:
                conn.execute(
                    """
                    UPDATE users
                    SET full_name = ?, username = ?, email = ?, email_verified = 0,
                        phone = ?, job_title = ?, company = ?, department = ?,
                        designation = ?, location = ?, bio = ?, preferences_json = ?
                    WHERE user_id = ?
                    """,
                    (
                        clean_name,
                        clean_name,
                        new_email.strip().lower(),
                        phone.strip(),
                        job_title.strip(),
                        company.strip(),
                        department.strip(),
                        designation.strip(),
                        location.strip(),
                        bio.strip(),
                        prefs_str,
                        user_id,
                    ),
                )
            else:
                conn.execute(
                    """
                    UPDATE users
                    SET full_name = ?, username = ?, phone = ?, job_title = ?,
                        company = ?, department = ?, designation = ?, location = ?,
                        bio = ?, preferences_json = ?
                    WHERE user_id = ?
                    """,
                    (
                        clean_name,
                        clean_name,
                        phone.strip(),
                        job_title.strip(),
                        company.strip(),
                        department.strip(),
                        designation.strip(),
                        location.strip(),
                        bio.strip(),
                        prefs_str,
                        user_id,
                    ),
                )
        return self.get_user_by_id(user_id)

    def update_user_avatar(self, user_id: str, avatar_data: str) -> Optional[Dict[str, Any]]:
        with self._connect() as conn:
            conn.execute("UPDATE users SET avatar_data = ? WHERE user_id = ?", (avatar_data, user_id))
        return self.get_user_by_id(user_id)

    def mark_email_verified(self, user_id: str) -> None:
        with self._connect() as conn:
            conn.execute("UPDATE users SET email_verified = 1 WHERE user_id = ?", (user_id,))

    def update_password_hash(self, user_id: str, password_hash: str) -> None:
        with self._connect() as conn:
            conn.execute("UPDATE users SET password_hash = ? WHERE user_id = ?", (password_hash, user_id))

    def update_pending_local_user(
        self,
        user_id: str,
        *,
        full_name: str,
        password_hash: str,
        role: str,
        terms_accepted_at: str,
    ) -> Optional[Dict[str, Any]]:
        clean_name = full_name.strip()
        with self._connect() as conn:
            conn.execute(
                """
                UPDATE users
                SET full_name = ?, username = ?, password_hash = ?, role = ?, terms_accepted_at = ?
                WHERE user_id = ? AND email_verified = 0 AND auth_provider = 'local'
                """,
                (clean_name, clean_name, password_hash, role, terms_accepted_at, user_id),
            )
        return self.get_user_by_email((self.get_user_by_id(user_id) or {}).get("email", ""))

    def update_user_full_name(self, user_id: str, full_name: str) -> Optional[Dict[str, Any]]:
        clean = full_name.strip()
        with self._connect() as conn:
            conn.execute(
                "UPDATE users SET full_name = ?, username = ? WHERE user_id = ?",
                (clean, clean, user_id),
            )
        return self.get_user_by_id(user_id)

    def upgrade_unverified_local_to_google(self, user_id: str, full_name: str, google_sub: str) -> None:
        now_iso = datetime.now(timezone.utc).isoformat()
        with self._connect() as conn:
            conn.execute(
                """
                UPDATE users
                SET full_name = ?, username = ?, password_hash = NULL,
                    email_verified = 1, auth_provider = 'google', google_sub = ?,
                    terms_accepted_at = COALESCE(terms_accepted_at, ?)
                WHERE user_id = ?
                """,
                (full_name.strip(), full_name.strip(), google_sub, now_iso, user_id),
            )

    def link_google_sub(self, user_id: str, google_sub: str) -> None:
        with self._connect() as conn:
            conn.execute("UPDATE users SET google_sub = ? WHERE user_id = ?", (google_sub, user_id))

    def delete_user(self, user_id: str) -> None:
        with self._connect() as conn:
            conn.execute("DELETE FROM auth_tokens WHERE user_id = ?", (user_id,))
            conn.execute("DELETE FROM auth_sessions WHERE user_id = ?", (user_id,))
            conn.execute("DELETE FROM users WHERE user_id = ?", (user_id,))

    def save_auth_token(self, token_hash: str, user_id: str, purpose: str, expires_at: str) -> None:
        with self._connect() as conn:
            conn.execute(
                "UPDATE auth_tokens SET used_at = ? WHERE user_id = ? AND purpose = ? AND used_at IS NULL",
                (datetime.now(timezone.utc).isoformat(), user_id, purpose),
            )
            conn.execute(
                """
                INSERT INTO auth_tokens (token_hash, user_id, purpose, expires_at)
                VALUES (?, ?, ?, ?)
                """,
                (token_hash, user_id, purpose, expires_at),
            )

    def consume_auth_token(self, token_hash: str, purpose: str) -> Optional[str]:
        now = datetime.now(timezone.utc)
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT user_id, expires_at, used_at FROM auth_tokens
                WHERE token_hash = ? AND purpose = ?
                """,
                (token_hash, purpose),
            ).fetchone()
            if not row or row["used_at"] is not None:
                return None
            exp = datetime.fromisoformat(row["expires_at"])
            if exp.tzinfo is None:
                exp = exp.replace(tzinfo=timezone.utc)
            if now > exp:
                return None
            conn.execute(
                "UPDATE auth_tokens SET used_at = ? WHERE token_hash = ?",
                (now.isoformat(), token_hash),
            )
            return row["user_id"]

    def create_auth_session(
        self,
        session_id: str,
        user_id: str,
        refresh_token_hash: str,
        remember_me: bool,
        expires_at: str,
    ) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO auth_sessions (session_id, user_id, refresh_token_hash, remember_me, expires_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (session_id, user_id, refresh_token_hash, 1 if remember_me else 0, expires_at),
            )

    def get_active_auth_session(self, session_id: str) -> Optional[Dict[str, Any]]:
        now = datetime.now(timezone.utc)
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT session_id, user_id, refresh_token_hash, remember_me, expires_at, revoked_at
                FROM auth_sessions WHERE session_id = ?
                """,
                (session_id,),
            ).fetchone()
        if not row or row["revoked_at"] is not None:
            return None
        exp = datetime.fromisoformat(row["expires_at"])
        if exp.tzinfo is None:
            exp = exp.replace(tzinfo=timezone.utc)
        if now > exp:
            return None
        return dict(row)

    def revoke_auth_session(self, session_id: str) -> None:
        with self._connect() as conn:
            conn.execute(
                "UPDATE auth_sessions SET revoked_at = ? WHERE session_id = ?",
                (datetime.now(timezone.utc).isoformat(), session_id),
            )

    def revoke_all_user_sessions(self, user_id: str) -> None:
        with self._connect() as conn:
            conn.execute(
                "UPDATE auth_sessions SET revoked_at = ? WHERE user_id = ? AND revoked_at IS NULL",
                (datetime.now(timezone.utc).isoformat(), user_id),
            )

    def list_active_auth_sessions(self, user_id: str) -> List[Dict[str, Any]]:
        now = datetime.now(timezone.utc)
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT session_id, remember_me, expires_at, created_at
                FROM auth_sessions
                WHERE user_id = ? AND revoked_at IS NULL
                ORDER BY created_at DESC
                """,
                (user_id,),
            ).fetchall()
        active: List[Dict[str, Any]] = []
        for row in rows:
            exp = datetime.fromisoformat(row["expires_at"])
            if exp.tzinfo is None:
                exp = exp.replace(tzinfo=timezone.utc)
            if exp > now:
                active.append(
                    {
                        "session_id": row["session_id"],
                        "remember_me": bool(row["remember_me"]),
                        "expires_at": row["expires_at"],
                        "created_at": row["created_at"],
                    }
                )
        return active

    def revoke_other_user_sessions(self, user_id: str, keep_session_id: str) -> int:
        with self._connect() as conn:
            cur = conn.execute(
                """
                UPDATE auth_sessions SET revoked_at = ?
                WHERE user_id = ? AND session_id != ? AND revoked_at IS NULL
                """,
                (datetime.now(timezone.utc).isoformat(), user_id, keep_session_id),
            )
            return cur.rowcount

    def delete_user_account(self, user_id: str) -> None:
        with self._connect() as conn:
            conn.execute("DELETE FROM auth_tokens WHERE user_id = ?", (user_id,))
            conn.execute("DELETE FROM auth_sessions WHERE user_id = ?", (user_id,))
            conn.execute("DELETE FROM job_applications WHERE applicant_user_id = ?", (user_id,))
            conn.execute(
                "DELETE FROM job_applications WHERE posting_id IN (SELECT posting_id FROM job_postings WHERE owner_user_id = ?)",
                (user_id,),
            )
            conn.execute("DELETE FROM job_postings WHERE owner_user_id = ?", (user_id,))
            conn.execute("DELETE FROM screening_sessions WHERE owner_user_id = ?", (user_id,))
            conn.execute("DELETE FROM submitted_jobs WHERE owner_user_id = ?", (user_id,))
            conn.execute("DELETE FROM upload_batches WHERE owner_user_id = ?", (user_id,))
            conn.execute("DELETE FROM users WHERE user_id = ?", (user_id,))

    # ---------------- Recruiter Job Postings & Applicant Submissions ----------------
    @staticmethod
    def _decode_job_posting(row: Any) -> Dict[str, Any]:
        d = dict(row)
        d["required_skills"] = json.loads(d.pop("required_skills_json", "[]") or "[]")
        d["preferred_skills"] = json.loads(d.pop("preferred_skills_json", "[]") or "[]")
        loc_parts = [p for p in (d.get("city", ""), d.get("state", ""), d.get("country", "")) if str(p).strip()]
        d["location"] = ", ".join(loc_parts) if loc_parts else (d.get("work_mode") or "Remote")
        return d

    def create_job_posting(
        self,
        posting_id: str,
        owner_user_id: str,
        owner_name: str,
        title: str,
        department: str,
        job_description: str,
        required_skills: List[str],
        status: str = "open",
        *,
        company_name: str = "",
        company_logo: str = "",
        employment_type: str = "Full-Time",
        experience_level: str = "",
        vacancies: int = 1,
        country: str = "",
        state: str = "",
        city: str = "",
        work_mode: str = "Remote",
        overview: str = "",
        responsibilities: str = "",
        required_qualifications: str = "",
        preferred_qualifications: str = "",
        preferred_skills: Optional[List[str]] = None,
        salary_range: str = "",
        benefits: str = "",
        company_website: str = "",
        apply_url: str = "",
        contact_email: str = "",
        application_deadline: str = "",
        additional_instructions: str = "",
    ) -> Dict[str, Any]:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO job_postings (
                    posting_id, owner_user_id, owner_name, title, department,
                    job_description, required_skills_json, status,
                    company_name, company_logo, employment_type, experience_level, vacancies,
                    country, state, city, work_mode, overview, responsibilities,
                    required_qualifications, preferred_qualifications, preferred_skills_json,
                    salary_range, benefits, company_website, apply_url, contact_email,
                    application_deadline, additional_instructions
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    posting_id,
                    owner_user_id,
                    owner_name,
                    title.strip(),
                    department.strip() or "General",
                    job_description.strip(),
                    json.dumps(required_skills or []),
                    status,
                    company_name.strip(),
                    company_logo.strip(),
                    employment_type.strip() or "Full-Time",
                    experience_level.strip(),
                    max(1, int(vacancies or 1)),
                    country.strip(),
                    state.strip(),
                    city.strip(),
                    work_mode.strip() or "Remote",
                    overview.strip(),
                    responsibilities.strip(),
                    required_qualifications.strip(),
                    preferred_qualifications.strip(),
                    json.dumps(preferred_skills or []),
                    salary_range.strip(),
                    benefits.strip(),
                    company_website.strip(),
                    apply_url.strip(),
                    contact_email.strip(),
                    application_deadline.strip(),
                    additional_instructions.strip(),
                ),
            )
        return self.get_job_posting(posting_id)  # type: ignore[return-value]

    def update_job_posting(self, posting_id: str, fields: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        allowed_cols = {
            "title",
            "department",
            "job_description",
            "status",
            "company_name",
            "company_logo",
            "employment_type",
            "experience_level",
            "vacancies",
            "country",
            "state",
            "city",
            "work_mode",
            "overview",
            "responsibilities",
            "required_qualifications",
            "preferred_qualifications",
            "salary_range",
            "benefits",
            "company_website",
            "apply_url",
            "contact_email",
            "application_deadline",
            "additional_instructions",
        }
        assignments: List[str] = []
        params: List[Any] = []
        for k, v in fields.items():
            if k == "required_skills" and v is not None:
                assignments.append("required_skills_json = ?")
                params.append(json.dumps(v))
            elif k == "preferred_skills" and v is not None:
                assignments.append("preferred_skills_json = ?")
                params.append(json.dumps(v))
            elif k in allowed_cols and v is not None:
                assignments.append(f"{k} = ?")
                params.append(v.strip() if isinstance(v, str) else v)
        if not assignments:
            return self.get_job_posting(posting_id)
        assignments.append("updated_at = CURRENT_TIMESTAMP")
        params.append(posting_id)
        with self._connect() as conn:
            conn.execute(
                f"UPDATE job_postings SET {', '.join(assignments)} WHERE posting_id = ?",
                params,
            )
        return self.get_job_posting(posting_id)

    def get_job_posting(self, posting_id: str) -> Optional[Dict[str, Any]]:
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT p.*,
                       (SELECT COUNT(*) FROM job_applications a WHERE a.posting_id = p.posting_id) AS application_count
                FROM job_postings p WHERE p.posting_id = ?
                """,
                (posting_id,),
            ).fetchone()
        return self._decode_job_posting(row) if row else None

    def list_job_postings(
        self,
        status: Optional[str] = None,
        owner_user_id: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        clauses = []
        params: List[Any] = []
        if status is not None:
            clauses.append("p.status = ?")
            params.append(status)
        if owner_user_id is not None:
            clauses.append("p.owner_user_id = ?")
            params.append(owner_user_id)
        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        with self._connect() as conn:
            rows = conn.execute(
                f"""
                SELECT p.*,
                       (SELECT COUNT(*) FROM job_applications a WHERE a.posting_id = p.posting_id) AS application_count
                FROM job_postings p {where_sql}
                ORDER BY p.created_at DESC
                """,
                params,
            ).fetchall()
        return [self._decode_job_posting(row) for row in rows]

    def update_job_posting_status(self, posting_id: str, status: str) -> Optional[Dict[str, Any]]:
        with self._connect() as conn:
            conn.execute(
                "UPDATE job_postings SET status = ?, updated_at = CURRENT_TIMESTAMP WHERE posting_id = ?",
                (status, posting_id),
            )
        return self.get_job_posting(posting_id)

    def delete_job_posting(self, posting_id: str) -> bool:
        with self._connect() as conn:
            conn.execute("DELETE FROM saved_jobs WHERE posting_id = ?", (posting_id,))
            conn.execute("DELETE FROM job_applications WHERE posting_id = ?", (posting_id,))
            cur = conn.execute("DELETE FROM job_postings WHERE posting_id = ?", (posting_id,))
            return cur.rowcount > 0

    def has_applicant_applied(self, posting_id: str, applicant_user_id: str) -> bool:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT application_id FROM job_applications WHERE posting_id = ? AND applicant_user_id = ?",
                (posting_id, applicant_user_id),
            ).fetchone()
        return row is not None

    def upsert_job_application(
        self,
        application_id: str,
        posting_id: str,
        applicant_user_id: str,
        applicant_name: str,
        applicant_email: str,
        resume_filename: str,
        parsed_candidate: Dict[str, Any],
        ai_match_score: float,
        predicted_role: str,
        matched_skills: List[str],
        missing_skills: List[str],
        *,
        cover_letter: str = "",
        resume_data_b64: str = "",
        resume_mime: str = "",
        status: str = "applied",
    ) -> Dict[str, Any]:
        with self._connect() as conn:
            existing = conn.execute(
                "SELECT application_id FROM job_applications WHERE posting_id = ? AND applicant_user_id = ?",
                (posting_id, applicant_user_id),
            ).fetchone()
            target_id = existing["application_id"] if existing else application_id
            if existing:
                conn.execute(
                    """
                    UPDATE job_applications
                    SET applicant_name = ?, applicant_email = ?, resume_filename = ?,
                        parsed_candidate_json = ?, ai_match_score = ?, predicted_role = ?,
                        matched_skills_json = ?, missing_skills_json = ?, cover_letter = ?,
                        resume_data_b64 = ?, resume_mime = ?, status = ?,
                        created_at = CURRENT_TIMESTAMP, updated_at = CURRENT_TIMESTAMP
                    WHERE application_id = ?
                    """,
                    (
                        applicant_name,
                        applicant_email,
                        resume_filename,
                        json.dumps(parsed_candidate),
                        ai_match_score,
                        predicted_role,
                        json.dumps(matched_skills),
                        json.dumps(missing_skills),
                        cover_letter.strip(),
                        resume_data_b64,
                        resume_mime,
                        status,
                        target_id,
                    ),
                )
            else:
                conn.execute(
                    """
                    INSERT INTO job_applications (
                        application_id, posting_id, applicant_user_id, applicant_name, applicant_email,
                        resume_filename, parsed_candidate_json, ai_match_score, predicted_role,
                        matched_skills_json, missing_skills_json, cover_letter,
                        resume_data_b64, resume_mime, status
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        target_id,
                        posting_id,
                        applicant_user_id,
                        applicant_name,
                        applicant_email,
                        resume_filename,
                        json.dumps(parsed_candidate),
                        ai_match_score,
                        predicted_role,
                        json.dumps(matched_skills),
                        json.dumps(missing_skills),
                        cover_letter.strip(),
                        resume_data_b64,
                        resume_mime,
                        status,
                    ),
                )
        return self.get_job_application(target_id)  # type: ignore[return-value]

    @staticmethod
    def _decode_application_row(row: Any) -> Dict[str, Any]:
        d = dict(row)
        d.pop("resume_data_b64", None)
        d["parsed_candidate"] = json.loads(d.pop("parsed_candidate_json"))
        d["matched_skills"] = json.loads(d.pop("matched_skills_json"))
        d["missing_skills"] = json.loads(d.pop("missing_skills_json"))
        fb = d["parsed_candidate"].get("evaluation_feedback") or {}
        d["target_role"] = fb.get("target_role", d.get("job_title", "Not specified"))
        d["role_alignment"] = fb.get("role_alignment", "Not specified")
        d["keyword_score"] = fb.get("keyword_score", 0.0)
        d["semantic_score"] = fb.get("semantic_score", 0.0)
        d["job_match_status"] = fb.get("job_match_status", "scored")
        d["job_match_label"] = fb.get("job_match_label", f"{round(float(d.get('ai_match_score', 0.0)))}%")
        d["partial_skills"] = fb.get("partial_skills", [])
        d["additional_skills"] = fb.get("additional_skills", [])
        d["professional_qualities"] = fb.get("professional_qualities", [])
        d["score_explanation"] = fb.get("score_explanation", "")
        d["resume_gaps"] = fb.get("resume_gaps", [])
        d["matched_preferred_skills"] = fb.get("matched_preferred_skills", [])
        d["missing_preferred_skills"] = fb.get("missing_preferred_skills", [])
        d["skill_evidence"] = fb.get("skill_evidence", {})
        d["candidate_skills"] = d["parsed_candidate"].get("skills", [])
        d["candidate_experience"] = d["parsed_candidate"].get("experience_level", "")
        d["candidate_education"] = d["parsed_candidate"].get("education", "")
        return d

    _APP_PUBLIC_COLS = (
        "a.application_id, a.posting_id, a.applicant_user_id, a.applicant_name, a.applicant_email, "
        "a.resume_filename, a.parsed_candidate_json, a.ai_match_score, a.predicted_role, "
        "a.matched_skills_json, a.missing_skills_json, a.status, a.cover_letter, "
        "a.recruiter_notes, a.resume_mime, a.created_at, a.updated_at"
    )

    def get_job_application(self, application_id: str) -> Optional[Dict[str, Any]]:
        with self._connect() as conn:
            row = conn.execute(
                f"""
                SELECT {self._APP_PUBLIC_COLS},
                       p.title AS job_title, p.department AS job_department,
                       p.company_name AS company_name, p.work_mode AS work_mode,
                       p.employment_type AS employment_type, p.owner_user_id AS posting_owner_id,
                       p.application_deadline AS application_deadline
                FROM job_applications a
                JOIN job_postings p ON p.posting_id = a.posting_id
                WHERE a.application_id = ?
                """,
                (application_id,),
            ).fetchone()
        return self._decode_application_row(row) if row else None

    def get_application_resume(self, application_id: str) -> Optional[Dict[str, Any]]:
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT a.application_id, a.applicant_user_id, a.resume_filename,
                       a.resume_data_b64, a.resume_mime, p.owner_user_id AS posting_owner_id
                FROM job_applications a
                JOIN job_postings p ON p.posting_id = a.posting_id
                WHERE a.application_id = ?
                """,
                (application_id,),
            ).fetchone()
        return dict(row) if row else None

    def list_applications_for_applicant(self, applicant_user_id: str) -> List[Dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                f"""
                SELECT {self._APP_PUBLIC_COLS},
                       p.title AS job_title, p.department AS job_department,
                       p.company_name AS company_name, p.work_mode AS work_mode,
                       p.employment_type AS employment_type, p.status AS job_status,
                       p.city AS city, p.state AS state, p.country AS country,
                       p.application_deadline AS application_deadline
                FROM job_applications a
                JOIN job_postings p ON p.posting_id = a.posting_id
                WHERE a.applicant_user_id = ?
                ORDER BY a.created_at DESC
                """,
                (applicant_user_id,),
            ).fetchall()
        return [self._decode_application_row(r) for r in rows]

    def list_applications_for_posting(self, posting_id: str) -> List[Dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                f"""
                SELECT {self._APP_PUBLIC_COLS},
                       p.title AS job_title, p.department AS job_department,
                       p.company_name AS company_name, p.work_mode AS work_mode,
                       p.employment_type AS employment_type, p.owner_user_id AS posting_owner_id
                FROM job_applications a
                JOIN job_postings p ON p.posting_id = a.posting_id
                WHERE a.posting_id = ?
                ORDER BY a.ai_match_score DESC, a.created_at DESC
                """,
                (posting_id,),
            ).fetchall()
        return [self._decode_application_row(r) for r in rows]

    def list_applications_for_recruiter(self, owner_user_id: str) -> List[Dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                f"""
                SELECT {self._APP_PUBLIC_COLS},
                       p.title AS job_title, p.department AS job_department,
                       p.company_name AS company_name, p.work_mode AS work_mode,
                       p.employment_type AS employment_type, p.owner_user_id AS posting_owner_id
                FROM job_applications a
                JOIN job_postings p ON p.posting_id = a.posting_id
                WHERE p.owner_user_id = ?
                ORDER BY a.created_at DESC
                """,
                (owner_user_id,),
            ).fetchall()
        return [self._decode_application_row(r) for r in rows]

    def update_application_status(
        self,
        application_id: str,
        status: str,
        recruiter_notes: Optional[str] = None,
    ) -> Optional[Dict[str, Any]]:
        with self._connect() as conn:
            if recruiter_notes is not None:
                conn.execute(
                    "UPDATE job_applications SET status = ?, recruiter_notes = ?, updated_at = CURRENT_TIMESTAMP WHERE application_id = ?",
                    (status, recruiter_notes.strip(), application_id),
                )
            else:
                conn.execute(
                    "UPDATE job_applications SET status = ?, updated_at = CURRENT_TIMESTAMP WHERE application_id = ?",
                    (status, application_id),
                )
        return self.get_job_application(application_id)

    def save_bookmark_job(self, applicant_user_id: str, posting_id: str) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO saved_jobs (applicant_user_id, posting_id)
                VALUES (?, ?)
                ON CONFLICT (applicant_user_id, posting_id) DO NOTHING
                """,
                (applicant_user_id, posting_id),
            )

    def unsave_bookmark_job(self, applicant_user_id: str, posting_id: str) -> None:
        with self._connect() as conn:
            conn.execute(
                "DELETE FROM saved_jobs WHERE applicant_user_id = ? AND posting_id = ?",
                (applicant_user_id, posting_id),
            )

    def list_saved_job_ids(self, applicant_user_id: str) -> List[str]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT posting_id FROM saved_jobs WHERE applicant_user_id = ? ORDER BY created_at DESC",
                (applicant_user_id,),
            ).fetchall()
        return [r["posting_id"] for r in rows]

    def list_saved_jobs(self, applicant_user_id: str) -> List[Dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT p.*,
                       (SELECT COUNT(*) FROM job_applications a WHERE a.posting_id = p.posting_id) AS application_count
                FROM saved_jobs s
                JOIN job_postings p ON p.posting_id = s.posting_id
                WHERE s.applicant_user_id = ?
                ORDER BY s.created_at DESC
                """,
                (applicant_user_id,),
            ).fetchall()
        return [self._decode_job_posting(row) for row in rows]
