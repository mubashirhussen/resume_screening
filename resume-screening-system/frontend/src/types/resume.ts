export interface Resume {
    id: string;
    name: string;
    email: string;
    phone: string;
    skills: string[];
    experience: {
        jobTitle: string;
        company: string;
        startDate: string;
        endDate: string;
        description: string;
    }[];
    education: {
        degree: string;
        institution: string;
        graduationYear: number;
    }[];
    createdAt: string;
    updatedAt: string;
}

export interface SkippedFile {
    filename: string;
    status: string;
    reason: string;
}

export interface RankedCandidate {
    rank: number;
    candidate_id: string;
    candidate_name: string;
    filename: string;
    predicted_role: string;
    predicted_category: string;
    overall_score: number;
    keyword_score: number;
    semantic_score: number;
    matched_skills: string[];
    missing_skills: string[];
    additional_skills: string[];
    qualification: string;
    experience_level: string;
    experience_years: string;
    extraction_method: string;
    score_explanation: string;
}

export interface ScreeningSessionResponse {
    session_id: string;
    job_description: string;
    required_skills: string[];
    keyword_weight: number;
    semantic_weight: number;
    scoring_backend: string;
    total_uploaded: number;
    processed_count: number;
    skipped_count: number;
    ranked_candidates: RankedCandidate[];
    skipped_files: SkippedFile[];
}

export interface SessionSummary {
    session_id: string;
    title_preview: string;
    scoring_backend: string;
    total_uploaded: number;
    processed_count: number;
    skipped_count: number;
    created_at: string;
}

export interface ScreeningResult {
    id: string | number;
    candidateName: string;
    score: number;
    status: string;
}
