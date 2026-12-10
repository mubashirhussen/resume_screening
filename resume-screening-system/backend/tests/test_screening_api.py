import csv
import io

from fastapi.testclient import TestClient
from reportlab.pdfgen import canvas

from src.repositories.screening_store import ScreeningStore
from src.services.ai_screening_service import AIScreeningService, normalize_skills


def _make_pdf_bytes(lines: list[str]) -> bytes:
    buf = io.BytesIO()
    c = canvas.Canvas(buf)
    y = 750
    for line in lines:
        c.drawString(72, y, line)
        y -= 20
    c.save()
    return buf.getvalue()


def test_health_and_dashboard_endpoints(client: TestClient):
    health = client.get("/api/screening/health")
    assert health.status_code == 200
    body = health.json()
    assert body["status"] == "ok"
    assert body["role_model_ready"] is True
    assert body["unique_training_profiles"] >= 150
    assert body["semantic_backend"] in {
        "tfidf-cosine-fallback",
        "sentence-transformers:all-MiniLM-L6-v2",
    }

    dash_html = client.get("/dashboard")
    assert dash_html.status_code == 200
    assert "Nexus Hire" in dash_html.text
    assert "/api/screening/screen" in dash_html.text
    assert "/api/screening/results/" in dash_html.text
    assert "/api/profile" in dash_html.text
    assert "/api/auth/logout" in dash_html.text
    assert "analyticsPanel" in dash_html.text
    assert "roleChart" in dash_html.text
    assert "missingChart" in dash_html.text
    assert "scoreSplitChart" in dash_html.text

    for route in (
        "/results",
        "/candidate-detail",
        "/job-posting",
        "/job posting",
        "/settings",
        "/profile",
        "/applicant",
        "/open-roles",
        "/my-applications",
        "/applicant/settings",
        "/applicant/profile",
    ):
        assert client.get(route, follow_redirects=False).status_code == 200

    login_html = client.get("/login")
    assert login_html.status_code == 200
    assert "Continue with Google" in login_html.text
    assert client.get("/register").status_code == 200
    assert client.get("/verify-email").status_code == 200
    assert client.get("/forgot-password").status_code == 200

    dash_css = client.get("/styles")
    assert dash_css.status_code == 200
    assert "text/css" in dash_css.headers["content-type"]
    assert client.get("/dashboard/dashboard.css").status_code == 200

    legacy_reg = client.get("/dashboard/register.html", follow_redirects=False)
    assert legacy_reg.status_code == 307
    assert legacy_reg.headers["location"] == "/register"
    legacy_verify = client.get("/dashboard/verify-email.html?token=abc", follow_redirects=False)
    assert legacy_verify.status_code == 307
    assert legacy_verify.headers["location"] == "/verify-email?token=abc"


