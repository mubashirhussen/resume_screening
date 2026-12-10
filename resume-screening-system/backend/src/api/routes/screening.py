import re
from typing import Any, Dict, List, Optional, Tuple
from uuid import uuid4

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import Response

from ...config import settings
from ...repositories.screening_store import ScreeningStore
from ...schemas.screening import (
    HealthResponse,
    JobSubmissionRequest,
    JobSubmissionResponse,
    ParsedCandidateOut,
    RankBatchRequest,
    ScreeningSessionResponse,
    SessionSummaryOut,
    UploadBatchResponse,
)
from ...services.ai_screening_service import AIScreeningService, normalize_skills
from ...utils.logger import setup_logger
from .auth import require_recruiter_if_enabled

logger = setup_logger("nexus_hire.routes.screening")
router = APIRouter(prefix="/api/screening", tags=["screening"])

# Singleton model instance and SQLite persistence store
screening_service = AIScreeningService()
screening_store = ScreeningStore(settings.SCREENING_DB_PATH)


def _parse_skills_csv(raw: Optional[str]) -> Optional[List[str]]:
    if not raw or not raw.strip():
        return None
    items = normalize_skills(raw)
    return items or None


async def _read_upload_files(files: List[UploadFile]) -> List[Tuple[str, bytes]]:
    payload: List[Tuple[str, bytes]] = []
    for upload in files:
        raw_bytes = await upload.read()
        payload.append((upload.filename or "resume.pdf", raw_bytes))
    return payload


def _check_ownership(owner_user_id: Optional[str], current_user: Optional[Dict[str, Any]]) -> None:
    if not settings.REQUIRE_AUTH or current_user is None:
        return
    if owner_user_id != current_user["user_id"]:
        raise HTTPException(status_code=403, detail="You are not authorized to access this resource.")


@router.get("/health", response_model=HealthResponse)
def health_check():
    return HealthResponse(
        status="ok",
        role_model_ready=screening_service.role_model is not None,
        semantic_backend=screening_service.semantic_backend,
        unique_training_profiles=screening_service.unique_training_profiles,
        dataset_note=(
            f"Skill-group role classifier trained on {screening_service.unique_training_profiles} deduplicated profiles from "
            "candidates_dataset_unique.csv; not production-validated on real-world resumes."
        ),
    )


@router.post("/resumes/upload", response_model=UploadBatchResponse)
async def upload_resumes(
    files: List[UploadFile] = File(...),
    batch_id: Optional[str] = Form(None),
    current_user: Optional[Dict[str, Any]] = Depends(require_recruiter_if_enabled),
):
    if not files:
        raise HTTPException(status_code=400, detail="At least one resume file is required.")

    owner_id = current_user["user_id"] if current_user else None
    existing_batch: Optional[Dict[str, Any]] = None
    resolved_batch_id = (batch_id or "").strip() or uuid4().hex[:12]

    if batch_id and batch_id.strip():
        existing_batch = screening_store.get_batch(resolved_batch_id)
        if existing_batch is None:
            raise HTTPException(status_code=404, detail=f"Upload batch '{resolved_batch_id}' not found.")
        _check_ownership(existing_batch.get("owner_user_id"), current_user)
        owner_id = existing_batch.get("owner_user_id")

    raw_files = await _read_upload_files(files)
    accepted, skipped = screening_service.parse_resume_uploads(raw_files)

    if existing_batch is not None:
        existing_texts = {
            re.sub(r"\s+", " ", (c.get("resume_text") or "").lower()).strip()
            for c in existing_batch["candidates"]
            if c.get("resume_text")
        }
        deduped_accepted: List[Dict[str, Any]] = []
        for cand in accepted:
            norm_text = re.sub(r"\s+", " ", (cand.get("resume_text") or "").lower()).strip()
            if norm_text and norm_text in existing_texts:
                skipped.append(
                    {
                        "filename": cand["filename"],
                        "status": "duplicate",
                        "reason": "Duplicate resume content in batch.",
                    }
                )
                continue
            if norm_text:
                existing_texts.add(norm_text)
            deduped_accepted.append(cand)

        total_uploaded = existing_batch["total_uploaded"] + len(raw_files)
        all_accepted = existing_batch["candidates"] + deduped_accepted
        all_skipped = existing_batch["skipped_files"] + skipped
    else:
        total_uploaded = len(raw_files)
        all_accepted = accepted
        all_skipped = skipped

    screening_store.save_batch(
        resolved_batch_id,
        total_uploaded,
        all_accepted,
        all_skipped,
        owner_user_id=owner_id,
    )

    return UploadBatchResponse(
        batch_id=resolved_batch_id,
        uploaded_count=len(all_accepted),
        skipped_count=len(all_skipped),
        candidates=[
            ParsedCandidateOut(
                candidate_id=c["candidate_id"],
                candidate_name=c.get("candidate_name", "Not specified"),
                filename=c["filename"],
                skills=c["skills"],
                qualification=c["qualification"],
                experience_level=c["experience_level"],
                experience_years=c.get("experience_years", "Not specified"),
                extraction_method=c.get("extraction_method", "pdf_text"),
            )
            for c in all_accepted
        ],
        skipped_files=all_skipped,
    )


