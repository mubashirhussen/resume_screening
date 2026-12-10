from typing import Any, Dict, List, Literal, Optional
from uuid import uuid4

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile, status
from pydantic import BaseModel, Field

from ...utils.logger import setup_logger
from .auth import get_current_user, require_applicant, require_recruiter
from .screening import screening_service, screening_store

logger = setup_logger("nexus_hire.routes.portal")
router = APIRouter(prefix="/api/portal", tags=["portal"])


class JobPostingCreateRequest(BaseModel):
    title: str = Field(..., min_length=2, max_length=140)
    department: str = Field("General", min_length=2, max_length=80)
    job_description: str = Field(..., min_length=10)
    required_skills: Optional[List[str]] = None


class JobPostingStatusRequest(BaseModel):
    status: Literal["open", "closed"]


class ApplicationStatusRequest(BaseModel):
    status: Literal["submitted", "shortlisted", "rejected"]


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

    postings = screening_store.list_job_postings(status="open")
    return {"jobs": postings}


@router.post("/jobs", status_code=status.HTTP_201_CREATED)
def publish_job_posting(
    payload: JobPostingCreateRequest,
    recruiter: Dict[str, Any] = Depends(require_recruiter),
):
    jd_clean = payload.job_description.strip()
    if len(jd_clean) < 10:
        raise HTTPException(
            status_code=422,
            detail="Job description must contain at least 10 non-whitespace characters.",
        )
    req_skills = screening_service.extract_required_skills(jd_clean, payload.required_skills)
    posting = screening_store.create_job_posting(
        posting_id=uuid4().hex[:12],
        owner_user_id=recruiter["user_id"],
        owner_name=recruiter.get("full_name") or recruiter.get("username") or "Recruiter",
        title=payload.title,
        department=payload.department,
        job_description=jd_clean,
        required_skills=req_skills,
        status="open",
    )
    return {"job": posting}


@router.patch("/jobs/{posting_id}")
def update_job_posting_status(
    posting_id: str,
    payload: JobPostingStatusRequest,
    recruiter: Dict[str, Any] = Depends(require_recruiter),
):
    _require_posting_owner(posting_id, recruiter)
    updated = screening_store.update_job_posting_status(posting_id, payload.status)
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
    )
    return {"application": app_record, "message": "Application submitted successfully."}


@router.get("/my-applications")
def list_my_applications(applicant: Dict[str, Any] = Depends(require_applicant)):
    apps = screening_store.list_applications_for_applicant(applicant["user_id"])
    return {"applications": apps}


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
    updated = screening_store.update_application_status(application_id, payload.status)
    return {"application": updated}
