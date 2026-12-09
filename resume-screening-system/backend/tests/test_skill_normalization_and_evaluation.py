import csv
import io
from fastapi.testclient import TestClient

from src.services.ai_screening_service import (
    AIScreeningService,
    extract_qualification_from_text,
    normalize_skills,
)
from src.services.evaluation_service import evaluate_classification, evaluate_jd_matching
from src.services.skill_matcher import canonical_skill_key, find_skill_evidence, match_candidate_skills


def test_skill_normalization_aliases_separators_and_dedup():
    assert canonical_skill_key("NumPy") == "numpy"
    assert canonical_skill_key("numpy") == "numpy"
    assert canonical_skill_key("NUMPY") == "numpy"
    assert canonical_skill_key("Scikit-Learn") == "scikit-learn"
    assert canonical_skill_key("  scikit   learn ") == "scikit-learn"
    assert canonical_skill_key("REST APIs") == "rest api"
    assert canonical_skill_key("rest-api") == "rest api"

    normalized = normalize_skills("  NumPy , numpy, Pandas, PANDAS, scikit  learn, TensorFlow, tensorflow, rest-api, REST APIs, Machine Learning & NLP ")
    assert normalized == [
        "NumPy",
        "Pandas",
        "Scikit-Learn",
        "TensorFlow",
        "REST APIs",
        "Machine Learning",
        "NLP",
    ]


def test_distinct_similar_skills_do_not_collide():
    # C++ / C# must not match C
    assert find_skill_evidence("Built high-speed trading engine in C++ and C#", "C") is None
    assert find_skill_evidence("Built high-speed trading engine in C++ and C#", "C++") == "C++"
    assert find_skill_evidence("Built high-speed trading engine in C++ and C#", "C#") == "C#"
    assert find_skill_evidence("Embedded systems programming in C, Python", "C") == "C"

    # JavaScript must not match Java
    assert find_skill_evidence("Frontend engineer skilled in JavaScript and TypeScript", "Java") is None
    assert find_skill_evidence("Backend engineer skilled in Java and Spring", "Java") == "Java"

    # React Native must not match React
    assert find_skill_evidence("Built iOS/Android mobile apps using React Native", "React") is None
    assert find_skill_evidence("Built SPA with React and TypeScript", "React") == "React"

    # NoSQL must not match SQL
    assert find_skill_evidence("Experience with NoSQL databases like MongoDB", "SQL") is None
    assert find_skill_evidence("Strong SQL querying and database tuning", "SQL") == "SQL"

    # GitHub must not match Git
    assert find_skill_evidence("Portfolio projects hosted on GitHub", "Git") is None
    assert find_skill_evidence("Version control with Git and GitHub", "Git") == "Git"


def test_screenshot_regression_and_edu_pattern_fix():
    # Lowercase "be portfolio" must NOT parse as "BE Portfolio" degree
    assert extract_qualification_from_text("Check out my be portfolio and coding work.") == "Not specified"
    assert extract_qualification_from_text("Education: B.E. in Computer Science") == "B.E. in Computer Science"

    req = "Flask, FastAPI, REST APIs, Pandas, Python, Java, SQL, MySQL, MongoDB, Git, NumPy, C, GitHub, Postman, VS Code, Jupyter Notebook, Machine Learning & NLP"
    resume = (
        "Skills: flask, fastapi, rest-api, PANDAS, python, java, sql, mysql, mongodb, git, "
        "numpy, c, github, postman, vs-code, jupyter notebook, machine learning, nlp."
    )
    res = match_candidate_skills(
        required_skills=normalize_skills(req),
        preferred_skills=[],
        candidate_skills=["Python", "Pandas"],
        resume_text=resume,
    )
    assert res["missing_required"] == []
    assert "NumPy" in res["matched_required"]
    assert "C" in res["matched_required"]
    assert "GitHub" in res["matched_required"]
    assert "Postman" in res["matched_required"]
    assert "VS Code" in res["matched_required"]
    assert "Jupyter Notebook" in res["matched_required"]
    assert "Machine Learning" in res["matched_required"]
    assert "NLP" in res["matched_required"]


