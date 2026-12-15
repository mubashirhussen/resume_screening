import base64
import csv
import io
from datetime import datetime, timezone
from typing import Any, Dict, List, Literal, Optional
from urllib.parse import urlparse
from uuid import uuid4

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Response, UploadFile, status
from pydantic import BaseModel, Field

from ...utils.logger import setup_logger
from .auth import get_current_user, require_applicant, require_recruiter
from .screening import screening_service, screening_store

logger = setup_logger("nexus_hire.routes.portal")
router = APIRouter(prefix="/api/portal", tags=["portal"])

MAX_STORED_RESUME_BYTES = 4 * 1024 * 1024

ALLOWED_APPLICATION_STATUSES = (
    "applied",
    "submitted",
    "under_review",
    "shortlisted",
    "interview_scheduled",
    "rejected",
    "hired",
)


def _validate_optional_http_url(url: str, field_name: str) -> str:
    clean = (url or "").strip()
    if not clean:
        return ""
    parsed = urlparse(clean)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise HTTPException(status_code=422, detail=f"{field_name} must be a valid http:// or https:// URL.")
    return clean


def _validate_logo_value(logo: str) -> str:
    clean = (logo or "").strip()
    if not clean:
        return ""
    if clean.startswith("data:image/"):
        return clean[:400_000]
    return _validate_optional_http_url(clean, "Company logo URL")


def _is_deadline_expired(deadline: str) -> bool:
    clean = (deadline or "").strip()
    if not clean:
        return False
    try:
        dl_date = datetime.strptime(clean[:10], "%Y-%m-%d").date()
        today = datetime.now(timezone.utc).date()
        return dl_date < today
    except ValueError:
        return False


def _compose_jd_text(
    *,
    job_description: str,
    overview: str,
    responsibilities: str,
    required_qualifications: str,
    preferred_qualifications: str,
    required_skills: Optional[List[str]],
) -> str:
    if job_description and len(job_description.strip()) >= 10:
        return job_description.strip()
    parts = [p.strip() for p in (overview, responsibilities, required_qualifications, preferred_qualifications) if p and p.strip()]
    if required_skills:
        parts.append("Required Skills: " + ", ".join(required_skills))
    return "\n\n".join(parts).strip()


class JobPostingCreateRequest(BaseModel):
    title: str = Field(..., min_length=2, max_length=140)
    department: str = Field("General", min_length=1, max_length=80)
    job_description: str = Field("")
    required_skills: Optional[List[str]] = None
    preferred_skills: Optional[List[str]] = None
    status: Literal["draft", "open", "closed"] = "open"
    company_name: str = Field("", max_length=140)
    company_logo: str = Field("", max_length=500_000)
    employment_type: str = Field("Full-Time", max_length=60)
    experience_level: str = Field("", max_length=80)
    vacancies: int = Field(1, ge=1, le=500)
    country: str = Field("", max_length=80)
    state: str = Field("", max_length=80)
    city: str = Field("", max_length=80)
    work_mode: str = Field("Remote", max_length=40)
    overview: str = Field("", max_length=5000)
    responsibilities: str = Field("", max_length=5000)
    required_qualifications: str = Field("", max_length=4000)
    preferred_qualifications: str = Field("", max_length=4000)
    salary_range: str = Field("", max_length=120)
    benefits: str = Field("", max_length=3000)
    company_website: str = Field("", max_length=300)
    apply_url: str = Field("", max_length=400)
    contact_email: str = Field("", max_length=160)
    application_deadline: str = Field("", max_length=32)
    additional_instructions: str = Field("", max_length=2000)


