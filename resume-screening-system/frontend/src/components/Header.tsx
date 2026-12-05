import React, { useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { useAuth } from '../context/AuthContext';

const Header: React.FC = () => {
    const { isAuthenticated, user, logout } = useAuth();
    const [menuOpen, setMenuOpen] = useState(false);
    const navigate = useNavigate();

    const initials = (user?.full_name || user?.email || 'NH')
        .split(/\s+/)
        .map((p) => p[0])
        .join('')
        .slice(0, 2)
        .toUpperCase();

    const handleLogout = async () => {
        setMenuOpen(false);
        await logout();
        navigate('/login');
    };

    return (
        <header style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', padding: '12px 24px', borderBottom: '1px solid #e5e7f1' }}>
            <div style={{ display: 'flex', alignItems: 'center', gap: '20px' }}>
                <h1 style={{ fontSize: '1.15rem', fontWeight: 700, margin: 0 }}>Nexus Hire</h1>
                <nav>
                    <ul style={{ display: 'flex', listStyle: 'none', gap: '16px', margin: 0, padding: 0 }}>
                        <li><Link to="/">Home</Link></li>
                        {isAuthenticated ? (
                            <>
                                <li><Link to="/dashboard">Dashboard</Link></li>
                                {user?.role === 'recruiter' && (
                                    <>
                                        <li><Link to="/upload">Upload</Link></li>
                                        <li><Link to="/jobs">Jobs</Link></li>
                                        <li><Link to="/screening">Screening</Link></li>
                                    </>
                                )}
                            </>
                        ) : (
                            <>
                                <li><Link to="/login">Sign in</Link></li>
                                <li><Link to="/register">Create account</Link></li>
                            </>
                        )}
                    </ul>
                </nav>
            </div>

            {isAuthenticated && user && (
                <div style={{ position: 'relative' }}>
                    <button
                        type="button"
                        onClick={() => setMenuOpen((o) => !o)}
                        aria-haspopup="menu"
                        aria-expanded={menuOpen}
                        style={{ display: 'inline-flex', alignItems: 'center', gap: '6px', background: 'transparent', border: 'none', cursor: 'pointer' }}
                    >
                        <span style={{ width: '34px', height: '34px', borderRadius: '50%', background: '#5243d8', color: '#fff', display: 'inline-grid', placeItems: 'center', fontWeight: 700 }}>
                            {initials}
                        </span>
                        <span>▾</span>
                    </button>

                    {menuOpen && (
                        <div role="menu" style={{ position: 'absolute', right: 0, top: '42px', width: '240px', background: '#fff', border: '1px solid #e5e7f1', borderRadius: '12px', padding: '10px', boxShadow: '0 12px 30px rgba(0,0,0,0.12)', zIndex: 50 }}>
                            <div style={{ paddingBottom: '8px', borderBottom: '1px solid #e5e7f1', marginBottom: '6px' }}>
                                <div style={{ fontWeight: 700 }}>{user.full_name}</div>
                                <div style={{ fontSize: '0.8rem', color: '#64748b' }}>{user.email}</div>
                                <div style={{ fontSize: '0.75rem', color: user.email_verified ? '#16a34a' : '#d97706' }}>
                                    {user.email_verified ? 'Verified Email' : 'Unverified Email'}
                                </div>
                            </div>
                            <button type="button" role="menuitem" onClick={() => { setMenuOpen(false); navigate('/profile'); }} style={{ display: 'block', width: '100%', textAlign: 'left', padding: '6px 8px', border: 'none', background: 'transparent', cursor: 'pointer' }}>
                                View Profile
                            </button>
                            <button type="button" role="menuitem" onClick={() => { setMenuOpen(false); navigate('/profile'); }} style={{ display: 'block', width: '100%', textAlign: 'left', padding: '6px 8px', border: 'none', background: 'transparent', cursor: 'pointer' }}>
                                Account Settings
                            </button>
                            <button type="button" role="menuitem" onClick={() => { setMenuOpen(false); navigate('/profile'); }} style={{ display: 'block', width: '100%', textAlign: 'left', padding: '6px 8px', border: 'none', background: 'transparent', cursor: 'pointer' }}>
                                Security
                            </button>
                            <button type="button" role="menuitem" onClick={() => { setMenuOpen(false); navigate('/profile'); }} style={{ display: 'block', width: '100%', textAlign: 'left', padding: '6px 8px', border: 'none', background: 'transparent', cursor: 'pointer' }}>
                                Help &amp; Support
                            </button>
                            <hr style={{ margin: '6px 0', borderColor: '#e5e7f1' }} />
                            <button type="button" role="menuitem" onClick={handleLogout} style={{ display: 'block', width: '100%', textAlign: 'left', padding: '6px 8px', border: 'none', background: 'transparent', color: '#dc2626', cursor: 'pointer' }}>
                                Log out
                            </button>
                        </div>
                    )}
                </div>
            )}
        </header>
    );
};

export default Header;
