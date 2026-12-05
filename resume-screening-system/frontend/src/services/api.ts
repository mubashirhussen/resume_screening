import axios from 'axios';
import { csrfHeaders } from './authService';
import { getApiBase } from './screeningService';

const getErrorMessage = (error: unknown): string =>
    error instanceof Error ? error.message : 'Unknown error';

export const uploadResume = async (formData: FormData) => {
    try {
        const response = await axios.post(`${getApiBase()}/api/screening/resumes/upload`, formData, {
            withCredentials: true,
            headers: { 'Content-Type': 'multipart/form-data', ...csrfHeaders() },
        });
        return response.data;
    } catch (error: unknown) {
        throw new Error('Error uploading resume: ' + getErrorMessage(error));
    }
};

export const getScreeningResults = async (sessionId: string) => {
    try {
        const response = await axios.get(
            `${getApiBase()}/api/screening/results/${encodeURIComponent(sessionId)}`,
            { withCredentials: true }
        );
        return response.data;
    } catch (error: unknown) {
        throw new Error('Error fetching screening results: ' + getErrorMessage(error));
    }
};

export const createJob = async (jobData: {
    job_description: string;
    required_skills?: string[];
    keyword_weight?: number;
    semantic_weight?: number;
}) => {
    try {
        const response = await axios.post(`${getApiBase()}/api/screening/jobs`, jobData, {
            withCredentials: true,
            headers: csrfHeaders(),
        });
        return response.data;
    } catch (error: unknown) {
        throw new Error('Error creating job: ' + getErrorMessage(error));
    }
};

export const getJobs = async () => {
    try {
        const response = await axios.get(`${getApiBase()}/api/screening/sessions`, {
            withCredentials: true,
        });
        return response.data;
    } catch (error: unknown) {
        throw new Error('Error fetching jobs: ' + getErrorMessage(error));
    }
};
