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
    assert "5 of 5 required technical skills" in top["score_explanation"]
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
    assert cls_report["unique_samples"] >= 150
    assert cls_report["role_class_count"] == 22
    assert cls_report["job_role_loo"]["accuracy"] >= 0.85
    assert cls_report["category_stratified_3fold"]["accuracy"] >= 0.90
    assert len(cls_report["limitations"]) >= 2

    rank_report = evaluate_jd_matching()
    assert rank_report["query_count"] == 5
    assert rank_report["candidate_pool_size"] == cls_report["unique_samples"]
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
    assert "Exact 100% requirement match" in ranked[0]["score_explanation"]

    # Preferred/experience notes are still flagged as advisory resume_gaps without penalizing 100% required-skill match
    jd_with_gaps = (
        "**Job Title:** Senior Frontend Developer\n"
        "## Required Qualifications\n"
        "- Senior experience (5+ years) with HTML, CSS, JavaScript, React.\n"
        "## Preferred Qualifications\n"
        "- TypeScript experience is a plus."
    )
    ranked_gaps, _, _, _, _ = service.rank_candidates(accepted, jd_with_gaps)
    top_with_gap = ranked_gaps[0]
    assert top_with_gap["overall_score"] == 100.0
    assert any("TypeScript" in g for g in top_with_gap["resume_gaps"])
    assert any("Experience gap" in g for g in top_with_gap["resume_gaps"])