class JobPostingUpdateRequest(BaseModel):
    title: Optional[str] = Field(None, min_length=2, max_length=140)
    department: Optional[str] = Field(None, min_length=1, max_length=80)
    job_description: Optional[str] = None
    required_skills: Optional[List[str]] = None
    preferred_skills: Optional[List[str]] = None
    status: Optional[Literal["draft", "open", "closed"]] = None
    company_name: Optional[str] = Field(None, max_length=140)
    company_logo: Optional[str] = Field(None, max_length=500_000)
    employment_type: Optional[str] = Field(None, max_length=60)
    experience_level: Optional[str] = Field(None, max_length=80)
    vacancies: Optional[int] = Field(None, ge=1, le=500)
    country: Optional[str] = Field(None, max_length=80)
    state: Optional[str] = Field(None, max_length=80)
    city: Optional[str] = Field(None, max_length=80)
    work_mode: Optional[str] = Field(None, max_length=40)
    overview: Optional[str] = Field(None, max_length=5000)
    responsibilities: Optional[str] = Field(None, max_length=5000)
    required_qualifications: Optional[str] = Field(None, max_length=4000)
    preferred_qualifications: Optional[str] = Field(None, max_length=4000)
    salary_range: Optional[str] = Field(None, max_length=120)
    benefits: Optional[str] = Field(None, max_length=3000)
    company_website: Optional[str] = Field(None, max_length=300)
    apply_url: Optional[str] = Field(None, max_length=400)
    contact_email: Optional[str] = Field(None, max_length=160)
    application_deadline: Optional[str] = Field(None, max_length=32)
    additional_instructions: Optional[str] = Field(None, max_length=2000)


class ApplicationStatusRequest(BaseModel):
    status: Literal[
        "applied",
        "submitted",
        "under_review",
        "shortlisted",
        "interview_scheduled",
        "rejected",
        "hired",
    ]
    recruiter_notes: Optional[str] = Field(None, max_length=2000)


def _require_posting_owner(posting_id: str, recruiter: Dict[str, Any]) -> Dict[str, Any]:
    posting = screening_store.get_job_posting(posting_id)
    if not posting:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Job posting not found.")
    if posting["owner_user_id"] != recruiter["user_id"]:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You are not authorized to manage another recruiter's job posting.",
        )
    return posting


@router.get("/jobs")
def list_portal_jobs(
    scope: Literal["mine", "open"] = Query("open"),
    q: str = Query("", max_length=120),
    location: str = Query("", max_length=100),
    employment_type: str = Query("", max_length=60),
    experience_level: str = Query("", max_length=80),
    work_mode: str = Query("", max_length=40),
    skill: str = Query("", max_length=80),
    current_user: Dict[str, Any] = Depends(get_current_user),
):
    if scope == "mine":
        if current_user.get("role") != "recruiter":
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Only recruiters can list owned job postings.",
            )
        postings = screening_store.list_job_postings(owner_user_id=current_user["user_id"])
        return {"jobs": postings}

    postings = [
        p
        for p in screening_store.list_job_postings(status="open")
        if not _is_deadline_expired(p.get("application_deadline", ""))
    ]

    q_clean = q.strip().lower()
    loc_clean = location.strip().lower()
    emp_clean = employment_type.strip().lower()
    exp_clean = experience_level.strip().lower()
    mode_clean = work_mode.strip().lower()
    skill_clean = skill.strip().lower()

    if q_clean:
        postings = [
            p
            for p in postings
            if q_clean in p.get("title", "").lower()
            or q_clean in p.get("company_name", "").lower()
            or q_clean in p.get("department", "").lower()
            or q_clean in p.get("job_description", "").lower()
        ]
    if loc_clean:
        postings = [p for p in postings if loc_clean in p.get("location", "").lower()]
    if emp_clean:
        postings = [p for p in postings if emp_clean in p.get("employment_type", "").lower()]
    if exp_clean:
        postings = [p for p in postings if exp_clean in p.get("experience_level", "").lower()]
    if mode_clean:
        postings = [p for p in postings if p.get("work_mode", "").lower() == mode_clean]
    if skill_clean:
        postings = [
            p
            for p in postings
            if any(skill_clean in str(s).lower() for s in p.get("required_skills", []))
        ]

    if current_user.get("role") == "applicant":
        saved_ids = set(screening_store.list_saved_job_ids(current_user["user_id"]))
        applied_ids = {
            a["posting_id"] for a in screening_store.list_applications_for_applicant(current_user["user_id"])
        }
        for p in postings:
            p["is_saved"] = p["posting_id"] in saved_ids
            p["has_applied"] = p["posting_id"] in applied_ids

    return {"jobs": postings}


