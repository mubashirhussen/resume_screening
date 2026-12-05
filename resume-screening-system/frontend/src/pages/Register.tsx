import React, { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { getAuthConfig, getGoogleLoginUrl, register } from '../services/authService';

const Register: React.FC = () => {
    const [fullName, setFullName] = useState('');
    const [email, setEmail] = useState('');
    const [password, setPassword] = useState('');
    const [confirmPassword, setConfirmPassword] = useState('');
    const [showPassword, setShowPassword] = useState(false);
    const [role, setRole] = useState<'recruiter' | 'applicant'>('recruiter');
    const [acceptedTerms, setAcceptedTerms] = useState(false);
    const [googleConfigured, setGoogleConfigured] = useState(false);
    const [emailConfigured, setEmailConfigured] = useState<boolean | null>(null);
    const [loading, setLoading] = useState(false);
    const [error, setError] = useState('');
    const [success, setSuccess] = useState('');

    useEffect(() => {
        getAuthConfig()
            .then((cfg) => {
                setGoogleConfigured(cfg.google_oauth_configured);
                setEmailConfigured(cfg.email_verification_configured);
            })
            .catch(() => {});
    }, []);

    const handleSubmit = async (e: React.FormEvent) => {
        e.preventDefault();
        setError('');
        setSuccess('');

        if (fullName.trim().length < 2) {
            setError('Please enter your full name.');
            return;
        }
        if (!/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(email.trim())) {
            setError('Please enter a valid email address.');
            return;
        }
        const missing: string[] = [];
        if (password.length < 8) missing.push('at least 8 characters');
        if (!/[A-Z]/.test(password)) missing.push('an uppercase letter (A-Z)');
        if (!/[a-z]/.test(password)) missing.push('a lowercase letter (a-z)');
        if (!/\d/.test(password)) missing.push('a number (0-9)');
        if (!/[^A-Za-z0-9\s]/.test(password)) missing.push('a special character (e.g. !@#$%^&*)');
        if (missing.length > 0) {
            setError(`Incorrect password: missing ${missing.join(', ')}.`);
            return;
        }
        if (password !== confirmPassword) {
            setError('Passwords do not match.');
            return;
        }
        if (!acceptedTerms) {
            setError('You must accept the Terms of Service and Privacy Policy.');
            return;
        }

        setLoading(true);
        try {
            const res = await register({
                full_name: fullName.trim(),
                email: email.trim(),
                password,
                confirm_password: confirmPassword,
                role,
                accepted_terms: acceptedTerms,
            });
            setSuccess(res.message);
        } catch (err: unknown) {
            const detail =
                (err as { response?: { data?: { detail?: string } } })?.response?.data?.detail ||
                'Could not create account.';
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
        window.location.href = getGoogleLoginUrl(role, false);
    };

    return (
        <div style={{ maxWidth: '460px', margin: '40px auto', padding: '24px', border: '1px solid #d1d5db', borderRadius: '12px' }}>
            <h1>Create Nexus Hire Account</h1>
            <p>Email verification is required before signing in.</p>

            {emailConfigured === false && (
                <p role="status" style={{ color: '#b45309' }}>
                    SMTP email delivery is not configured on the server; configure SMTP_HOST and SMTP_FROM before email sign-up.
                </p>
            )}

            <form onSubmit={handleSubmit} noValidate>
                <div style={{ marginBottom: '10px' }}>
                    <label htmlFor="reg-name">Full name</label>
                    <input
                        id="reg-name"
                        type="text"
                        value={fullName}
                        onChange={(e) => setFullName(e.target.value)}
                        style={{ width: '100%', padding: '8px', display: 'block', marginTop: '4px' }}
                        required
                    />
                </div>

                <div style={{ marginBottom: '10px' }}>
                    <label htmlFor="reg-email">Email address</label>
                    <input
                        id="reg-email"
                        type="email"
                        value={email}
                        onChange={(e) => setEmail(e.target.value)}
                        style={{ width: '100%', padding: '8px', display: 'block', marginTop: '4px' }}
                        required
                    />
                </div>

                <div style={{ marginBottom: '10px' }}>
                    <label htmlFor="reg-role">Account type</label>
                    <select
                        id="reg-role"
                        value={role}
                        onChange={(e) => setRole(e.target.value as 'recruiter' | 'applicant')}
                        style={{ width: '100%', padding: '8px', display: 'block', marginTop: '4px' }}
                    >
                        <option value="recruiter">Recruiter</option>
                        <option value="applicant">Job Applicant</option>
                    </select>
                </div>

                <div style={{ marginBottom: '10px' }}>
                    <label htmlFor="reg-pw">Password</label>
                    <div style={{ display: 'flex', gap: '8px', marginTop: '4px' }}>
                        <input
                            id="reg-pw"
                            type={showPassword ? 'text' : 'password'}
                            value={password}
                            onChange={(e) => setPassword(e.target.value)}
                            style={{ flex: 1, padding: '8px' }}
                            required
                        />
                        <button type="button" onClick={() => setShowPassword((s) => !s)}>
                            {showPassword ? 'Hide' : 'Show'}
                        </button>
                    </div>
                </div>

                <div style={{ marginBottom: '12px' }}>
                    <label htmlFor="reg-confirm">Confirm password</label>
                    <input
                        id="reg-confirm"
                        type={showPassword ? 'text' : 'password'}
                        value={confirmPassword}
                        onChange={(e) => setConfirmPassword(e.target.value)}
                        style={{ width: '100%', padding: '8px', display: 'block', marginTop: '4px' }}
                        required
                    />
                </div>

                <div style={{ marginBottom: '14px' }}>
                    <label>
                        <input
                            type="checkbox"
                            checked={acceptedTerms}
                            onChange={(e) => setAcceptedTerms(e.target.checked)}
                        />{' '}
                        I accept the Terms of Service and Privacy Policy
                    </label>
                </div>

                <button type="submit" disabled={loading} style={{ width: '100%', padding: '10px' }}>
                    {loading ? 'Creating account...' : 'Create account'}
                </button>
            </form>

            <div style={{ textAlign: 'center', margin: '14px 0' }}>or</div>

            <button type="button" onClick={handleGoogle} style={{ width: '100%', padding: '10px' }}>
                Continue with Google
            </button>

            {error && <p role="alert" style={{ color: '#dc2626', marginTop: '12px' }}>{error}</p>}
            {success && <p role="status" style={{ color: '#059669', marginTop: '12px' }}>{success}</p>}

            <p style={{ marginTop: '16px', textAlign: 'center' }}>
                Already have an account? <Link to="/login">Sign in</Link>
            </p>
        </div>
    );
};

export default Register;