def test_matching_empty_partial_all_matched_and_scoring(client: TestClient, recruiter_headers: dict):
    service = AIScreeningService(use_sentence_transformers=False)
    jd = (
        "# Job Description: Junior Data Engineer\n"
        "**Job Title:** Junior Data Engineer\n"
        "## Required Qualifications\n"
        "- Experience with NumPy, Pandas, Python, SQL, and Docker.\n"
        "## Preferred Qualifications\n"
        "- Familiarity with Kubernetes or AWS.\n"
    )
    c_all = {
        "candidate_id": "cand_all",
        "candidate_name": "Priya Nair",
        "filename": "priya.pdf",
        "skills": normalize_skills("numpy, PANDAS, python, sql, docker, kubernetes"),
        "qualification": "B.Tech in Computer Science",
        "experience_level": "Mid",
        "experience_years": "3 years",
        "resume_text": "Priya Nair. Skills: numpy, PANDAS, python, sql, docker, kubernetes. Built data pipelines.",
        "feature_text": "Skills: NumPy, Pandas, Python, SQL, Docker, Kubernetes. Qualification: B.Tech in Computer Science. Experience Level: Mid.",
    }
    c_partial = {
        "candidate_id": "cand_partial",
        "candidate_name": "Kiran Rao",
        "filename": "kiran.pdf",
        "skills": normalize_skills("python, sql, sql"),
        "qualification": "Not specified",
        "experience_level": "Entry",
        "experience_years": "Not specified",
        "resume_text": "Kiran Rao. Basic python and sql scripting.",
        "feature_text": "Skills: Python, SQL. Qualification: Not specified. Experience Level: Entry.",
    }
    c_none = {
        "candidate_id": "cand_none",
        "candidate_name": "MeeraHR",
        "filename": "meera.pdf",
        "skills": normalize_skills("Recruitment, Payroll, Onboarding"),
        "qualification": "MBA in Human Resources",
        "experience_level": "Senior",
        "experience_years": "6 years",
        "resume_text": "HR Manager experienced in talent acquisition, payroll, and onboarding.",
        "feature_text": "Skills: Recruitment, Payroll, Onboarding. Qualification: MBA in Human Resources. Experience Level: Senior.",
    }
    c_insufficient = {
        "candidate_id": "cand_short",
        "candidate_name": "Not specified",
        "filename": "short.txt",
        "skills": [],
        "qualification": "Not specified",
        "experience_level": "Not specified",
        "experience_years": "Not specified",
        "resume_text": "Short unclear text with no skills listed.",
        "feature_text": "Skills: . Qualification: Not specified. Experience Level: Not specified.",
    }

    ranked, _, req_skills, _, _ = service.rank_candidates([c_partial, c_all, c_none, c_insufficient], jd)
    assert [r["candidate_id"] for r in ranked[:2]] == ["cand_all", "cand_partial"]

    top = ranked[0]
    assert top["target_role"] == "Junior Data Engineer"
    assert top["predicted_role"] != ""  # Inferred from resume, separate from JD target
    assert top["matched_skills"] == ["NumPy", "Pandas", "Python", "SQL", "Docker"]
    assert top["missing_skills"] == []
    assert top["matched_preferred_skills"] == ["Kubernetes"]
    assert top["missing_preferred_skills"] == ["AWS"]
    assert top["keyword_score"] == 100.0
    assert "5/5 required skills matched" in top["score_explanation"]
    assert top["skill_evidence"]["NumPy"]

    partial = ranked[1]
    assert partial["matched_skills"] == ["Python", "SQL"]
    assert partial["missing_skills"] == ["NumPy", "Pandas", "Docker"]
    assert partial["keyword_score"] == 40.0
    assert partial["qualification"] == "Not specified"

    unrelated = next(r for r in ranked if r["candidate_id"] == "cand_none")
    assert unrelated["role_alignment"] == "Not Aligned"
    assert unrelated["keyword_score"] == 0.0

    insufficient = next(r for r in ranked if r["candidate_id"] == "cand_short")
    assert insufficient["predicted_role"] == "Insufficient evidence"
    assert insufficient["role_alignment"] == "Insufficient Evidence"

    # CSV includes aligned target role and preferred skill fields
    csv_out = service.export_results_csv(ranked)
    rows = list(csv.DictReader(io.StringIO(csv_out)))
    assert rows[0]["Target Role"] == "Junior Data Engineer"
    assert rows[0]["Matched Preferred Skills"] == "Kubernetes"


def test_vague_jd_warnings_and_no_invented_requirements():
    service = AIScreeningService(use_sentence_transformers=False)
    parsed = service.parse_job_description("Looking for someone motivated to help our growing team.")
    assert parsed["target_role"] == "Not specified"
    assert parsed["required_skills"] == []
    assert len(parsed["jd_warnings"]) >= 2

    # Target role never copied into predicted_role
    c_marketing = {
        "candidate_id": "mkt1",
        "candidate_name": "Neha",
        "filename": "neha.pdf",
        "skills": ["SEO", "Google Analytics", "Content Marketing"],
        "qualification": "BBA",
        "experience_level": "Mid",
        "resume_text": "Digital marketer specializing in SEO and Google Analytics.",
        "feature_text": "Skills: SEO, Google Analytics, Content Marketing. Qualification: BBA. Experience Level: Mid.",
    }
    ranked, _, _, _, _ = service.rank_candidates(
        [c_marketing],
        "**Job Title:** Kubernetes Operations Engineer\n## Required Qualifications\n- Kubernetes, Docker, Terraform, Linux",
    )
    assert ranked[0]["target_role"] == "Kubernetes Operations Engineer"
    assert ranked[0]["predicted_role"] != "Kubernetes Operations Engineer"
    assert ranked[0]["role_alignment"] == "Not Aligned"


