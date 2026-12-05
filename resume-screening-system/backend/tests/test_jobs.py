from fastapi.testclient import TestClient


def test_submit_job_description(client: TestClient, recruiter_headers: dict):
    payload = {
        "job_description": "Software Engineer experienced in Python, SQL, REST APIs, and Git.",
        "keyword_weight": 0.55,
        "semantic_weight": 0.45,
    }
    response = client.post("/api/screening/jobs", json=payload, headers=recruiter_headers)
    assert response.status_code == 200
    data = response.json()
    assert "job_id" in data
    assert "Python" in data["required_skills"]
    assert "SQL" in data["required_skills"]

    list_resp = client.get("/api/screening/jobs?limit=5", headers=recruiter_headers)
    assert list_resp.status_code == 200
    assert any(j["job_id"] == data["job_id"] for j in list_resp.json())


def test_reject_short_job_description(client: TestClient, recruiter_headers: dict):
    response = client.post("/api/screening/jobs", json={"job_description": "short"}, headers=recruiter_headers)
    assert response.status_code == 422


def test_list_screening_sessions(client: TestClient, recruiter_headers: dict):
    response = client.get("/api/screening/sessions", headers=recruiter_headers)
    assert response.status_code == 200
    assert isinstance(response.json(), list)
