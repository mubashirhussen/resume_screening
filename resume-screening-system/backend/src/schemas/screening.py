from typing import Dict, List, Optional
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


class ProfessionalQualityOut(BaseModel):
    quality: str
    status: str = "Not Mentioned"
    evidence: str = ""


class RankedCandidateOut(BaseModel):
    rank: int
    candidate_id: str
    candidate_name: str = "Not specified"
    filename: str
    target_role: str = "Not specified"
    predicted_role: str
    predicted_category: str
    role_alignment: str = "Not specified"
    role_alignment_explanation: str = ""
    overall_score: Optional[float] = None
    precise_match_score: Optional[float] = None
    job_match_status: str = "scored"
    job_match_label: str = "0%"
    keyword_score: float
    semantic_score: float
    matched_skills: List[str]
    partial_skills: List[str] = Field(default_factory=list)
    missing_skills: List[str]
    matched_preferred_skills: List[str] = Field(default_factory=list)
    missing_preferred_skills: List[str] = Field(default_factory=list)
    additional_skills: List[str]
    professional_qualities: List[ProfessionalQualityOut] = Field(default_factory=list)
    requirement_weights: Dict[str, int] = Field(default_factory=dict)
    requirement_statuses: Dict[str, str] = Field(default_factory=dict)
    matched_critical_count: int = 0
    skill_evidence: Dict[str, str] = Field(default_factory=dict)
    qualification: str
    experience_level: str
    experience_years: str = "Not specified"
    extraction_method: str = "pdf_text"
    score_explanation: str
    resume_gaps: List[str] = Field(default_factory=list)


class ScreeningSessionResponse(BaseModel):
    session_id: str
    job_description: str
    target_role: str = "Not specified"
    required_skills: List[str]
    preferred_skills: List[str] = Field(default_factory=list)
    professional_qualities: List[str] = Field(default_factory=list)
    general_expectations: List[str] = Field(default_factory=list)
    requirement_weights: Dict[str, int] = Field(default_factory=dict)
    skills_source: str = "required_skills_section"
    requirements_inferred: bool = False
    required_qualification: str = "Not specified"
    required_experience_level: str = "Not specified"
    jd_warnings: List[str] = Field(default_factory=list)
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
