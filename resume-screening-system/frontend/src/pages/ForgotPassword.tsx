import React, { useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import { forgotPassword, resetPassword } from '../services/authService';

const ForgotPassword: React.FC = () => {
    const [searchParams] = useSearchParams();
    const token = searchParams.get('token') || '';
    const [email, setEmail] = useState('');
    const [newPassword, setNewPassword] = useState('');
    const [confirmPassword, setConfirmPassword] = useState('');
    const [status, setStatus] = useState('');
    const [error, setError] = useState('');
    const [loading, setLoading] = useState(false);

    const handleRequest = async (e: React.FormEvent) => {
        e.preventDefault();
        setError('');
        setStatus('');
        setLoading(true);
        try {
            const res = await forgotPassword(email.trim());
            setStatus(res.message);
        } catch (err: unknown) {
            const detail =
                (err as { response?: { data?: { detail?: string } } })?.response?.data?.detail ||
                'Could not process password reset request.';
            setError(detail);
        } finally {
            setLoading(false);
        }
    };

    const handleReset = async (e: React.FormEvent) => {
        e.preventDefault();
        setError('');
        setStatus('');
        const missing: string[] = [];
        if (newPassword.length < 8) missing.push('at least 8 characters');
        if (!/[A-Z]/.test(newPassword)) missing.push('an uppercase letter (A-Z)');
        if (!/[a-z]/.test(newPassword)) missing.push('a lowercase letter (a-z)');
        if (!/\d/.test(newPassword)) missing.push('a number (0-9)');
        if (!/[^A-Za-z0-9\s]/.test(newPassword)) missing.push('a special character (e.g. !@#$%^&*)');
        if (missing.length > 0) {
            setError(`Incorrect password: missing ${missing.join(', ')}.`);
            return;
        }
        if (newPassword !== confirmPassword) {
            setError('Passwords do not match.');
            return;
        }
        setLoading(true);
        try {
            const res = await resetPassword({
                token,
                new_password: newPassword,
                confirm_password: confirmPassword,
            });
            setStatus(res.message);
        } catch (err: unknown) {
            const detail =
                (err as { response?: { data?: { detail?: string } } })?.response?.data?.detail ||
                'Reset link is invalid or expired.';
            setError(detail);
        } finally {
            setLoading(false);
        }
    };

    return (
        <div style={{ maxWidth: '440px', margin: '40px auto', padding: '24px', border: '1px solid #d1d5db', borderRadius: '12px' }}>
            <h1>Reset Password</h1>
            {!token ? (
                <form onSubmit={handleRequest}>
                    <label htmlFor="fp-email">Verified email address</label>
                    <input
                        id="fp-email"
                        type="email"
                        value={email}
                        onChange={(e) => setEmail(e.target.value)}
                        style={{ width: '100%', padding: '8px', display: 'block', margin: '6px 0 12px' }}
                        required
                    />
                    <button type="submit" disabled={loading} style={{ width: '100%', padding: '10px' }}>
                        {loading ? 'Sending...' : 'Send reset link'}
                    </button>
                </form>
            ) : (
                <form onSubmit={handleReset}>
                    <div style={{ marginBottom: '10px' }}>
                        <label htmlFor="rp-pw">New password</label>
                        <input
                            id="rp-pw"
                            type="password"
                            value={newPassword}
                            onChange={(e) => setNewPassword(e.target.value)}
                            style={{ width: '100%', padding: '8px', display: 'block', marginTop: '4px' }}
                            required
                        />
                    </div>
                    <div style={{ marginBottom: '12px' }}>
                        <label htmlFor="rp-confirm">Confirm password</label>
                        <input
                            id="rp-confirm"
                            type="password"
                            value={confirmPassword}
                            onChange={(e) => setConfirmPassword(e.target.value)}
                            style={{ width: '100%', padding: '8px', display: 'block', marginTop: '4px' }}
                            required
                        />
                    </div>
                    <button type="submit" disabled={loading} style={{ width: '100%', padding: '10px' }}>
                        {loading ? 'Updating...' : 'Update password'}
                    </button>
                </form>
            )}

            {status && <p role="status" style={{ color: '#059669', marginTop: '12px' }}>{status}</p>}
            {error && <p role="alert" style={{ color: '#dc2626', marginTop: '12px' }}>{error}</p>}

            <p style={{ marginTop: '16px', textAlign: 'center' }}>
                <Link to="/login">Back to sign in</Link>
            </p>
        </div>
    );
};

export default ForgotPassword;