def test_leakage_free_evaluation_reports():
    cls_report = evaluate_classification()
    assert cls_report["unique_samples"] == 97
    assert cls_report["role_class_count"] == 22
    assert 0.0 <= cls_report["job_role_loo"]["accuracy"] <= 1.0
    assert 0.0 <= cls_report["category_stratified_3fold"]["accuracy"] <= 1.0
    assert len(cls_report["limitations"]) >= 2

    rank_report = evaluate_jd_matching()
    assert rank_report["query_count"] == 5
    assert rank_report["candidate_pool_size"] == 97
    assert rank_report["mrr"] > 0.5
    assert rank_report["ndcg_at_5"] > 0.5


def test_verbose_resume_single_missing_skill_not_under_scored():
    """Verify matching 4/5 required skills in a multi-paragraph single resume yields ~70%+ rather than collapsing to ~44%."""
    service = AIScreeningService(use_sentence_transformers=False)
    jd = "Seeking a Junior Python Developer with hands-on Python, REST APIs, JSON, SQL, and Git experience."
    verbose_resume = (
        "Candidate Profile - B.E. in Computer Science. Skills: PYTHON, REST APIs, SQL, Git, Flask, Docker. "
        + (
            "Designed academic coursework, REST service endpoints, database schemas, and software documentation across semesters. "
            * 25
        )
    )
    accepted, _ = service.parse_resume_uploads([("single_candidate.txt", verbose_resume.encode("utf-8"))])
    assert len(accepted) == 1

    ranked, _, _, _, _ = service.rank_candidates(accepted, jd)
    cand = ranked[0]
    assert cand["matched_skills"] == ["Python", "REST APIs", "SQL", "Git"]
    assert cand["missing_skills"] == ["JSON"]
    assert cand["keyword_score"] == 80.0
    assert cand["semantic_score"] >= 60.0
    assert cand["overall_score"] >= 70.0


def test_all_skills_matched_returns_100_and_breaks_ties_by_semantic_context():
    """Verify 100.0% occurs ONLY when there are zero JD gaps; any gap lowers score and lists actionable feedback."""
    service = AIScreeningService(use_sentence_transformers=False)
    jd = "Hiring a Frontend Developer skilled in HTML, CSS, JavaScript, and React to build web interfaces."
    rich_text = (
        "Name: Ananya Sharma\nEducation: B.E. in Computer Science\n"
        "Experience: 2 years as Frontend Developer experienced in HTML, CSS, JavaScript, React, building responsive web interfaces."
    )
    minimal_text = "Skills: HTML, CSS, JavaScript, React."

    accepted, _ = service.parse_resume_uploads(
        [
            ("minimal_all.txt", minimal_text.encode("utf-8")),
            ("rich_all.txt", rich_text.encode("utf-8")),
        ]
    )
    ranked, _, _, _, _ = service.rank_candidates(accepted, jd)
    assert len(ranked) == 2
    assert ranked[0]["candidate_id"] == "rich_all"
    assert ranked[0]["overall_score"] == 100.0
    assert ranked[0]["resume_gaps"] == []
    assert ranked[1]["overall_score"] == 100.0
    assert ranked[0]["semantic_score"] > ranked[1]["semantic_score"]
    assert ranked[0]["missing_skills"] == []
    assert "Exact match" in ranked[0]["score_explanation"]

    # If the JD adds a Senior experience + preferred skill requirement that the candidate lacks, score must stay < 100% and explain gaps
    jd_with_gaps = (
        "**Job Title:** Senior Frontend Developer\n"
        "## Required Qualifications\n"
        "- Senior experience (5+ years) with HTML, CSS, JavaScript, React.\n"
        "## Preferred Qualifications\n"
        "- TypeScript experience is a plus."
    )
    ranked_gaps, _, _, _, _ = service.rank_candidates(accepted, jd_with_gaps)
    top_with_gap = ranked_gaps[0]
    assert top_with_gap["overall_score"] < 100.0
    assert any("Missing preferred/bonus skill" in g and "TypeScript" in g for g in top_with_gap["resume_gaps"])
    assert any("Experience gap" in g for g in top_with_gap["resume_gaps"])
    assert "Focus gaps:" in top_with_gap["score_explanation"]