def test_requirement_based_job_match_score_and_all_eight_cases():
    """Verify weighted Job Match Score formula, Example JD (A/B/C), tie-breakers, and all 8 specification cases."""
    service = AIScreeningService(use_sentence_transformers=False)

    example_frontend_jd = (
        "**Role:** Frontend Developer\n"
        "**Experience:** 0-2 years\n"
        "**Employment:** Full-time\n\n"
        "**Job Description:**\n"
        "We are looking for a Frontend Developer to create accessible, responsive, and user-friendly web interfaces.\n\n"
        "**Responsibilities:**\n"
        "- Develop web pages using HTML, CSS, and JavaScript.\n"
        "- Build reusable UI components using React.\n"
        "- Ensure pages work across desktop, tablet, and mobile devices.\n"
        "- Integrate frontend applications with REST APIs.\n"
        "- Improve page performance and troubleshoot browser issues.\n"
        "- Follow accessibility, code quality, and version-control practices.\n\n"
        "**Required Skills:**\n"
        "- Strong fundamentals in HTML, CSS, and JavaScript.\n"
        "- Familiarity with React, components, props, and state.\n"
        "- Understanding of responsive design and browser compatibility.\n"
        "- Basic knowledge of REST APIs, Git, and debugging.\n"
        "- Ability to work from UI designs or wireframes.\n"
    )

    parsed_jd = service.parse_job_description(example_frontend_jd)
    assert parsed_jd["requirements_inferred"] is False
    assert parsed_jd["skills_source"] == "required_skills_section"
    assert set(parsed_jd["required_skills"]) == {
        "HTML", "CSS", "JavaScript", "React", "Responsive Design",
        "REST APIs", "Git", "Debugging", "UI Designs / Wireframes",
    }
    assert parsed_jd["requirement_weights"]["HTML"] == 3
    assert parsed_jd["requirement_weights"]["React"] == 2
    assert parsed_jd["requirement_weights"]["Git"] == 1

    # 1 & 4. Example A & C: All 9 required skills matched (+ extra skills) -> exactly 100%
    cand_c_raw = (
        "Name: Meera Nair\n"
        "Skills: HTML, CSS, JavaScript, React, Responsive Design, REST APIs, Git, Debugging, UI Designs / Wireframes, "
        "TypeScript, Redux, Tailwind CSS, Node.js\n"
        "Qualification: B.Tech in Computer Science\n"
        "Experience: 2 years Frontend Developer building React SPAs."
    )
    # 5. Equivalent wording: JS, Responsive web design, RESTful services, Version control with Git
    cand_equiv_raw = (
        "Name: Arjun Rao\n"
        "Skills: HTML, CSS, JS, React, Responsive web design, RESTful services, Version control with Git, Troubleshooting, Wireframes\n"
        "Qualification: B.E. in IT\n"
        "Experience: 1 year frontend projects."
    )
    # 2. One supporting skill missing -> strictly below 100%
    cand_one_missing_raw = (
        "Name: Neha Verma\n"
        "Skills: HTML, CSS, JavaScript, React, Responsive Design, REST APIs, Git, Debugging\n"
        "Qualification: B.Sc.\nExperience: 1 year."
    )
    # 3. Example B: Missing 3 required skills (Responsive Design, REST APIs, UI Designs / Wireframes) -> lower than 1 missing
    cand_b_raw = (
        "Name: Kiran Das\n"
        "Skills: HTML, CSS, JavaScript, React, Git, Debugging\n"
        "Qualification: B.Tech\nExperience: 1 year."
    )
    # 6. Related-but-different tech (Java instead of JavaScript, Vue instead of React) -> must NOT count as match
    cand_related_raw = (
        "Name: Vikram Sen\n"
        "Skills: HTML, CSS, Java, Vue\n"
        "Qualification: B.Tech\nExperience: 1 year."
    )

    accepted, _ = service.parse_resume_uploads([
        ("cand_b.txt", cand_b_raw.encode("utf-8")),
        ("cand_one_missing.txt", cand_one_missing_raw.encode("utf-8")),
        ("cand_c.txt", cand_c_raw.encode("utf-8")),
        ("cand_equiv.txt", cand_equiv_raw.encode("utf-8")),
        ("cand_related.txt", cand_related_raw.encode("utf-8")),
    ])
    ranked, _, _, _, _ = service.rank_candidates(accepted, example_frontend_jd)
    by_id = {r["candidate_id"]: r for r in ranked}

    # Case 1 & 4: Complete match + extra skills = exact 100%
    assert by_id["cand_c"]["overall_score"] == 100.0
    assert by_id["cand_c"]["job_match_label"] == "100%"
    assert by_id["cand_c"]["missing_skills"] == []
    assert {"TypeScript", "Redux", "Tailwind CSS", "Node.js"}.issubset(set(by_id["cand_c"]["additional_skills"]))

    # Case 5: Equivalent phrasing matches cleanly -> 100%
    assert by_id["cand_equiv"]["overall_score"] == 100.0
    assert by_id["cand_equiv"]["missing_skills"] == []

    # Case 2 & 3: 1 missing < 100%, and 3 missing < 1 missing
    assert by_id["cand_one_missing"]["overall_score"] < 100.0
    assert by_id["cand_b"]["overall_score"] < by_id["cand_one_missing"]["overall_score"]
    assert by_id["cand_b"]["missing_skills"] == ["Responsive Design", "REST APIs", "UI Designs / Wireframes"]
    assert "Matched 6 of 9 required technical skills" in by_id["cand_b"]["score_explanation"]

    # Case 6: Java does not match JavaScript, Vue does not match React
    assert "JavaScript" in by_id["cand_related"]["missing_skills"]
    assert "React" in by_id["cand_related"]["missing_skills"]
    assert "JavaScript" not in by_id["cand_related"]["matched_skills"]
    assert "React" not in by_id["cand_related"]["matched_skills"]

    # Case 7: No required skills found -> clear unable-to-calculate message, no fabricated score
    no_skills_jd = "Role: General Team Associate.\nLooking for an enthusiastic colleague to join daily office operations."
    no_req_ranked, _, _, _, _ = service.rank_candidates(accepted[:1], no_skills_jd)
    assert no_req_ranked[0]["overall_score"] is None
    assert no_req_ranked[0]["job_match_status"] == "unable_to_calculate"
    assert "Unable to calculate" in no_req_ranked[0]["job_match_label"]

    # Case 8: Duplicate requirements counted once + Inferred from Responsibilities + Partial match + Critical Tie-Breaker
    inferred_jd = (
        "**Role:** Python Developer\n"
        "**Responsibilities:**\n"
        "- Strong Python and SQL development; Python coding, SQL queries, and version-control practices.\n"
        "- Integrate frontend apps with RESTful services and Chrome DevTools debugging."
    )
    inferred_meta = service.parse_job_description(inferred_jd)
    assert inferred_meta["requirements_inferred"] is True
    assert inferred_meta["skills_source"] == "inferred_from_responsibilities"
    # Duplicate Python/SQL in responsibilities appear once
    assert len([s for s in inferred_meta["required_skills"] if s == "Python"]) == 1
    assert len([s for s in inferred_meta["required_skills"] if s == "SQL"]) == 1

    # Strict technical evidence check: Figma without explicit wireframes does not inflate technical score
    cand_missing_ui = {
        "candidate_id": "partial_ui",
        "candidate_name": "Tara",
        "filename": "tara.txt",
        "skills": ["HTML", "CSS", "JavaScript", "React", "Responsive Design", "REST APIs", "Git", "Debugging"],
        "qualification": "B.Tech",
        "experience_level": "Entry",
        "resume_text": "Built Figma prototypes for web applications using HTML, CSS, JavaScript, React, Responsive Design, REST APIs, Git, Debugging.",
        "feature_text": "Skills: HTML, CSS, JavaScript, React, Responsive Design, REST APIs, Git, Debugging.",
    }
    res_ui, _, _, _, _ = service.rank_candidates([cand_missing_ui], example_frontend_jd)
    assert res_ui[0]["missing_skills"] == ["UI Designs / Wireframes"]
    assert res_ui[0]["overall_score"] == 88.89
    assert res_ui[0]["overall_score"] > by_id["cand_b"]["overall_score"]

    # Tie-breaker check: equal technical score (50%) -> higher critical-skill count wins
    tie_jd = (
        "**Required Skills:**\n"
        "- Strong Python proficiency.\n"
        "- Git version control.\n"
        "- Basic Docker exposure.\n"
        "- Basic Linux exposure."
    )
    cand_crit = {
        "candidate_id": "crit_1",
        "candidate_name": "Crit One",
        "filename": "c1.txt",
        "skills": ["Python", "Git"],
        "qualification": "B.Tech",
        "experience_level": "Entry",
        "resume_text": "Python and Git engineer.",
        "feature_text": "Skills: Python, Git.",
    }
    cand_supp = {
        "candidate_id": "supp_2",
        "candidate_name": "Supp Two",
        "filename": "s2.txt",
        "skills": ["Docker", "Linux"],
        "qualification": "B.Tech",
        "experience_level": "Entry",
        "resume_text": "Docker and Linux scripts.",
        "feature_text": "Skills: Docker, Linux.",
    }
    tie_ranked, _, _, _, _ = service.rank_candidates([cand_supp, cand_crit], tie_jd)
    assert tie_ranked[0]["candidate_id"] == "crit_1"
    assert tie_ranked[0]["overall_score"] == 50.0
    assert tie_ranked[1]["overall_score"] == 50.0
    assert tie_ranked[0]["matched_critical_count"] == 1
    assert tie_ranked[1]["matched_critical_count"] == 0


