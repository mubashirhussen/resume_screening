import axios from 'axios';
import { ScreeningSessionResponse, SessionSummary } from '../types/resume';
import { csrfHeaders } from './authService';

const DEFAULT_API_BASE = 'http://127.0.0.1:8001';

export const getApiBase = (): string => {
    const envUrl = (import.meta as unknown as { env?: Record<string, string> }).env?.VITE_API_BASE_URL;
    return (envUrl || DEFAULT_API_BASE).replace(/\/+$/, '');
};

export const screenResumes = async (params: {
    jobDescription: string;
    requiredSkills?: string;
    keywordWeight: number;
    semanticWeight: number;
    files: File[];
}): Promise<ScreeningSessionResponse> => {
    const formData = new FormData();
    formData.append('job_description', params.jobDescription);
    if (params.requiredSkills?.trim()) {
        formData.append('required_skills', params.requiredSkills.trim());
    }
    formData.append('keyword_weight', String(params.keywordWeight));
    formData.append('semantic_weight', String(params.semanticWeight));
    params.files.forEach((file) => formData.append('files', file));

    const response = await axios.post<ScreeningSessionResponse>(
        `${getApiBase()}/api/screening/screen`,
        formData,
        {
            withCredentials: true,
            headers: { 'Content-Type': 'multipart/form-data', ...csrfHeaders() },
        }
    );
    return response.data;
};

export const getScreeningResults = async (sessionId: string): Promise<ScreeningSessionResponse> => {
    const response = await axios.get<ScreeningSessionResponse>(
        `${getApiBase()}/api/screening/results/${encodeURIComponent(sessionId)}`,
        { withCredentials: true }
    );
    return response.data;
};

export const listScreeningSessions = async (limit = 15): Promise<SessionSummary[]> => {
    const response = await axios.get<SessionSummary[]>(
        `${getApiBase()}/api/screening/sessions?limit=${limit}`,
        { withCredentials: true }
    );
    return response.data;
};

export const deleteScreeningSession = async (sessionId: string): Promise<void> => {
    await axios.delete(`${getApiBase()}/api/screening/sessions/${encodeURIComponent(sessionId)}`, {
        withCredentials: true,
        headers: csrfHeaders(),
    });
};

export const getExportCsvUrl = (sessionId: string): string =>
    `${getApiBase()}/api/screening/results/${encodeURIComponent(sessionId)}/export`;