@router.get("/jobs/{posting_id}")
def get_portal_job_detail(
    posting_id: str,
    current_user: Dict[str, Any] = Depends(get_current_user),
):
    posting = screening_store.get_job_posting(posting_id)
    if not posting:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Job posting not found.")

    is_owner = current_user.get("role") == "recruiter" and posting["owner_user_id"] == current_user["user_id"]
    if not is_owner and (
        posting["status"] != "open" or _is_deadline_expired(posting.get("application_deadline", ""))
    ):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Job posting is not currently open.")

    if current_user.get("role") == "applicant":
        saved_ids = set(screening_store.list_saved_job_ids(current_user["user_id"]))
        applied_ids = {
            a["posting_id"] for a in screening_store.list_applications_for_applicant(current_user["user_id"])
        }
        posting["is_saved"] = posting_id in saved_ids
        posting["has_applied"] = posting_id in applied_ids
    return {"job": posting}


@router.post("/jobs", status_code=status.HTTP_201_CREATED)
def publish_job_posting(
    payload: JobPostingCreateRequest,
    recruiter: Dict[str, Any] = Depends(require_recruiter),
):
    jd_clean = _compose_jd_text(
        job_description=payload.job_description,
        overview=payload.overview,
        responsibilities=payload.responsibilities,
        required_qualifications=payload.required_qualifications,
        preferred_qualifications=payload.preferred_qualifications,
        required_skills=payload.required_skills,
    )
    if len(jd_clean) < 10:
        raise HTTPException(
            status_code=422,
            detail="Job overview or description must contain at least 10 characters.",
        )

    company_website = _validate_optional_http_url(payload.company_website, "Company website")
    apply_url = _validate_optional_http_url(payload.apply_url, "Application URL")
    company_logo = _validate_logo_value(payload.company_logo)

    req_skills = screening_service.extract_required_skills(jd_clean, payload.required_skills)
    pref_skills = [s.strip() for s in (payload.preferred_skills or []) if s and s.strip()]
    posting = screening_store.create_job_posting(
        posting_id=uuid4().hex[:12],
        owner_user_id=recruiter["user_id"],
        owner_name=recruiter.get("full_name") or recruiter.get("username") or "Recruiter",
        title=payload.title,
        department=payload.department,
        job_description=jd_clean,
        required_skills=req_skills,
        status=payload.status,
        company_name=payload.company_name or recruiter.get("company", ""),
        company_logo=company_logo,
        employment_type=payload.employment_type,
        experience_level=payload.experience_level,
        vacancies=payload.vacancies,
        country=payload.country,
        state=payload.state,
        city=payload.city,
        work_mode=payload.work_mode,
        overview=payload.overview or jd_clean,
        responsibilities=payload.responsibilities,
        required_qualifications=payload.required_qualifications,
        preferred_qualifications=payload.preferred_qualifications,
        preferred_skills=pref_skills,
        salary_range=payload.salary_range,
        benefits=payload.benefits,
        company_website=company_website,
        apply_url=apply_url,
        contact_email=payload.contact_email or recruiter.get("email", ""),
        application_deadline=payload.application_deadline,
        additional_instructions=payload.additional_instructions,
    )
    return {"job": posting}