def test_skill_group_role_prediction_without_resume_title():
    """Verify candidates with no job title in their resume are classified strictly from skill groups."""
    service = AIScreeningService(use_sentence_transformers=False)
    samples = [
        (
            "pavan.txt",
            "Name: Pavan Teja Reddy\nQualification: B.Tech in CSE\nExperience: Entry\nSkills: SQL, Excel, Power BI, Data Analysis.",
            "Data Analyst",
            "DATA SCIENCE & AI",
        ),
        (
            "fe.txt",
            "Qualification: B.Tech\nSkills: HTML, CSS, JavaScript, React, Tailwind CSS, Git.",
            "Frontend Developer",
            "SOFTWARE & WEB DEVELOPMENT",
        ),
        (
            "be.txt",
            "Qualification: B.E.\nSkills: Python, FastAPI, PostgreSQL, REST APIs, Docker.",
            "Backend Developer",
            "SOFTWARE & WEB DEVELOPMENT",
        ),
        (
            "k8s.txt",
            "Qualification: B.Tech\nSkills: Kubernetes, Helm, Docker, Terraform, AWS.",
            "Kubernetes Operations Engineer",
            "DEVOPS & CLOUD",
        ),
    ]
    parsed, skipped = service.parse_resume_uploads([(fname, text.encode("utf-8")) for fname, text, _, _ in samples])
    assert not skipped
    ranked, _, _, _, _ = service.rank_candidates(parsed, "Role: General Engineer\nRequired Skills: SQL")
    by_id = {r["candidate_id"]: r for r in ranked}
    for fname, _, expected_role, expected_cat in samples:
        cid = fname.rsplit(".", 1)[0]
        assert by_id[cid]["predicted_role"] == expected_role
        assert by_id[cid]["predicted_category"] == expected_cat


