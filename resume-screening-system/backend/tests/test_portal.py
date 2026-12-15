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


def test_draft_edit_search_duplicate_external_apply_resume_download_and_saved_jobs(client: TestClient):
    rec_headers, _ = create_verified_user_headers(role="recruiter", email_prefix="portal_full_rec")
    other_rec_headers, _ = create_verified_user_headers(role="recruiter", email_prefix="portal_other_rec")
    app_headers, _ = create_verified_user_headers(role="applicant", email_prefix="portal_full_app")

    # 1. Save a draft job -> hidden from Applicant open list
    draft_res = client.post(
        "/api/portal/jobs",
        headers=rec_headers,
        json={
            "title": "Frontend React Developer",
            "company_name": "NovaTech Systems",
            "department": "Frontend",
            "employment_type": "Full-Time",
            "experience_level": "0-2 years",
            "vacancies": 2,
            "country": "India",
            "state": "Telangana",
            "city": "Hyderabad",
            "work_mode": "Hybrid",
            "overview": "Build accessible responsive web applications using React and modern JavaScript.",
            "responsibilities": "Develop reusable UI components and integrate REST APIs.",
            "required_qualifications": "B.Tech or equivalent frontend experience.",
            "required_skills": ["HTML", "CSS", "JavaScript", "React", "REST APIs", "Git"],
            "preferred_skills": ["TypeScript"],
            "salary_range": "$70,000 - $90,000",
            "application_deadline": "2099-12-31",
            "contact_email": "talent@novatech.test",
            "status": "draft",
        },
    )
    assert draft_res.status_code == 201
    job_id = draft_res.json()["job"]["posting_id"]
    assert draft_res.json()["job"]["status"] == "draft"
    assert client.get(f"/api/portal/jobs/{job_id}", headers=app_headers).status_code == 404

    # 2. Edit draft details & publish
    edit_res = client.patch(
        f"/api/portal/jobs/{job_id}",
        headers=rec_headers,
        json={"status": "open", "salary_range": "$80,000 - $105,000"},
    )
    assert edit_res.status_code == 200
    assert edit_res.json()["job"]["status"] == "open"
    assert edit_res.json()["job"]["salary_range"] == "$80,000 - $105,000"

    # 3. Search & filter in applicant browse view + job details
    search_hit = client.get(
        "/api/portal/jobs?scope=open&q=NovaTech&work_mode=Hybrid&skill=React",
        headers=app_headers,
    )
    assert search_hit.status_code == 200
    assert any(j["posting_id"] == job_id for j in search_hit.json()["jobs"])

    detail_res = client.get(f"/api/portal/jobs/{job_id}", headers=app_headers)
    assert detail_res.status_code == 200
    assert detail_res.json()["job"]["company_name"] == "NovaTech Systems"

    # 4. Save / Unsave bookmark workflow
    assert client.post(f"/api/portal/jobs/{job_id}/save", headers=app_headers).status_code == 201
    saved = client.get("/api/portal/saved-jobs", headers=app_headers)
    assert saved.status_code == 200
    assert any(j["posting_id"] == job_id for j in saved.json()["jobs"])
    assert client.delete(f"/api/portal/jobs/{job_id}/save", headers=app_headers).status_code == 200

    # 5. Apply with cover letter, check applied status, resume download, duplicate prevention
    apply_ok = client.post(
        f"/api/portal/jobs/{job_id}/apply",
        headers=app_headers,
        data={"cover_letter": "Excited to contribute React & REST API skills."},
        files={"file": ("frontend_cv.txt", b"Skills: HTML, CSS, JavaScript, React, REST APIs, Git", "text/plain")},
    )
    assert apply_ok.status_code == 201
    created_app = apply_ok.json()["application"]
    app_id = created_app["application_id"]
    assert created_app["status"] == "applied"
    assert created_app["cover_letter"] == "Excited to contribute React & REST API skills."
    assert created_app["ai_match_score"] == 100.0

    # Duplicate application must be rejected (409)
    dup_apply = client.post(
        f"/api/portal/jobs/{job_id}/apply",
        headers=app_headers,
        files={"file": ("frontend_cv.txt", b"Skills: HTML, CSS, JavaScript, React, REST APIs, Git", "text/plain")},
    )
    assert dup_apply.status_code == 409

    # Resume download authorized for posting owner and self, blocked for unrelated recruiter
    dl_owner = client.get(f"/api/portal/applications/{app_id}/resume", headers=rec_headers)
    assert dl_owner.status_code == 200
    assert b"React" in dl_owner.content
    assert client.get(f"/api/portal/applications/{app_id}/resume", headers=other_rec_headers).status_code == 403

    # Recruiter unified applications filter & CSV export & notes update
    all_apps = client.get("/api/portal/applications?search=NovaTech", headers=rec_headers)
    assert all_apps.status_code == 200
    assert len(all_apps.json()["applications"]) == 1

    stage_res = client.patch(
        f"/api/portal/applications/{app_id}/status",
        headers=rec_headers,
        json={"status": "interview_scheduled", "recruiter_notes": "Strong frontend match; invite Friday."},
    )
    assert stage_res.status_code == 200
    assert stage_res.json()["application"]["status"] == "interview_scheduled"
    assert stage_res.json()["application"]["recruiter_notes"] == "Strong frontend match; invite Friday."

    csv_res = client.get("/api/portal/applications/export", headers=rec_headers)
    assert csv_res.status_code == 200
    assert "Candidate Name" in csv_res.text and "NovaTech Systems" in csv_res.text

    # Applicant overview shows updated counts cleanly
    ap_ov = client.get("/api/portal/applicant/overview", headers=app_headers)
    assert ap_ov.status_code == 200
    assert ap_ov.json()["total_applications"] == 1
    assert ap_ov.json()["upcoming_interviews"] == 1

    # 6. External apply URL job refuses internal application submission cleanly
    ext_job = client.post(
        "/api/portal/jobs",
        headers=rec_headers,
        json={
            "title": "External Careers Role",
            "company_name": "ExternalCorp",
            "job_description": "Apply on our external company site for Python backend engineering.",
            "apply_url": "https://careers.example.com/apply/123",
            "application_deadline": "2099-12-31",
            "status": "open",
        },
    )
    assert ext_job.status_code == 201
    ext_id = ext_job.json()["job"]["posting_id"]
    ext_apply = client.post(
        f"/api/portal/jobs/{ext_id}/apply",
        headers=app_headers,
        files={"file": ("cv.txt", b"Python FastAPI developer", "text/plain")},
    )
    assert ext_apply.status_code == 400

    # 7. Expired deadline job is hidden from open list and rejects apply
    exp_job = client.post(
        "/api/portal/jobs",
        headers=rec_headers,
        json={
            "title": "Expired Role",
            "company_name": "PastCorp",
            "job_description": "Expired Python engineering role from last year.",
            "application_deadline": "2020-01-01",
            "status": "open",
        },
    )
    exp_id = exp_job.json()["job"]["posting_id"]
    assert not any(j["posting_id"] == exp_id for j in client.get("/api/portal/jobs?scope=open", headers=app_headers).json()["jobs"])
    assert (
        client.post(
            f"/api/portal/jobs/{exp_id}/apply",
            headers=app_headers,
            files={"file": ("cv.txt", b"Python developer", "text/plain")},
        ).status_code
        == 400
    )