@router.patch("/jobs/{posting_id}")
def update_job_posting(
    posting_id: str,
    payload: JobPostingUpdateRequest,
    recruiter: Dict[str, Any] = Depends(require_recruiter),
):
    existing = _require_posting_owner(posting_id, recruiter)
    raw_fields = payload.model_dump(exclude_none=True)
    if "company_website" in raw_fields:
        raw_fields["company_website"] = _validate_optional_http_url(raw_fields["company_website"], "Company website")
    if "apply_url" in raw_fields:
        raw_fields["apply_url"] = _validate_optional_http_url(raw_fields["apply_url"], "Application URL")
    if "company_logo" in raw_fields:
        raw_fields["company_logo"] = _validate_logo_value(raw_fields["company_logo"])

    if any(k in raw_fields for k in ("overview", "responsibilities", "required_qualifications", "job_description", "required_skills")):
        composed_jd = _compose_jd_text(
            job_description=raw_fields.get("job_description", existing.get("job_description", "")),
            overview=raw_fields.get("overview", existing.get("overview", "")),
            responsibilities=raw_fields.get("responsibilities", existing.get("responsibilities", "")),
            required_qualifications=raw_fields.get("required_qualifications", existing.get("required_qualifications", "")),
            preferred_qualifications=raw_fields.get("preferred_qualifications", existing.get("preferred_qualifications", "")),
            required_skills=raw_fields.get("required_skills", existing.get("required_skills")),
        )
        if composed_jd:
            raw_fields["job_description"] = composed_jd
            if "required_skills" in raw_fields:
                raw_fields["required_skills"] = screening_service.extract_required_skills(
                    composed_jd, raw_fields["required_skills"]
                )

    updated = screening_store.update_job_posting(posting_id, raw_fields)
    return {"job": updated}


@router.delete("/jobs/{posting_id}")
def remove_job_posting(
    posting_id: str,
    recruiter: Dict[str, Any] = Depends(require_recruiter),
):
    _require_posting_owner(posting_id, recruiter)
    screening_store.delete_job_posting(posting_id)
    return {"deleted": posting_id}


@router.post("/jobs/{posting_id}/apply", status_code=status.HTTP_201_CREATED)
async def apply_to_job(
    posting_id: str,
    file: UploadFile = File(...),
    cover_letter: str = Form(""),
    applicant: Dict[str, Any] = Depends(require_applicant),
):
    posting = screening_store.get_job_posting(posting_id)
    if not posting:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Job posting not found.")
    if posting["status"] != "open":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="This job posting is closed and no longer accepting applications.",
        )
    if _is_deadline_expired(posting.get("application_deadline", "")):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="The application deadline for this job has passed.",
        )
    if (posting.get("apply_url") or "").strip():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="This job accepts applications exclusively on the company's external apply URL.",
        )
    if screening_store.has_applicant_applied(posting_id, applicant["user_id"]):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="You have already submitted an application for this job.",
        )

    raw_bytes = await file.read()
    filename = file.filename or "resume.pdf"
    accepted, skipped = screening_service.parse_resume_uploads([(filename, raw_bytes)])
    if not accepted:
        reason = skipped[0]["reason"] if skipped else "Could not extract readable text from the uploaded resume."
        raise HTTPException(status_code=422, detail=reason)

    candidate = accepted[0]
    ranked, _, _, _, _ = screening_service.rank_candidates(
        candidates=[candidate],
        job_description=posting["job_description"],
        required_skills=posting["required_skills"],
    )
    if not ranked:
        raise HTTPException(status_code=422, detail="Could not score uploaded resume against the job description.")

    scored = ranked[0]
    candidate_with_feedback = dict(candidate)
    candidate_with_feedback["evaluation_feedback"] = {
        "target_role": str(scored.get("target_role", posting["title"])),
        "role_alignment": str(scored.get("role_alignment", "Not specified")),
        "job_match_status": str(scored.get("job_match_status", "scored")),
        "job_match_label": str(scored.get("job_match_label", "0%")),
        "keyword_score": float(scored.get("keyword_score", 0.0)),
        "semantic_score": float(scored.get("semantic_score", 0.0)),
        "score_explanation": str(scored.get("score_explanation", "")),
        "resume_gaps": list(scored.get("resume_gaps", [])),
        "partial_skills": list(scored.get("partial_skills", [])),
        "additional_skills": list(scored.get("additional_skills", [])),
        "professional_qualities": list(scored.get("professional_qualities", [])),
        "matched_preferred_skills": list(scored.get("matched_preferred_skills", [])),
        "missing_preferred_skills": list(scored.get("missing_preferred_skills", [])),
        "skill_evidence": dict(scored.get("skill_evidence", {})),
    }
    numeric_score = float(scored["overall_score"]) if scored.get("overall_score") is not None else 0.0
    stored_b64 = base64.b64encode(raw_bytes).decode("ascii") if len(raw_bytes) <= MAX_STORED_RESUME_BYTES else ""
    resume_mime = file.content_type or "application/octet-stream"

    app_record = screening_store.upsert_job_application(
        application_id=uuid4().hex[:12],
        posting_id=posting_id,
        applicant_user_id=applicant["user_id"],
        applicant_name=applicant.get("full_name") or applicant.get("username") or candidate.get("candidate_name", "Applicant"),
        applicant_email=applicant["email"],
        resume_filename=filename,
        parsed_candidate=candidate_with_feedback,
        ai_match_score=numeric_score,
        predicted_role=str(scored["predicted_role"]),
        matched_skills=list(scored["matched_skills"]),
        missing_skills=list(scored["missing_skills"]),
        cover_letter=cover_letter[:4000],
        resume_data_b64=stored_b64,
        resume_mime=resume_mime,
        status="applied",
    )
    return {"application": app_record, "message": "Application submitted successfully."}