def test_batch_screening_ranking_dedup_and_edge_cases(client: TestClient, recruiter_headers: dict):
    exact_pdf = _make_pdf_bytes(
        [
            "Candidate Alice - Senior Data Scientist",
            "Qualification: Master's in Data Science",
            "Experience: 6 years of experience",
            "Skills: Python, SQL, Machine Learning, TensorFlow, Communication",
        ]
    )
    partial_pdf = _make_pdf_bytes(
        [
            "Candidate Bob - Mid Developer",
            "Qualification: Bachelor's in Computer Science",
            "Experience: 3 years of experience",
            "Skills: Python, SQL, Pandas",
        ]
    )
    unrelated_pdf = _make_pdf_bytes(
        [
            "Candidate Carol - HR Specialist",
            "Qualification: Master's in Human Resources",
            "Experience: 7 years of experience",
            "Skills: Recruitment, HR Policies, Training",
        ]
    )
    missing_fields_pdf = _make_pdf_bytes(
        [
            "General personal statement without technical keywords or degree details.",
            "Available immediately for full-time opportunities.",
        ]
    )
    blank_scanned_pdf = _make_pdf_bytes([])
    corrupted_pdf = b"%PDF-1.4 invalid corrupted content"
    empty_pdf = b""
    unreadable_bin = bytes(range(256)) * 2

    files = [
        ("files", ("alice.pdf", exact_pdf, "application/pdf")),
        ("files", ("alice_copy.pdf", exact_pdf, "application/pdf")),
        ("files", ("bob.pdf", partial_pdf, "application/pdf")),
        ("files", ("carol.pdf", unrelated_pdf, "application/pdf")),
        ("files", ("minimal.pdf", missing_fields_pdf, "application/pdf")),
        ("files", ("scanned.pdf", blank_scanned_pdf, "application/pdf")),
        ("files", ("corrupt.pdf", corrupted_pdf, "application/pdf")),
        ("files", ("empty.pdf", empty_pdf, "application/pdf")),
        ("files", ("binary.bin", unreadable_bin, "application/octet-stream")),
    ]

    resp = client.post(
        "/api/screening/screen",
        headers=recruiter_headers,
        data={
            "job_description": "Hiring a Senior Data Scientist skilled in Python, SQL, Machine Learning, TensorFlow, and Communication.",
            "required_skills": "Python, SQL, Machine Learning, TensorFlow, Communication",
            "keyword_weight": "0.6",
            "semantic_weight": "0.4",
        },
        files=files,
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["total_uploaded"] == 9
    assert data["processed_count"] == 4
    assert data["skipped_count"] == 5

    ranked = data["ranked_candidates"]
    assert [c["candidate_id"] for c in ranked[:2]] == ["alice", "bob"]
    assert ranked[0]["rank"] == 1
    assert ranked[0]["overall_score"] > ranked[1]["overall_score"] > ranked[2]["overall_score"]
    assert ranked[0]["matched_skills"] == ["Python", "SQL", "Machine Learning", "TensorFlow"]
    assert ranked[0]["missing_skills"] == []
    assert any(
        q["quality"] == "Communication" and q["status"] == "Found in Resume"
        for q in ranked[0]["professional_qualities"]
    )

    carol = next(c for c in ranked if c["candidate_id"] == "carol")
    assert carol["matched_skills"] == []
    assert len(carol["missing_skills"]) == 4

    minimal = next(c for c in ranked if c["candidate_id"] == "minimal")
    assert minimal["qualification"] == "Not specified"
    assert minimal["experience_level"] == "Not specified"
    assert minimal["matched_skills"] == []

    skipped_statuses = {s["filename"]: s["status"] for s in data["skipped_files"]}
    assert skipped_statuses["alice_copy.pdf"] == "duplicate"
    assert skipped_statuses["scanned.pdf"] == "empty_or_scanned"
    assert skipped_statuses["corrupt.pdf"] == "corrupted"
    assert skipped_statuses["empty.pdf"] == "empty_or_scanned"
    assert skipped_statuses["binary.bin"] == "unreadable"

    session_id = data["session_id"]
    fetched = client.get(f"/api/screening/results/{session_id}", headers=recruiter_headers)
    assert fetched.status_code == 200
    assert fetched.json()["session_id"] == session_id

    csv_resp = client.get(f"/api/screening/results/{session_id}/export", headers=recruiter_headers)
    assert csv_resp.status_code == 200
    assert "text/csv" in csv_resp.headers["content-type"]
    rows = list(csv.DictReader(io.StringIO(csv_resp.text)))
    assert len(rows) == 4
    assert rows[0]["Candidate ID"] == "alice"
    assert rows[0]["Rank"] == "1"


def test_two_step_upload_job_and_rank_workflow(client: TestClient, recruiter_headers: dict):
    pdf_bytes = _make_pdf_bytes(
        [
            "React Frontend Engineer",
            "Qualification: Bachelor's in Computer Science",
            "Experience: 4 years of experience",
            "Skills: HTML, CSS, JavaScript, React, TypeScript, Redux",
        ]
    )
    up = client.post(
        "/api/screening/resumes/upload",
        headers=recruiter_headers,
        files=[("files", ("frontend_dev.pdf", pdf_bytes, "application/pdf"))],
    )
    assert up.status_code == 200
    batch_id = up.json()["batch_id"]
    assert up.json()["uploaded_count"] == 1

    job = client.post(
        "/api/screening/jobs",
        headers=recruiter_headers,
        json={
            "job_description": "Seeking a Frontend Developer with HTML, CSS, JavaScript, React, TypeScript.",
            "keyword_weight": 0.55,
            "semantic_weight": 0.45,
        },
    )
    assert job.status_code == 200
    job_id = job.json()["job_id"]

    ranked = client.post(
        f"/api/screening/batches/{batch_id}/rank",
        headers=recruiter_headers,
        json={"job_id": job_id},
    )
    assert ranked.status_code == 200
    body = ranked.json()
    assert body["processed_count"] == 1
    assert body["ranked_candidates"][0]["predicted_role"] == "Frontend Developer"


def test_validation_and_not_found_errors(client: TestClient, recruiter_headers: dict):
    pdf_bytes = _make_pdf_bytes(["Python, SQL, Machine Learning developer resume text"])

    bad_jd = client.post(
        "/api/screening/screen",
        headers=recruiter_headers,
        data={"job_description": "short"},
        files=[("files", ("cand.pdf", pdf_bytes, "application/pdf"))],
    )
    assert bad_jd.status_code == 422

    bad_weights = client.post(
        "/api/screening/screen",
        headers=recruiter_headers,
        data={
            "job_description": "Senior Python Data Scientist role",
            "keyword_weight": "0",
            "semantic_weight": "0",
        },
        files=[("files", ("cand.pdf", pdf_bytes, "application/pdf"))],
    )
    assert bad_weights.status_code == 422

    assert (
        client.post(
            "/api/screening/batches/missing123/rank",
            headers=recruiter_headers,
            json={"job_description": "Python Data Scientist"},
        ).status_code
        == 404
    )
    assert client.get("/api/screening/results/missing123", headers=recruiter_headers).status_code == 404
    assert client.get("/api/screening/results/missing123/export", headers=recruiter_headers).status_code == 404


def test_no_relevant_candidates_scenario(client: TestClient, recruiter_headers: dict):
    hr_pdf = _make_pdf_bytes(
        [
            "HR Generalist",
            "Qualification: Master's in Human Resources",
            "Experience: 5 years of experience",
            "Skills: Recruitment, HR Policies, Employee Relations",
        ]
    )
    resp = client.post(
        "/api/screening/screen",
        headers=recruiter_headers,
        data={
            "job_description": "Looking for a Solidity Blockchain Developer with Ethereum and Web3.",
            "required_skills": "Solidity, Ethereum, Web3",
        },
        files=[("files", ("hr_only.pdf", hr_pdf, "application/pdf"))],
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["processed_count"] == 1
    cand = body["ranked_candidates"][0]
    assert cand["matched_skills"] == []
    assert cand["missing_skills"] == ["Solidity", "Ethereum", "Web3"]
    assert cand["keyword_score"] == 0.0


def test_structured_markdown_jd_separates_required_from_preferred(client: TestClient, recruiter_headers: dict):
    jr_py_pdf = _make_pdf_bytes(
        [
            "Riya Sharma - Junior Python Developer",
            "Qualification: Bachelor's in Computer Science",
            "Experience: 1 year of experience",
            "Skills: Python, REST APIs, JSON, SQL, Git, Communication, Teamwork, Problem Solving",
        ]
    )
    structured_jd = (
        "# Job Description: Junior Python Developer\n\n"
        "**Job Title:** Junior Python Developer\n"
        "## About the Role\n"
        "We are looking for a Junior Python Developer.\n\n"
        "## Key Responsibilities\n"
        "- Develop application features using Python and REST APIs.\n"
        "- Write SQL queries and use Git.\n\n"
        "## Required Qualifications\n"
        "- Strong fundamentals in Python, REST APIs, JSON, SQL, Git, Problem Solving, Communication, and Teamwork.\n\n"
        "## Preferred Qualifications\n"
        "- Exposure to Flask, Django, FastAPI, pytest, Linux, and CI/CD.\n\n"
        "## Application Requirements\n"
        "- Submit a current resume."
    )
    resp = client.post(
        "/api/screening/screen",
        headers=recruiter_headers,
        data={"job_description": structured_jd},
        files=[("files", ("riya_py.pdf", jr_py_pdf, "application/pdf"))],
    )
    assert resp.status_code == 200
    body = resp.json()
    cand = body["ranked_candidates"][0]
    assert "Python" in cand["matched_skills"]
    assert "REST APIs" in cand["matched_skills"]
    assert "SQL" in cand["matched_skills"]
    assert "Git" in cand["matched_skills"]
    for opt in ("Flask", "Django", "FastAPI", "pytest", "Linux", "CI/CD"):
        assert opt not in body["required_skills"]
        assert opt not in cand["missing_skills"]

    sessions_resp = client.get("/api/screening/sessions?limit=5", headers=recruiter_headers)
    assert sessions_resp.status_code == 200
    assert body["session_id"] in [s["session_id"] for s in sessions_resp.json()]
    assert cand["candidate_name"] == "Riya Sharma"
    assert cand["experience_years"] == "1 year"
    assert cand["extraction_method"] == "pdf_text"

    del_resp = client.delete(f"/api/screening/sessions/{body['session_id']}", headers=recruiter_headers)
    assert del_resp.status_code == 200
    assert del_resp.json()["deleted"] is True
    assert client.get(f"/api/screening/results/{body['session_id']}", headers=recruiter_headers).status_code == 404


def test_joblib_model_cache_and_sqlite_store_persistence(tmp_path):
    cache_file = tmp_path / "test_models.joblib"
    svc1 = AIScreeningService(use_sentence_transformers=False, model_cache_path=str(cache_file))
    assert cache_file.exists()
    svc2 = AIScreeningService(use_sentence_transformers=False, model_cache_path=str(cache_file))
    assert svc2.unique_training_profiles == svc1.unique_training_profiles
    roles, _ = svc2.predict_roles(
        ["Skills: Python, SQL, TensorFlow, Machine Learning. Qualification: Master's in Data Science. Experience Level: Senior."]
    )
    assert roles[0] == "Data Scientist"

    db_file = tmp_path / "test_screening.db"
    store1 = ScreeningStore(str(db_file))
    store1.save_session(
        {
            "session_id": "sess_persist_1",
            "job_description": "# Job Description: Junior Python Developer\nLooking for Python developer.",
            "required_skills": ["Python"],
            "keyword_weight": 0.55,
            "semantic_weight": 0.45,
            "scoring_backend": "tfidf-cosine-fallback",
            "total_uploaded": 1,
            "processed_count": 1,
            "skipped_count": 0,
            "ranked_candidates": [],
            "skipped_files": [],
        }
    )
    store2 = ScreeningStore(str(db_file))
    loaded = store2.get_session("sess_persist_1")
    assert loaded is not None
    assert loaded["session_id"] == "sess_persist_1"
    assert store2.list_sessions()[0]["title_preview"] == "Job Description: Junior Python Developer"


def test_skill_alias_normalization_and_shortlist_csv_export(client: TestClient, recruiter_headers: dict):
    assert normalize_skills("Web3js, UI/UX Design, oop, Python, python") == [
        "Web3",
        "UI/UX",
        "Object-Oriented Programming",
        "Python",
    ]

    strong_pdf = _make_pdf_bytes(
        [
            "Name: Dev One",
            "Qualification: Master's in Data Science",
            "Experience: 5 years of experience",
            "Skills: Python, SQL, Machine Learning, TensorFlow",
        ]
    )
    weak_pdf = _make_pdf_bytes(
        [
            "Name: Dev Two",
            "Qualification: Bachelor's in Marketing",
            "Experience: 2 years of experience",
            "Skills: SEO, PPC, Google Analytics",
        ]
    )
    resp = client.post(
        "/api/screening/screen",
        headers=recruiter_headers,
        data={
            "job_description": "Senior Data Scientist with Python, SQL, Machine Learning, TensorFlow.",
            "required_skills": "Python, SQL, Machine Learning, TensorFlow",
        },
        files=[
            ("files", ("dev_one.pdf", strong_pdf, "application/pdf")),
            ("files", ("dev_two.pdf", weak_pdf, "application/pdf")),
        ],
    )
    assert resp.status_code == 200
    session_id = resp.json()["session_id"]

    json_short = client.get(f"/api/screening/results/{session_id}?min_score=50", headers=recruiter_headers)
    assert json_short.status_code == 200
    assert len(json_short.json()["ranked_candidates"]) == 1
    assert json_short.json()["ranked_candidates"][0]["candidate_name"] == "Dev One"

    csv_short = client.get(f"/api/screening/results/{session_id}/export?min_score=50", headers=recruiter_headers)
    assert csv_short.status_code == 200
    rows = list(csv.DictReader(io.StringIO(csv_short.text)))
    assert len(rows) == 1
    assert rows[0]["Candidate Name"] == "Dev One"


def test_chunked_batch_upload_appends_deduplicates_and_ranks(client: TestClient, recruiter_headers: dict):
    pdf_a = _make_pdf_bytes(
        [
            "Name: Alice Verma",
            "Qualification: Bachelor's in Computer Science",
            "Experience: 3 years of experience",
            "Skills: Python, FastAPI, SQL, Git",
        ]
    )
    pdf_b = _make_pdf_bytes(
        [
            "Name: Bob Rao",
            "Qualification: Master's in Data Science",
            "Experience: 4 years of experience",
            "Skills: Python, Pandas, Machine Learning, SQL",
        ]
    )

    chunk1 = client.post(
        "/api/screening/resumes/upload",
        headers=recruiter_headers,
        files=[("files", ("alice.pdf", pdf_a, "application/pdf"))],
    )
    assert chunk1.status_code == 200
    batch_id = chunk1.json()["batch_id"]
    assert chunk1.json()["uploaded_count"] == 1

    # Second chunk adds Bob + a duplicate copy of Alice
    chunk2 = client.post(
        "/api/screening/resumes/upload",
        headers=recruiter_headers,
        data={"batch_id": batch_id},
        files=[
            ("files", ("bob.pdf", pdf_b, "application/pdf")),
            ("files", ("alice_copy.pdf", pdf_a, "application/pdf")),
        ],
    )
    assert chunk2.status_code == 200
    body2 = chunk2.json()
    assert body2["batch_id"] == batch_id
    assert body2["uploaded_count"] == 2
    assert body2["skipped_count"] == 1
    assert body2["skipped_files"][0]["status"] == "duplicate"

    ranked = client.post(
        f"/api/screening/batches/{batch_id}/rank",
        headers=recruiter_headers,
        json={
            "job_description": "Backend Python Engineer with FastAPI, SQL, and Git.",
            "required_skills": ["Python", "FastAPI", "SQL", "Git"],
            "keyword_weight": 0.7,
            "semantic_weight": 0.3,
        },
    )
    assert ranked.status_code == 200
    result = ranked.json()
    assert result["total_uploaded"] == 3
    assert result["processed_count"] == 2
    assert result["skipped_count"] == 1
    assert result["ranked_candidates"][0]["candidate_name"] == "Alice Verma"
