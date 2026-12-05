import axios from 'axios';
import { getApiBase } from './screeningService';

export interface AuthUser {
    user_id: string;
    full_name: string;
    username: string;
    email: string;
    role: 'recruiter' | 'applicant';
    email_verified: boolean;
    auth_provider: string;
}

export interface AuthResponse {
    access_token: string;
    token_type: string;
    user: AuthUser;
}

export interface AuthConfig {
    email_verification_configured: boolean;
    google_oauth_configured: boolean;
    require_auth: boolean;
}

export const getCookie = (name: string): string => {
    const match = document.cookie.match(new RegExp(`(^| )${name}=([^;]+)`));
    return match ? decodeURIComponent(match[2]) : '';
};

export const csrfHeaders = (): Record<string, string> => {
    const csrf = getCookie('nexus_csrf');
    return csrf ? { 'X-CSRF-Token': csrf } : {};
};

export const getAuthConfig = async (): Promise<AuthConfig> => {
    const res = await axios.get<AuthConfig>(`${getApiBase()}/api/auth/config`, {
        withCredentials: true,
    });
    return res.data;
};

export const login = async (
    email: string,
    password: string,
    rememberMe = false
): Promise<AuthResponse> => {
    const res = await axios.post<AuthResponse>(
        `${getApiBase()}/api/auth/login`,
        { email, password, remember_me: rememberMe },
        { withCredentials: true }
    );
    return res.data;
};

export const register = async (payload: {
    full_name: string;
    email: string;
    password: string;
    confirm_password: string;
    role: 'recruiter' | 'applicant';
    accepted_terms: boolean;
}): Promise<{ message: string; email_verified: boolean; verification_sent: boolean }> => {
    const res = await axios.post(`${getApiBase()}/api/auth/register`, payload, {
        withCredentials: true,
    });
    return res.data;
};

export const verifyEmail = async (token: string): Promise<{ verified: boolean; message: string }> => {
    const res = await axios.post(`${getApiBase()}/api/auth/verify-email`, { token });
    return res.data;
};

export const resendVerification = async (email: string): Promise<{ message: string }> => {
    const res = await axios.post(`${getApiBase()}/api/auth/resend-verification`, { email });
    return res.data;
};

export const forgotPassword = async (email: string): Promise<{ message: string }> => {
    const res = await axios.post(`${getApiBase()}/api/auth/forgot-password`, { email });
    return res.data;
};

export const resetPassword = async (payload: {
    token: string;
    new_password: string;
    confirm_password: string;
}): Promise<{ reset: boolean; message: string }> => {
    const res = await axios.post(`${getApiBase()}/api/auth/reset-password`, payload);
    return res.data;
};

export const logout = async (): Promise<void> => {
    await axios.post(
        `${getApiBase()}/api/auth/logout`,
        {},
        { withCredentials: true, headers: csrfHeaders() }
    );
};

export const getCurrentUser = async (): Promise<AuthUser | null> => {
    try {
        const res = await axios.get<AuthUser>(`${getApiBase()}/api/auth/me`, {
            withCredentials: true,
        });
        return res.data;
    } catch {
        return null;
    }
};

export const getGoogleLoginUrl = (role: 'recruiter' | 'applicant' = 'recruiter', rememberMe = false): string =>
    `${getApiBase()}/api/auth/google/login?role=${encodeURIComponent(role)}&remember_me=${rememberMe}`;

export const authService = {
    login: async (credentials: Record<string, string>) =>
        login(credentials.email || credentials.username || '', credentials.password || ''),
    register,
    logout,
    getCurrentUser,
    getAuthConfig,
};