@router.get("/my-applications")
def list_my_applications(applicant: Dict[str, Any] = Depends(require_applicant)):
    apps = screening_store.list_applications_for_applicant(applicant["user_id"])
    return {"applications": apps}


@router.get("/saved-jobs")
def get_saved_jobs(applicant: Dict[str, Any] = Depends(require_applicant)):
    jobs = [
        j
        for j in screening_store.list_saved_jobs(applicant["user_id"])
        if j["status"] == "open" and not _is_deadline_expired(j.get("application_deadline", ""))
    ]
    applied_ids = {a["posting_id"] for a in screening_store.list_applications_for_applicant(applicant["user_id"])}
    for j in jobs:
        j["is_saved"] = True
        j["has_applied"] = j["posting_id"] in applied_ids
    return {"jobs": jobs}


@router.post("/jobs/{posting_id}/save", status_code=status.HTTP_201_CREATED)
def save_job_for_applicant(
    posting_id: str,
    applicant: Dict[str, Any] = Depends(require_applicant),
):
    posting = screening_store.get_job_posting(posting_id)
    if not posting or posting["status"] != "open":
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Open job posting not found.")
    screening_store.save_bookmark_job(applicant["user_id"], posting_id)
    return {"saved": True, "posting_id": posting_id}


@router.delete("/jobs/{posting_id}/save")
def unsave_job_for_applicant(
    posting_id: str,
    applicant: Dict[str, Any] = Depends(require_applicant),
):
    screening_store.unsave_bookmark_job(applicant["user_id"], posting_id)
    return {"saved": False, "posting_id": posting_id}


@router.get("/applicant/overview")
def get_applicant_overview(applicant: Dict[str, Any] = Depends(require_applicant)):
    apps = screening_store.list_applications_for_applicant(applicant["user_id"])
    saved = screening_store.list_saved_jobs(applicant["user_id"])
    open_jobs = [
        j
        for j in screening_store.list_job_postings(status="open")
        if not _is_deadline_expired(j.get("application_deadline", ""))
    ]
    applied_ids = {a["posting_id"] for a in apps}
    saved_ids = {j["posting_id"] for j in saved}
    for j in open_jobs:
        j["is_saved"] = j["posting_id"] in saved_ids
        j["has_applied"] = j["posting_id"] in applied_ids

    bio_text = " ".join(
        [
            applicant.get("job_title", ""),
            applicant.get("bio", ""),
            applicant.get("department", ""),
        ]
    ).lower()
    profile_tokens = {tok.strip(",.") for tok in bio_text.split() if len(tok.strip(",.")) >= 2}
    if apps:
        for s in apps[0].get("candidate_skills", []):
            profile_tokens.add(str(s).lower())

    def _rec_score(job: Dict[str, Any]) -> tuple[int, str]:
        hits = sum(
            1
            for s in job.get("required_skills", [])
            if str(s).lower() in bio_text or any(tok in str(s).lower() for tok in profile_tokens)
        )
        title_hit = 2 if any(tok in job.get("title", "").lower() for tok in profile_tokens) else 0
        return (hits + title_hit, job.get("created_at", ""))

    recommended = sorted(
        [j for j in open_jobs if j["posting_id"] not in applied_ids],
        key=_rec_score,
        reverse=True,
    )[:4]

    fields_for_completion = [
        applicant.get("full_name", ""),
        applicant.get("phone", ""),
        applicant.get("job_title", ""),
        applicant.get("location", ""),
        applicant.get("bio", ""),
    ]
    filled = sum(1 for v in fields_for_completion if str(v).strip())
    profile_completion = int(round((filled / len(fields_for_completion)) * 100))

    notifications = [
        {
            "title": f"{a['job_title']} ({a.get('company_name') or 'Employer'})",
            "status": a["status"],
            "updated_at": a.get("updated_at") or a.get("created_at"),
            "recruiter_notes": a.get("recruiter_notes", ""),
        }
        for a in apps[:8]
    ]

    return {
        "total_applications": len(apps),
        "under_review": sum(1 for a in apps if a["status"] == "under_review"),
        "shortlisted": sum(1 for a in apps if a["status"] in {"shortlisted", "hired"}),
        "upcoming_interviews": sum(1 for a in apps if a["status"] == "interview_scheduled"),
        "saved_jobs_count": len(saved),
        "profile_completion": profile_completion,
        "recommended_jobs": recommended,
        "recent_jobs": open_jobs[:6],
        "notifications": notifications,
    }


