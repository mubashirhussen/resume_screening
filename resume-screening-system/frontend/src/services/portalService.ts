import axios from 'axios';
import { csrfHeaders } from './authService';
import { getApiBase } from './screeningService';

export interface JobPosting {
    posting_id: string;
    owner_user_id: string;
    owner_name: string;
    title: string;
    department: string;
    job_description: string;
    required_skills: string[];
    status: 'open' | 'closed';
    application_count: number;
    created_at: string;
}

export interface JobApplication {
    application_id: string;
    posting_id: string;
    job_title: string;
    job_department: string;
    applicant_name: string;
    applicant_email: string;
    resume_filename: string;
    ai_match_score: number;
    predicted_role: string;
    matched_skills: string[];
    missing_skills: string[];
    status: 'submitted' | 'shortlisted' | 'rejected';
    created_at: string;
}

export const listPortalJobs = async (scope: 'mine' | 'open' = 'open'): Promise<JobPosting[]> => {
    const res = await axios.get<{ jobs: JobPosting[] }>(`${getApiBase()}/api/portal/jobs?scope=${scope}`, {
        withCredentials: true,
    });
    return res.data.jobs;
};

export const publishPortalJob = async (payload: {
    title: string;
    department: string;
    job_description: string;
    required_skills?: string[];
}): Promise<JobPosting> => {
    const res = await axios.post<{ job: JobPosting }>(`${getApiBase()}/api/portal/jobs`, payload, {
        withCredentials: true,
        headers: { ...csrfHeaders() },
    });
    return res.data.job;
};

export const applyToPortalJob = async (postingId: string, file: File): Promise<JobApplication> => {
    const fd = new FormData();
    fd.append('file', file);
    const res = await axios.post<{ application: JobApplication }>(
        `${getApiBase()}/api/portal/jobs/${encodeURIComponent(postingId)}/apply`,
        fd,
        {
            withCredentials: true,
            headers: { 'Content-Type': 'multipart/form-data', ...csrfHeaders() },
        }
    );
    return res.data.application;
};

export const listMyApplications = async (): Promise<JobApplication[]> => {
    const res = await axios.get<{ applications: JobApplication[] }>(
        `${getApiBase()}/api/portal/my-applications`,
        { withCredentials: true }
    );
    return res.data.applications;
};

export const updateApplicationStatus = async (
    applicationId: string,
    status: 'submitted' | 'shortlisted' | 'rejected'
): Promise<JobApplication> => {
    const res = await axios.patch<{ application: JobApplication }>(
        `${getApiBase()}/api/portal/applications/${encodeURIComponent(applicationId)}/status`,
        { status },
        {
            withCredentials: true,
            headers: { ...csrfHeaders() },
        }
    );
    return res.data.application;
};