@router.post("/jobs", response_model=JobSubmissionResponse)
def submit_job_description(
    payload: JobSubmissionRequest,
    current_user: Optional[Dict[str, Any]] = Depends(require_recruiter_if_enabled),
):
    job_id = uuid4().hex[:12]
    req_skills = screening_service.extract_required_skills(
        payload.job_description, payload.required_skills
    )
    owner_id = current_user["user_id"] if current_user else None
    job_record = {
        "job_id": job_id,
        "owner_user_id": owner_id,
        "job_description": payload.job_description,
        "required_skills": req_skills,
        "keyword_weight": payload.keyword_weight,
        "semantic_weight": payload.semantic_weight,
    }
    screening_store.save_job(job_record)
    return JobSubmissionResponse(**job_record)


@router.get("/jobs", response_model=List[JobSubmissionResponse])
def list_submitted_jobs(
    limit: int = Query(20, ge=1, le=100),
    current_user: Optional[Dict[str, Any]] = Depends(require_recruiter_if_enabled),
):
    owner_id = current_user["user_id"] if (settings.REQUIRE_AUTH and current_user) else None
    return [JobSubmissionResponse(**job) for job in screening_store.list_jobs(limit=limit, owner_user_id=owner_id)]


@router.post("/batches/{batch_id}/rank", response_model=ScreeningSessionResponse)
def rank_uploaded_batch(
    batch_id: str,
    payload: RankBatchRequest,
    current_user: Optional[Dict[str, Any]] = Depends(require_recruiter_if_enabled),
):
    batch = screening_store.get_batch(batch_id)
    if batch is None:
        raise HTTPException(status_code=404, detail=f"Upload batch '{batch_id}' not found.")
    _check_ownership(batch.get("owner_user_id"), current_user)

    if payload.job_id:
        job = screening_store.get_job(payload.job_id)
        if job is None:
            raise HTTPException(status_code=404, detail=f"Job '{payload.job_id}' not found.")
        _check_ownership(job.get("owner_user_id"), current_user)
        jd_text = job["job_description"]
        req_skills = payload.required_skills or job["required_skills"]
        kw_w = job["keyword_weight"]
        sem_w = job["semantic_weight"]
    else:
        jd_text = (payload.job_description or "").strip()
        if len(jd_text) < 10:
            raise HTTPException(
                status_code=422,
                detail="Provide a valid job_id or a job_description with at least 10 characters.",
            )
        req_skills = payload.required_skills
        kw_w = payload.keyword_weight
        sem_w = payload.semantic_weight

    ranked, extra_skipped, resolved_skills, norm_kw, norm_sem = screening_service.rank_candidates(
        candidates=batch["candidates"],
        job_description=jd_text,
        required_skills=req_skills,
        keyword_weight=kw_w,
        semantic_weight=sem_w,
    )
    jd_meta = getattr(screening_service, "last_jd_meta", {}) or {}
    all_skipped = batch["skipped_files"] + extra_skipped
    session_id = uuid4().hex[:12]
    owner_id = current_user["user_id"] if current_user else None
    session_data = {
        "session_id": session_id,
        "owner_user_id": owner_id,
        "job_description": jd_text,
        "target_role": jd_meta.get("target_role", "Not specified"),
        "required_skills": resolved_skills,
        "preferred_skills": jd_meta.get("preferred_skills", []),
        "professional_qualities": jd_meta.get("professional_qualities", []),
        "general_expectations": jd_meta.get("general_expectations", []),
        "requirement_weights": jd_meta.get("requirement_weights", {}),
        "skills_source": jd_meta.get("skills_source", "required_skills_section"),
        "requirements_inferred": bool(jd_meta.get("requirements_inferred", False)),
        "required_qualification": jd_meta.get("required_qualification", "Not specified"),
        "required_experience_level": jd_meta.get("required_experience_level", "Not specified"),
        "jd_warnings": jd_meta.get("jd_warnings", []),
        "keyword_weight": norm_kw,
        "semantic_weight": norm_sem,
        "scoring_backend": screening_service.semantic_backend,
        "total_uploaded": batch["total_uploaded"],
        "processed_count": len(ranked),
        "skipped_count": len(all_skipped),
        "ranked_candidates": ranked,
        "skipped_files": all_skipped,
    }
    screening_store.save_session(session_data)
    return ScreeningSessionResponse(**session_data)