@router.get("/recruiter/overview")
def get_recruiter_overview(recruiter: Dict[str, Any] = Depends(require_recruiter)):
    postings = screening_store.list_job_postings(owner_user_id=recruiter["user_id"])
    apps = screening_store.list_applications_for_recruiter(recruiter["user_id"])
    return {
        "total_jobs": len(postings),
        "active_jobs": sum(1 for p in postings if p["status"] == "open"),
        "draft_jobs": sum(1 for p in postings if p["status"] == "draft"),
        "closed_jobs": sum(1 for p in postings if p["status"] == "closed"),
        "total_applications": len(apps),
        "under_review": sum(1 for a in apps if a["status"] in {"under_review", "applied", "submitted"}),
        "shortlisted": sum(1 for a in apps if a["status"] in {"shortlisted", "interview_scheduled", "hired"}),
        "recent_applications": apps[:6],
        "recent_jobs": postings[:6],
    }


@router.get("/applications")
def list_all_recruiter_applications(
    posting_id: str = Query("", max_length=32),
    status_filter: str = Query("", alias="status", max_length=40),
    search: str = Query("", max_length=120),
    recruiter: Dict[str, Any] = Depends(require_recruiter),
):
    apps = screening_store.list_applications_for_recruiter(recruiter["user_id"])
    if posting_id.strip():
        apps = [a for a in apps if a["posting_id"] == posting_id.strip()]
    if status_filter.strip():
        apps = [a for a in apps if a["status"] == status_filter.strip()]
    if search.strip():
        sq = search.strip().lower()
        apps = [
            a
            for a in apps
            if sq in a.get("applicant_name", "").lower()
            or sq in a.get("applicant_email", "").lower()
            or sq in a.get("job_title", "").lower()
            or sq in a.get("company_name", "").lower()
            or any(sq in str(sk).lower() for sk in a.get("candidate_skills", []))
        ]
    return {"applications": apps}


@router.get("/applications/export")
def export_recruiter_applications_csv(
    posting_id: str = Query("", max_length=32),
    status_filter: str = Query("", alias="status", max_length=40),
    recruiter: Dict[str, Any] = Depends(require_recruiter),
):
    apps = screening_store.list_applications_for_recruiter(recruiter["user_id"])
    if posting_id.strip():
        apps = [a for a in apps if a["posting_id"] == posting_id.strip()]
    if status_filter.strip():
        apps = [a for a in apps if a["status"] == status_filter.strip()]

    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(
        [
            "Candidate Name",
            "Candidate Email",
            "Applied Job Role",
            "Company Name",
            "Application Date",
            "Resume File",
            "Skills",
            "Experience",
            "Application Status",
            "AI Match Score (%)",
        ]
    )
    for a in apps:
        writer.writerow(
            [
                a.get("applicant_name", ""),
                a.get("applicant_email", ""),
                a.get("job_title", ""),
                a.get("company_name", ""),
                a.get("created_at", ""),
                a.get("resume_filename", ""),
                "; ".join(a.get("candidate_skills", [])),
                a.get("candidate_experience", ""),
                a.get("status", ""),
                round(float(a.get("ai_match_score", 0.0)), 1),
            ]
        )
    return Response(
        content=buf.getvalue(),
        media_type="text/csv",
        headers={"Content-Disposition": 'attachment; filename="NexusHire_Applications.csv"'},
    )


