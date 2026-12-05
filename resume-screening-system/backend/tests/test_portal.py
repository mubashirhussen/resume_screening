from fastapi.testclient import TestClient

from tests.conftest import create_verified_user_headers


def test_recruiter_job_publishing_applicant_submission_and_rbac_isolation(client: TestClient):
    rec1_headers, _ = create_verified_user_headers(role="recruiter", email_prefix="portal_rec1")
    rec2_headers, _ = create_verified_user_headers(role="recruiter", email_prefix="portal_rec2")
    app1_headers, _ = create_verified_user_headers(role="applicant", email_prefix="portal_app1")
    app2_headers, _ = create_verified_user_headers(role="applicant", email_prefix="portal_app2")

    # Unauthenticated access rejected
    assert client.get("/api/portal/jobs").status_code == 401
    assert client.get("/api/portal/my-applications").status_code == 401

    # Applicants cannot publish roles (403)
    denied_publish = client.post(
        "/api/portal/jobs",
        headers=app1_headers,
        json={
            "title": "Blocked Role",
            "department": "Engineering",
            "job_description": "Python FastAPI PostgreSQL backend engineer role.",
        },
    )
    assert denied_publish.status_code == 403

    # Recruiter 1 publishes an open role
    pub = client.post(
        "/api/portal/jobs",
        headers=rec1_headers,
        json={
            "title": "Senior Python Engineer",
            "department": "Platform",
            "job_description": "Looking for Python, FastAPI, Docker, SQL, and REST API experience.",
            "required_skills": ["Python", "FastAPI", "Docker", "SQL"],
        },
    )
    assert pub.status_code == 201
    posting_id = pub.json()["job"]["posting_id"]

    # Applicant sees the open posting
    open_jobs = client.get("/api/portal/jobs?scope=open", headers=app1_headers)
    assert open_jobs.status_code == 200
    assert any(j["posting_id"] == posting_id for j in open_jobs.json()["jobs"])

    # Recruiter cannot submit an applicant resume application (403)
    rec_apply = client.post(
        f"/api/portal/jobs/{posting_id}/apply",
        headers=rec1_headers,
        files={"file": ("resume.txt", b"Python FastAPI Docker SQL engineer", "text/plain")},
    )
    assert rec_apply.status_code == 403

    # Applicant 1 submits a text resume; Applicant 2 does not
    apply_res = client.post(
        f"/api/portal/jobs/{posting_id}/apply",
        headers=app1_headers,
        files={
            "file": (
                "alice_resume.txt",
                b"Alice Developer\nSkills: Python, FastAPI, Docker, SQL\nExperience: 5 years backend.",
                "text/plain",
            )
        },
    )
    assert apply_res.status_code == 201
    app_data = apply_res.json()["application"]
    application_id = app_data["application_id"]
    assert app_data["ai_match_score"] > 0
    assert "Python" in app_data["matched_skills"]

    # Applicant 1 sees their own application; Applicant 2 sees none of Applicant 1's applications
    my_apps_1 = client.get("/api/portal/my-applications", headers=app1_headers)
    assert my_apps_1.status_code == 200
    assert len(my_apps_1.json()["applications"]) == 1

    my_apps_2 = client.get("/api/portal/my-applications", headers=app2_headers)
    assert my_apps_2.status_code == 200
    assert my_apps_2.json()["applications"] == []

    # Cross-recruiter isolation: Recruiter 2 cannot view, rank, or update Recruiter 1's posting
    assert client.get(f"/api/portal/jobs/{posting_id}/applications", headers=rec2_headers).status_code == 403
    assert client.post(f"/api/portal/jobs/{posting_id}/rank-applicants", headers=rec2_headers).status_code == 403
    assert (
        client.patch(
            f"/api/portal/applications/{application_id}/status",
            headers=rec2_headers,
            json={"status": "shortlisted"},
        ).status_code
        == 403
    )

    # Recruiter 1 ranks applicants into a screening session and shortlists Applicant 1
    ranked = client.post(f"/api/portal/jobs/{posting_id}/rank-applicants", headers=rec1_headers)
    assert ranked.status_code == 200
    assert ranked.json()["processed_count"] == 1

    shortlist = client.patch(
        f"/api/portal/applications/{application_id}/status",
        headers=rec1_headers,
        json={"status": "shortlisted"},
    )
    assert shortlist.status_code == 200
    assert shortlist.json()["application"]["status"] == "shortlisted"

    # Applicant 1 now sees updated shortlisted status
    updated_my_apps = client.get("/api/portal/my-applications", headers=app1_headers)
    assert updated_my_apps.json()["applications"][0]["status"] == "shortlisted"

    # Closing posting blocks new applications
    close_res = client.patch(
        f"/api/portal/jobs/{posting_id}",
        headers=rec1_headers,
        json={"status": "closed"},
    )
    assert close_res.status_code == 200
    closed_apply = client.post(
        f"/api/portal/jobs/{posting_id}/apply",
        headers=app2_headers,
        files={"file": ("bob.txt", b"Python FastAPI developer with 4 years experience", "text/plain")},
    )
    assert closed_apply.status_code == 400