@router.post("/screen", response_model=ScreeningSessionResponse)
async def screen_resumes_one_shot(
    job_description: str = Form(...),
    required_skills: Optional[str] = Form(None),
    keyword_weight: float = Form(0.55),
    semantic_weight: float = Form(0.45),
    files: List[UploadFile] = File(...),
    current_user: Optional[Dict[str, Any]] = Depends(require_recruiter_if_enabled),
):
    jd_clean = job_description.strip()
    if len(jd_clean) < 10:
        raise HTTPException(
            status_code=422,
            detail="Job description must contain at least 10 non-whitespace characters.",
        )
    if not files:
        raise HTTPException(status_code=400, detail="Please upload at least one resume file.")
    if keyword_weight < 0 or semantic_weight < 0 or (keyword_weight + semantic_weight) <= 0:
        raise HTTPException(
            status_code=422,
            detail="keyword_weight and semantic_weight must be non-negative and sum to > 0.",
        )

    raw_files = await _read_upload_files(files)
    accepted, skipped = screening_service.parse_resume_uploads(raw_files)
    parsed_req = _parse_skills_csv(required_skills)

    ranked, extra_skipped, resolved_skills, norm_kw, norm_sem = screening_service.rank_candidates(
        candidates=accepted,
        job_description=jd_clean,
        required_skills=parsed_req,
        keyword_weight=keyword_weight,
        semantic_weight=semantic_weight,
    )

    jd_meta = getattr(screening_service, "last_jd_meta", {}) or {}
    all_skipped = skipped + extra_skipped
    session_id = uuid4().hex[:12]
    owner_id = current_user["user_id"] if current_user else None
    session_data = {
        "session_id": session_id,
        "owner_user_id": owner_id,
        "job_description": jd_clean,
        "target_role": jd_meta.get("target_role", "Not specified"),
        "required_skills": resolved_skills,
        "preferred_skills": jd_meta.get("preferred_skills", []),
        "professional_qualities": jd_meta.get("professional_qualities", []),
        "general_expectations": jd_meta.get("general_expectations", []),
        "requirement_weights": jd_meta.get("requirement_weights", {}),
        "skills_source": jd_meta.get("skills_source", "required_skills_section"),
        "requirements_inferred": bool(jd_meta.get("requirements_inferred", False)),
        "required_qualification": jd_meta.get("required_qualification", "Not specified"),
        "required_experience_level": jd_meta.get("required_experience_level", "Not specified"),
        "jd_warnings": jd_meta.get("jd_warnings", []),
        "keyword_weight": norm_kw,
        "semantic_weight": norm_sem,
        "scoring_backend": screening_service.semantic_backend,
        "total_uploaded": len(raw_files),
        "processed_count": len(ranked),
        "skipped_count": len(all_skipped),
        "ranked_candidates": ranked,
        "skipped_files": all_skipped,
    }
    screening_store.save_session(session_data)
    logger.info(
        "Completed screening session=%s total=%d ranked=%d skipped=%d",
        session_id,
        len(raw_files),
        len(ranked),
        len(all_skipped),
    )
    return ScreeningSessionResponse(**session_data)


@router.get("/sessions", response_model=List[SessionSummaryOut])
def list_screening_sessions(
    limit: int = 20,
    current_user: Optional[Dict[str, Any]] = Depends(require_recruiter_if_enabled),
):
    owner_id = current_user["user_id"] if (settings.REQUIRE_AUTH and current_user) else None
    return [SessionSummaryOut(**item) for item in screening_store.list_sessions(limit=limit, owner_user_id=owner_id)]


@router.delete("/sessions/{session_id}")
def delete_screening_session(
    session_id: str,
    current_user: Optional[Dict[str, Any]] = Depends(require_recruiter_if_enabled),
):
    session = screening_store.get_session(session_id)
    if session is None:
        raise HTTPException(status_code=404, detail=f"Screening session '{session_id}' not found.")
    _check_ownership(session.get("owner_user_id"), current_user)
    screening_store.delete_session(session_id)
    return {"deleted": True, "session_id": session_id}


@router.get("/results/{session_id}", response_model=ScreeningSessionResponse)
def get_screening_results(
    session_id: str,
    min_score: float = Query(0.0, ge=0.0, le=100.0, description="Optional minimum overall score filter"),
    current_user: Optional[Dict[str, Any]] = Depends(require_recruiter_if_enabled),
):
    session = screening_store.get_session(session_id)
    if session is None:
        raise HTTPException(status_code=404, detail=f"Screening session '{session_id}' not found.")
    _check_ownership(session.get("owner_user_id"), current_user)
    if min_score > 0:
        session = dict(session)
        session["ranked_candidates"] = [
            c for c in session["ranked_candidates"] if (c.get("overall_score") or 0.0) >= min_score
        ]
    return ScreeningSessionResponse(**session)


@router.get("/results/{session_id}/export")
def export_screening_results_csv(
    session_id: str,
    min_score: float = Query(0.0, ge=0.0, le=100.0, description="Optional minimum overall score filter"),
    current_user: Optional[Dict[str, Any]] = Depends(require_recruiter_if_enabled),
):
    session = screening_store.get_session(session_id)
    if session is None:
        raise HTTPException(status_code=404, detail=f"Screening session '{session_id}' not found.")
    _check_ownership(session.get("owner_user_id"), current_user)
    candidates = [c for c in session["ranked_candidates"] if (c.get("overall_score") or 0.0) >= min_score]
    csv_text = screening_service.export_results_csv(candidates)
    return Response(
        content=csv_text,
        media_type="text/csv",
        headers={"Content-Disposition": 'attachment; filename="NexusHire_Ranked_Results.csv"'},
    )
