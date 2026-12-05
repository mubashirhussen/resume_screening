from typing import List, Optional
from pydantic import BaseModel, Field, field_validator


class SkippedFileOut(BaseModel):
    filename: str
    status: str  # empty_or_scanned | corrupted | unsupported | duplicate | too_large
    reason: str


class ParsedCandidateOut(BaseModel):
    candidate_id: str
    candidate_name: str = "Not specified"
    filename: str
    skills: List[str]
    qualification: str
    experience_level: str
    experience_years: str = "Not specified"
    extraction_method: str = "pdf_text"
    status: str = "ok"


class UploadBatchResponse(BaseModel):
    batch_id: str
    uploaded_count: int
    skipped_count: int
    candidates: List[ParsedCandidateOut]
    skipped_files: List[SkippedFileOut]


class JobSubmissionRequest(BaseModel):
    job_description: str = Field(..., min_length=10, description="Recruiter job description text")
    required_skills: Optional[List[str]] = None
    keyword_weight: float = Field(0.55, ge=0.0, le=1.0)
    semantic_weight: float = Field(0.45, ge=0.0, le=1.0)

    @field_validator("job_description")
    @classmethod
    def validate_jd_not_blank(cls, value: str) -> str:
        cleaned = value.strip()
        if len(cleaned) < 10:
            raise ValueError("Job description must contain at least 10 non-whitespace characters.")
        return cleaned


class JobSubmissionResponse(BaseModel):
    job_id: str
    job_description: str
    required_skills: List[str]
    keyword_weight: float
    semantic_weight: float


class RankBatchRequest(BaseModel):
    job_id: Optional[str] = None
    job_description: Optional[str] = None
    required_skills: Optional[List[str]] = None
    keyword_weight: float = Field(0.55, ge=0.0, le=1.0)
    semantic_weight: float = Field(0.45, ge=0.0, le=1.0)


class RankedCandidateOut(BaseModel):
    rank: int
    candidate_id: str
    candidate_name: str = "Not specified"
    filename: str
    predicted_role: str
    predicted_category: str
    overall_score: float
    keyword_score: float
    semantic_score: float
    matched_skills: List[str]
    missing_skills: List[str]
    additional_skills: List[str]
    qualification: str
    experience_level: str
    experience_years: str = "Not specified"
    extraction_method: str = "pdf_text"
    score_explanation: str


class ScreeningSessionResponse(BaseModel):
    session_id: str
    job_description: str
    required_skills: List[str]
    keyword_weight: float
    semantic_weight: float
    scoring_backend: str
    total_uploaded: int
    processed_count: int
    skipped_count: int
    ranked_candidates: List[RankedCandidateOut]
    skipped_files: List[SkippedFileOut]


class SessionSummaryOut(BaseModel):
    session_id: str
    title_preview: str
    scoring_backend: str
    total_uploaded: int
    processed_count: int
    skipped_count: int
    created_at: str


class HealthResponse(BaseModel):
    status: str
    role_model_ready: bool
    semantic_backend: str
    unique_training_profiles: int
    dataset_note: str
