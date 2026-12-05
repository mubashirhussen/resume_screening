import React, { useState, useEffect, createContext, useContext } from 'react';
import { authService } from '../services/authService';

interface AuthContextValue {
    user: unknown;
    loading: boolean;
    login: (credentials: Record<string, string>) => Promise<void>;
    logout: () => Promise<void>;
}

const AuthContext = createContext<AuthContextValue | null>(null);

export const AuthProvider: React.FC<{ children?: React.ReactNode }> = ({ children }) => {
    const [user, setUser] = useState<unknown>(null);
    const [loading, setLoading] = useState<boolean>(true);

    useEffect(() => {
        const fetchUser = async () => {
            try {
                const currentUser = await authService.getCurrentUser();
                setUser(currentUser);
            } catch (error) {
                console.error('Failed to fetch user:', error);
            } finally {
                setLoading(false);
            }
        };

        fetchUser();
    }, []);

    const login = async (credentials: Record<string, string>) => {
        const loggedInUser = await authService.login(credentials);
        setUser(loggedInUser);
    };

    const logout = async () => {
        await authService.logout();
        setUser(null);
    };

    return React.createElement(
        AuthContext.Provider,
        { value: { user, loading, login, logout } },
        children
    );
};

export const useAuth = (): AuthContextValue | null => {
    return useContext(AuthContext);
};