@router.get("/applications/{application_id}/resume")
def download_application_resume(
    application_id: str,
    current_user: Dict[str, Any] = Depends(get_current_user),
):
    rec = screening_store.get_application_resume(application_id)
    if not rec:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Application not found.")
    is_owner = current_user.get("role") == "recruiter" and rec.get("posting_owner_id") == current_user["user_id"]
    is_self = current_user.get("role") == "applicant" and rec.get("applicant_user_id") == current_user["user_id"]
    if not (is_owner or is_self):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Not authorized to access this resume.")

    b64 = rec.get("resume_data_b64") or ""
    if not b64:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Original resume binary is not stored for this submission.",
        )
    raw = base64.b64decode(b64)
    filename = (rec.get("resume_filename") or "resume.pdf").replace('"', "")
    mime = rec.get("resume_mime") or "application/octet-stream"
    return Response(
        content=raw,
        media_type=mime,
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.get("/jobs/{posting_id}/applications")
def list_posting_applications(
    posting_id: str,
    recruiter: Dict[str, Any] = Depends(require_recruiter),
):
    posting = _require_posting_owner(posting_id, recruiter)
    apps = screening_store.list_applications_for_posting(posting_id)
    return {"job": posting, "applications": apps}


@router.post("/jobs/{posting_id}/rank-applicants")
def rank_posting_applicants(
    posting_id: str,
    recruiter: Dict[str, Any] = Depends(require_recruiter),
):
    posting = _require_posting_owner(posting_id, recruiter)
    apps = screening_store.list_applications_for_posting(posting_id)
    if not apps:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No applications have been submitted for this job posting yet.",
        )

    candidates = []
    for app in apps:
        cand = dict(app["parsed_candidate"])
        cand["candidate_name"] = app["applicant_name"]
        candidates.append(cand)

    ranked, extra_skipped, resolved_skills, norm_kw, norm_sem = screening_service.rank_candidates(
        candidates=candidates,
        job_description=posting["job_description"],
        required_skills=posting["required_skills"],
    )
    jd_meta = getattr(screening_service, "last_jd_meta", {}) or {}
    session_id = uuid4().hex[:12]
    session_data = {
        "session_id": session_id,
        "owner_user_id": recruiter["user_id"],
        "job_description": posting["job_description"],
        "target_role": jd_meta.get("target_role", posting["title"]),
        "required_skills": resolved_skills,
        "preferred_skills": jd_meta.get("preferred_skills", []),
        "professional_qualities": jd_meta.get("professional_qualities", []),
        "general_expectations": jd_meta.get("general_expectations", []),
        "keyword_weight": norm_kw,
        "semantic_weight": norm_sem,
        "scoring_backend": screening_service.semantic_backend,
        "total_uploaded": len(candidates),
        "processed_count": len(ranked),
        "skipped_count": len(extra_skipped),
        "ranked_candidates": ranked,
        "skipped_files": extra_skipped,
    }
    screening_store.save_session(session_data)
    return session_data


@router.patch("/applications/{application_id}/status")
def set_application_status(
    application_id: str,
    payload: ApplicationStatusRequest,
    recruiter: Dict[str, Any] = Depends(require_recruiter),
):
    app = screening_store.get_job_application(application_id)
    if not app:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Application not found.")
    if app.get("posting_owner_id") != recruiter["user_id"]:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You are not authorized to update applications for another recruiter's posting.",
        )
    updated = screening_store.update_application_status(
        application_id,
        payload.status,
        recruiter_notes=payload.recruiter_notes,
    )
    return {"application": updated}
