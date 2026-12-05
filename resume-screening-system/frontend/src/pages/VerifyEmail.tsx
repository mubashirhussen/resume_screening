import React, { useEffect, useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import { resendVerification, verifyEmail } from '../services/authService';

const VerifyEmail: React.FC = () => {
    const [searchParams] = useSearchParams();
    const token = searchParams.get('token') || '';
    const [email, setEmail] = useState('');
    const [status, setStatus] = useState('');
    const [error, setError] = useState('');

    useEffect(() => {
        if (!token) return;
        verifyEmail(token)
            .then((res) => setStatus(res.message))
            .catch((err: unknown) => {
                const detail =
                    (err as { response?: { data?: { detail?: string } } })?.response?.data?.detail ||
                    'Verification link is invalid or expired.';
                setError(detail);
            });
    }, [token]);

    const handleResend = async (e: React.FormEvent) => {
        e.preventDefault();
        setError('');
        setStatus('');
        try {
            const res = await resendVerification(email.trim());
            setStatus(res.message);
        } catch (err: unknown) {
            const detail =
                (err as { response?: { data?: { detail?: string } } })?.response?.data?.detail ||
                'Could not resend verification email.';
            setError(detail);
        }
    };

    return (
        <div style={{ maxWidth: '440px', margin: '40px auto', padding: '24px', border: '1px solid #d1d5db', borderRadius: '12px' }}>
            <h1>Email Verification</h1>
            {status && <p role="status" style={{ color: '#059669' }}>{status}</p>}
            {error && <p role="alert" style={{ color: '#dc2626' }}>{error}</p>}

            <form onSubmit={handleResend} style={{ marginTop: '14px' }}>
                <label htmlFor="resend-email">Resend verification link</label>
                <input
                    id="resend-email"
                    type="email"
                    value={email}
                    onChange={(e) => setEmail(e.target.value)}
                    style={{ width: '100%', padding: '8px', display: 'block', margin: '6px 0 10px' }}
                    required
                />
                <button type="submit" style={{ width: '100%', padding: '10px' }}>
                    Resend verification email
                </button>
            </form>

            <p style={{ marginTop: '16px', textAlign: 'center' }}>
                <Link to="/login">Back to sign in</Link>
            </p>
        </div>
    );
};

export default VerifyEmail;
