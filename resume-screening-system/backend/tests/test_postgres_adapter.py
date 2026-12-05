from src.config import settings
from src.repositories.screening_store import _DbConnection, _resolve_postgres_url


class _RecordingConn:
    def __init__(self):
        self.calls = []

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def execute(self, sql, params=()):
        self.calls.append((sql, params))
        return None


def test_postgres_url_resolution(monkeypatch):
    # Explicit sqlite temp path used in tests does not hijack into global Postgres URL
    assert _resolve_postgres_url("/tmp/custom_test.db") is None

    # Default DB path resolves Postgres URL from environment
    monkeypatch.setenv("POSTGRES_URL", "postgres://user:pass@ep-cool.us-east-1.aws.neon.tech/neondb?sslmode=require")
    resolved = _resolve_postgres_url(settings.SCREENING_DB_PATH)
    assert resolved == "postgresql://user:pass@ep-cool.us-east-1.aws.neon.tech/neondb?sslmode=require"


def test_postgres_placeholder_and_script_translation():
    rec = _RecordingConn()
    wrapper = _DbConnection(rec, is_postgres=True)
    wrapper.execute("SELECT * FROM users WHERE user_id = ? AND role = ?", ("u1", "recruiter"))
    assert rec.calls[-1] == ("SELECT * FROM users WHERE user_id = %s AND role = %s", ("u1", "recruiter"))

    wrapper.executescript("CREATE TABLE a (id TEXT); CREATE TABLE b (id TEXT);")
    assert rec.calls[-2][0] == "CREATE TABLE a (id TEXT)"
    assert rec.calls[-1][0] == "CREATE TABLE b (id TEXT)"