def test_intelligent_technical_skill_and_quality_separation():
    """
    Validate all 9 specification cases:
      1. All technical skills matched = 100%
      2. Some technical skills missing = reduced equal-weight percentage (5/7 = 71.43%)
      3. Extra candidate skills do not increase or reduce score
      4. Professional qualities do not affect technical score & are tracked separately
      5. General job expectations do not affect technical score & are tracked separately
      6. Equivalent skill names (React.js=ReactJS=React, HTML5=HTML, CSS3=CSS, JS=JavaScript, RESTful API=REST APIs, contextual Node=Node.js) match
      7. Different technologies (Java!=JavaScript, React!=Angular, MongoDB!=MySQL, Python!=Java) stay distinct
      8. Duplicate requirements counted only once
      9. No technical skills found -> 'Unable to calculate'
    """
    service = AIScreeningService(use_sentence_transformers=False)
    jd = (
        "**Role:** Frontend Developer\n"
        "**Experience:** 0-2 years\n"
        "**Employment:** Full-time\n\n"
        "**Required Skills:**\n"
        "- React.js\n"
        "- ReactJS\n"  # duplicate of React.js to verify Case 8 deduplication
        "- HTML5\n"
        "- CSS3\n"
        "- JavaScript\n"
        "- REST APIs\n"
        "- Responsive Web Design\n"
        "- Git\n\n"
        "**Professional Qualities:**\n"
        "- Good communication skills.\n"
        "- Punctuality and time management.\n"
        "- Leadership qualities.\n"
        "- Ability to work in a team.\n"
        "- Strong problem-solving attitude.\n"
        "- Commitment to delivering quality products and meet project deadlines.\n"
    )

    parsed_jd = service.parse_job_description(jd)
    # 7 unique required technical skills (ReactJS duplicate collapsed; qualities & expectations excluded)
    assert len(parsed_jd["required_skills"]) == 7
    assert set(parsed_jd["required_skills"]) == {
        "React", "HTML", "CSS", "JavaScript", "REST APIs", "Responsive Design", "Git"
    }
    for qual in ("Communication", "Punctuality", "Time Management", "Leadership", "Teamwork", "Problem Solving"):
        assert qual in parsed_jd["professional_qualities"]
        assert qual not in parsed_jd["required_skills"]
    assert "Deliver quality products" in parsed_jd["general_expectations"]
    assert "Meet project deadlines" in parsed_jd["general_expectations"]

    # Example A (7/7 = 100%, with equivalent variants and NO explicit professional qualities in resume!)
    cand_a = (
        "Name: Aisha Patel\n"
        "Skills: ReactJS, HTML, CSS, JS, RESTful API, Responsive Web Design, Git\n"
        "Experience: Built web interfaces using JavaScript."
    )
    # Example B (5/7 = 71.43%, missing REST APIs & Responsive Web Design; has Communication & Teamwork & Leadership cues)
    cand_b = (
        "Name: Rohan Verma\n"
        "Skills: React.js, HTML, CSS, JavaScript, Git\n"
        "Experience: Strong communication skills, worked in a team on frontend apps, and led sprint demos."
    )
    # Example C (5/7 + extra skills Python, Java, MongoDB -> still 71.43%, extra skills excluded from missing)
    cand_c = (
        "Name: Sneha Gupta\n"
        "Skills: React.js, HTML, CSS, JavaScript, Git, Python, Java, MongoDB\n"
        "Experience: Also worked with Python, Java, MongoDB databases."
    )
    # Distinct technologies only (Angular, MySQL, Java, Python -> 0/7 = 0%)
    cand_diff = (
        "Name: Dev Roy\n"
        "Skills: Angular, MySQL, Java, Python\n"
        "Experience: Built Angular apps backed by MySQL and Java."
    )

    accepted, _ = service.parse_resume_uploads([
        ("cand_a.txt", cand_a.encode("utf-8")),
        ("cand_b.txt", cand_b.encode("utf-8")),
        ("cand_c.txt", cand_c.encode("utf-8")),
        ("cand_diff.txt", cand_diff.encode("utf-8")),
    ])
    ranked, _, _, _, _ = service.rank_candidates(accepted, jd)
    by_id = {r["candidate_id"]: r for r in ranked}

    # Case 1, 4, 5, 6, 8: 7/7 = 100% even without mentioning Communication/Punctuality/Leadership
    assert by_id["cand_a"]["overall_score"] == 100.0
    assert by_id["cand_a"]["job_match_label"] == "100%"
    assert by_id["cand_a"]["missing_skills"] == []
    a_quals = {q["quality"]: q["status"] for q in by_id["cand_a"]["professional_qualities"]}
    assert a_quals["Communication"] == "Not Mentioned"
    assert a_quals["Punctuality"] == "Not Mentioned"

    # Case 2: 5/7 = 71.43%
    assert by_id["cand_b"]["overall_score"] == 71.43
    assert by_id["cand_b"]["job_match_label"] == "71.43%"
    assert set(by_id["cand_b"]["missing_skills"]) == {"REST APIs", "Responsive Design"}
    b_quals = {q["quality"]: q["status"] for q in by_id["cand_b"]["professional_qualities"]}
    assert b_quals["Communication"] == "Found in Resume"
    assert b_quals["Teamwork"] == "Found in Resume"

    # Case 3: Extra skills (Python, Java, MongoDB) do NOT raise score past 71.43%
    assert by_id["cand_c"]["overall_score"] == 71.43
    assert {"Python", "Java", "MongoDB"}.issubset(set(by_id["cand_c"]["additional_skills"]))
    assert set(by_id["cand_c"]["missing_skills"]) == {"REST APIs", "Responsive Design"}

    # Case 7: Different technologies do NOT match (Angular!=React, MySQL!=MongoDB, Java!=JavaScript, Python!=Java)
    assert by_id["cand_diff"]["overall_score"] == 0.0
    assert by_id["cand_diff"]["matched_skills"] == []
    assert len(by_id["cand_diff"]["missing_skills"]) == 7

    # Context-aware Node -> Node.js vs biological "lymph node"
    assert find_skill_evidence("Built JavaScript backend server with Node and Express", "Node.js") == "Node"
    assert find_skill_evidence("Medical report noted lymph node examination", "Node.js") is None

    # Case 9: JD containing only behavioral qualities / expectations & zero technical skills -> Unable to calculate
    soft_only_jd = (
        "Role: Coordinator\n"
        "Professional Qualities: Good communication, punctuality, time management, teamwork.\n"
        "Expectations: Meet project deadlines and deliver quality products."
    )
    soft_parsed = service.parse_job_description(soft_only_jd)
    assert soft_parsed["required_skills"] == []
    assert "Communication" in soft_parsed["professional_qualities"]
    soft_ranked, _, _, _, _ = service.rank_candidates(accepted[:1], soft_only_jd)
    assert soft_ranked[0]["overall_score"] is None
    assert soft_ranked[0]["job_match_status"] == "unable_to_calculate"
    assert "Unable to calculate" in soft_ranked[0]["job_match_label"]


