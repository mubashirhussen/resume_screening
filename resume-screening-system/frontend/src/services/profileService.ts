import axios from 'axios';
import { csrfHeaders } from './authService';
import { getApiBase } from './screeningService';

export interface UserPreferences {
    theme: 'light' | 'dark';
    email_notifications: boolean;
    application_updates: boolean;
    security_alerts: boolean;
    default_keyword_weight: number;
}

export interface ActiveSession {
    session_id: string;
    remember_me: boolean;
    created_at: string;
    expires_at: string;
    is_current: boolean;
}

export interface UserProfile {
    user_id: string;
    full_name: string;
    email: string;
    phone: string;
    job_title: string;
    company: string;
    department: string;
    designation: string;
    location: string;
    bio: string;
    avatar_data: string;
    role: 'recruiter' | 'applicant';
    created_at: string;
    email_verified: boolean;
    auth_provider: string;
    google_connected: boolean;
    preferences: UserPreferences;
    active_sessions: ActiveSession[];
    email_verification_sent?: boolean;
}

export const getProfile = async (): Promise<UserProfile> => {
    const res = await axios.get<UserProfile>(`${getApiBase()}/api/profile`, { withCredentials: true });
    return res.data;
};

export const updateProfile = async (payload: {
    full_name: string;
    email?: string;
    current_password?: string;
    phone: string;
    job_title: string;
    company: string;
    department: string;
    designation: string;
    location: string;
    bio: string;
    preferences: UserPreferences;
}): Promise<UserProfile> => {
    const res = await axios.patch<UserProfile>(`${getApiBase()}/api/profile`, payload, {
        withCredentials: true,
        headers: { ...csrfHeaders() },
    });
    return res.data;
};

export const uploadAvatar = async (file: File): Promise<UserProfile> => {
    const fd = new FormData();
    fd.append('file', file);
    const res = await axios.post<UserProfile>(`${getApiBase()}/api/profile/avatar`, fd, {
        withCredentials: true,
        headers: { 'Content-Type': 'multipart/form-data', ...csrfHeaders() },
    });
    return res.data;
};

export const removeAvatar = async (): Promise<UserProfile> => {
    const res = await axios.delete<UserProfile>(`${getApiBase()}/api/profile/avatar`, {
        withCredentials: true,
        headers: { ...csrfHeaders() },
    });
    return res.data;
};

export const revokeOtherSessions = async (): Promise<{ revoked_count: number; message: string }> => {
    const res = await axios.post<{ revoked_count: number; message: string }>(
        `${getApiBase()}/api/profile/sessions/revoke-others`,
        {},
        { withCredentials: true, headers: { ...csrfHeaders() } }
    );
    return res.data;
};

export const exportAccountData = async (): Promise<Blob> => {
    const res = await axios.get(`${getApiBase()}/api/profile/export`, {
        withCredentials: true,
        responseType: 'blob',
    });
    return res.data;
};

export const deleteAccount = async (confirm_text: string, current_password?: string): Promise<void> => {
    await axios.delete(`${getApiBase()}/api/profile`, {
        withCredentials: true,
        headers: { ...csrfHeaders() },
        data: { confirm_text, current_password },
    });
};
