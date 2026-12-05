import React, { useEffect, useState } from 'react';
import { Link, useNavigate, useSearchParams } from 'react-router-dom';
import { useAuth } from '../context/AuthContext';
import { getAuthConfig, getGoogleLoginUrl, login } from '../services/authService';

const Login: React.FC = () => {
    const [email, setEmail] = useState('');
    const [password, setPassword] = useState('');
    const [showPassword, setShowPassword] = useState(false);
    const [rememberMe, setRememberMe] = useState(false);
    const [googleConfigured, setGoogleConfigured] = useState(false);
    const [loading, setLoading] = useState(false);
    const [error, setError] = useState('');
    const [info, setInfo] = useState('');
    const [searchParams] = useSearchParams();
    const navigate = useNavigate();
    const { isAuthenticated, refreshUser } = useAuth();

    useEffect(() => {
        if (isAuthenticated) {
            navigate('/dashboard');
        }
    }, [isAuthenticated, navigate]);

    useEffect(() => {
        const err = searchParams.get('error');
        if (err === 'google_cancelled') setError('Google sign-in was cancelled.');
        else if (err) setError(`Authentication error: ${err}`);

        getAuthConfig()
            .then((cfg) => setGoogleConfigured(cfg.google_oauth_configured))
            .catch(() => {});
    }, [searchParams]);

    const handleSubmit = async (e: React.FormEvent) => {
        e.preventDefault();
        setError('');
        setInfo('');

        if (!/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(email.trim())) {
            setError('Please enter a valid email address.');
            return;
        }
        if (!password) {
            setError('Please enter your password.');
            return;
        }

        setLoading(true);
        try {
            const res = await login(email.trim(), password, rememberMe);
            await refreshUser();
            setInfo('Signed in successfully.');
            navigate(res.user.role === 'recruiter' ? '/screening' : '/dashboard');
        } catch (err: unknown) {
            const detail =
                (err as { response?: { data?: { detail?: string } } })?.response?.data?.detail ||
                'Invalid email or password.';
            setError(detail);
        } finally {
            setLoading(false);
        }
    };

    const handleGoogle = () => {
        if (!googleConfigured) {
            setError('Google OAuth requires GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET in backend .env.');
            return;
        }
        window.location.href = getGoogleLoginUrl('recruiter', rememberMe);
    };

    return (
        <div style={{ maxWidth: '440px', margin: '40px auto', padding: '24px', border: '1px solid #d1d5db', borderRadius: '12px' }}>
            <h1>Nexus Hire</h1>
            <p>Sign in to access AI resume screening and candidate ranking.</p>

            <form onSubmit={handleSubmit} noValidate>
                <div style={{ marginBottom: '12px' }}>
                    <label htmlFor="login-email">Email address</label>
                    <input
                        id="login-email"
                        type="email"
                        autoComplete="email"
                        value={email}
                        onChange={(e) => setEmail(e.target.value)}
                        style={{ width: '100%', padding: '8px', display: 'block', marginTop: '4px' }}
                        required
                    />
                </div>

                <div style={{ marginBottom: '12px' }}>
                    <label htmlFor="login-password">Password</label>
                    <div style={{ display: 'flex', gap: '8px', marginTop: '4px' }}>
                        <input
                            id="login-password"
                            type={showPassword ? 'text' : 'password'}
                            autoComplete="current-password"
                            value={password}
                            onChange={(e) => setPassword(e.target.value)}
                            style={{ flex: 1, padding: '8px' }}
                            required
                        />
                        <button
                            type="button"
                            onClick={() => setShowPassword((prev) => !prev)}
                            aria-pressed={showPassword}
                        >
                            {showPassword ? 'Hide' : 'Show'}
                        </button>
                    </div>
                </div>

                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '14px' }}>
                    <label>
                        <input
                            type="checkbox"
                            checked={rememberMe}
                            onChange={(e) => setRememberMe(e.target.checked)}
                        />{' '}
                        Remember me
                    </label>
                    <Link to="/forgot-password">Forgot password?</Link>
                </div>

                <button type="submit" disabled={loading} style={{ width: '100%', padding: '10px' }}>
                    {loading ? 'Signing in...' : 'Sign in'}
                </button>
            </form>

            <div style={{ textAlign: 'center', margin: '14px 0' }}>or</div>

            <button type="button" onClick={handleGoogle} style={{ width: '100%', padding: '10px' }}>
                Continue with Google
            </button>

            {error && <p role="alert" style={{ color: '#dc2626', marginTop: '12px' }}>{error}</p>}
            {info && <p role="status" style={{ color: '#059669', marginTop: '12px' }}>{info}</p>}

            <p style={{ marginTop: '16px', textAlign: 'center' }}>
                New to Nexus Hire? <Link to="/register">Create an account</Link>
            </p>
        </div>
    );
};

export default Login;