def test_plain_heading_jd_splits_responsibilities_and_required_skills():
    """Verify plain-text JD section headers without colons split cleanly (0-2 years -> Entry)."""
    service = AIScreeningService(use_sentence_transformers=False)
    jd = (
        "Frontend Developer — Entry Level\n"
        "Role: Frontend Developer\n"
        "Experience: 0–2 years\n"
        "Employment: Full-time\n\n"
        "Job Description\n"
        "We are looking for a Frontend Developer to create accessible, responsive web interfaces.\n\n"
        "Responsibilities\n"
        "- Follow accessibility, code quality, and version-control practices.\n\n"
        "Required Skills\n"
        "- Strong fundamentals in HTML, CSS, and JavaScript.\n"
        "- Familiarity with React, components, props, and state.\n"
        "- Understanding of responsive design and browser compatibility.\n"
        "- Basic knowledge of REST APIs, Git, and debugging.\n"
        "- Ability to work from UI designs or wireframes.\n"
    )
    parsed = service.parse_job_description(jd)
    assert parsed["skills_source"] == "required_skills_section"
    assert parsed["requirements_inferred"] is False
    assert parsed["required_experience_level"] == "Entry"
    assert "Debugging" in parsed["required_skills"]
    assert "UI Designs / Wireframes" in parsed["required_skills"]
    assert "Accessibility" not in parsed["required_skills"]
