import React, { useEffect, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { useAuth } from '../context/AuthContext';
import {
    deleteAccount,
    exportAccountData,
    getProfile,
    removeAvatar,
    revokeOtherSessions,
    updateProfile,
    uploadAvatar,
    UserProfile,
} from '../services/profileService';

const Profile: React.FC = () => {
    const { refreshUser } = useAuth();
    const navigate = useNavigate();
    const [profile, setProfile] = useState<UserProfile | null>(null);
    const [editing, setEditing] = useState(false);
    const [loading, setLoading] = useState(true);
    const [saving, setSaving] = useState(false);
    const [banner, setBanner] = useState<{ type: 'error' | 'success'; text: string } | null>(null);

    const [fullName, setFullName] = useState('');
    const [email, setEmail] = useState('');
    const [emailPassword, setEmailPassword] = useState('');
    const [phone, setPhone] = useState('');
    const [jobTitle, setJobTitle] = useState('');
    const [company, setCompany] = useState('');
    const [department, setDepartment] = useState('');
    const [designation, setDesignation] = useState('');
    const [location, setLocation] = useState('');
    const [bio, setBio] = useState('');
    const [theme, setTheme] = useState<'light' | 'dark'>('light');
    const [emailNotif, setEmailNotif] = useState(true);
    const [appUpdates, setAppUpdates] = useState(true);
    const [secAlerts, setSecAlerts] = useState(true);
    const [kwWeight, setKwWeight] = useState(0.55);

    const [deleteConfirm, setDeleteConfirm] = useState('');
    const [deletePassword, setDeletePassword] = useState('');

    const syncForm = (p: UserProfile) => {
        setProfile(p);
        setFullName(p.full_name || '');
        setEmail(p.email || '');
        setEmailPassword('');
        setPhone(p.phone || '');
        setJobTitle(p.job_title || '');
        setCompany(p.company || '');
        setDepartment(p.department || '');
        setDesignation(p.designation || '');
        setLocation(p.location || '');
        setBio(p.bio || '');
        setTheme(p.preferences.theme);
        setEmailNotif(p.preferences.email_notifications);
        setAppUpdates(p.preferences.application_updates);
        setSecAlerts(p.preferences.security_alerts);
        setKwWeight(p.preferences.default_keyword_weight);
    };

    useEffect(() => {
        getProfile()
            .then(syncForm)
            .catch(() => setBanner({ type: 'error', text: 'Failed to load profile.' }))
            .finally(() => setLoading(false));
    }, []);

    const handleSave = async (e: React.FormEvent) => {
        e.preventDefault();
        setBanner(null);
        if (fullName.trim().length < 2) {
            setBanner({ type: 'error', text: 'Full name must be at least 2 characters.' });
            return;
        }
        setSaving(true);
        try {
            const updated = await updateProfile({
                full_name: fullName.trim(),
                email: email.trim(),
                current_password: emailPassword || undefined,
                phone: phone.trim(),
                job_title: jobTitle.trim(),
                company: company.trim(),
                department: department.trim(),
                designation: designation.trim(),
                location: location.trim(),
                bio: bio.trim(),
                preferences: {
                    theme,
                    email_notifications: emailNotif,
                    application_updates: appUpdates,
                    security_alerts: secAlerts,
                    default_keyword_weight: kwWeight,
                },
            });
            syncForm(updated);
            setEditing(false);
            await refreshUser();
            setBanner({ type: 'success', text: 'Profile saved.' });
        } catch (err: unknown) {
            const detail =
                (err as { response?: { data?: { detail?: string } } })?.response?.data?.detail ||
                'Could not save profile changes.';
            setBanner({ type: 'error', text: detail });
        } finally {
            setSaving(false);
        }
    };

    const handleAvatar = async (e: React.ChangeEvent<HTMLInputElement>) => {
        const f = e.target.files?.[0];
        if (!f) return;
        try {
            const updated = await uploadAvatar(f);
            syncForm(updated);
            setBanner({ type: 'success', text: 'Profile image updated.' });
        } catch {
            setBanner({ type: 'error', text: 'Could not upload profile image.' });
        }
    };

    const handleRevokeOthers = async () => {
        const res = await revokeOtherSessions();
        const fresh = await getProfile();
        syncForm(fresh);
        setBanner({ type: 'success', text: res.message });
    };

    const handleExport = async () => {
        const blob = await exportAccountData();
        const a = document.createElement('a');
        a.href = URL.createObjectURL(blob);
        a.download = 'NexusHire_Account_Data.json';
        a.click();
        URL.revokeObjectURL(a.href);
    };

    const handleDelete = async () => {
        try {
            await deleteAccount(deleteConfirm, deletePassword || undefined);
            navigate('/login');
        } catch (err: unknown) {
            const detail =
                (err as { response?: { data?: { detail?: string } } })?.response?.data?.detail ||
                'Could not delete account.';
            setBanner({ type: 'error', text: detail });
        }
    };

    if (loading) return <div style={{ padding: '24px' }}>Loading profile...</div>;
    if (!profile) return <div style={{ padding: '24px' }}>Unable to load profile.</div>;

    return (
        <div style={{ maxWidth: '880px', margin: '28px auto', padding: '0 16px' }}>
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '16px' }}>
                <h1>User Profile</h1>
                <div style={{ display: 'flex', gap: '8px' }}>
                    {!editing ? (
                        <button type="button" onClick={() => setEditing(true)}>Edit Profile</button>
                    ) : (
                        <>
                            <button type="button" onClick={handleSave} disabled={saving}>
                                {saving ? 'Saving...' : 'Save Changes'}
                            </button>
                            <button type="button" onClick={() => { syncForm(profile); setEditing(false); }}>
                                Cancel
                            </button>
                        </>
                    )}
                </div>
            </div>

            {banner && (
                <p role="alert" style={{ color: banner.type === 'error' ? '#dc2626' : '#059669' }}>
                    {banner.text}
                </p>
            )}

            <form onSubmit={handleSave}>
                <section>
                    <h2>Personal Information</h2>
                    <div>
                        <input type="file" accept="image/png,image/jpeg,image/webp" onChange={handleAvatar} />
                        {profile.avatar_data && (
                            <button type="button" onClick={async () => syncForm(await removeAvatar())}>
                                Remove Image
                            </button>
                        )}
                    </div>
                    <label>Full Name <input value={fullName} onChange={(e) => setFullName(e.target.value)} disabled={!editing} /></label>
                    <label>Email <input type="email" value={email} onChange={(e) => setEmail(e.target.value)} disabled={!editing} /></label>
                    {editing && email.toLowerCase() !== profile.email.toLowerCase() && profile.auth_provider === 'local' && (
                        <label>Current Password <input type="password" value={emailPassword} onChange={(e) => setEmailPassword(e.target.value)} /></label>
                    )}
                    <label>Phone Number (optional) <input value={phone} onChange={(e) => setPhone(e.target.value)} disabled={!editing} /></label>
                    <label>Job Title (optional) <input value={jobTitle} onChange={(e) => setJobTitle(e.target.value)} disabled={!editing} /></label>
                </section>

                <section>
                    <h2>Professional Details</h2>
                    <label>Company (optional) <input value={company} onChange={(e) => setCompany(e.target.value)} disabled={!editing} /></label>
                    <label>Department (optional) <input value={department} onChange={(e) => setDepartment(e.target.value)} disabled={!editing} /></label>
                    <label>Designation (optional) <input value={designation} onChange={(e) => setDesignation(e.target.value)} disabled={!editing} /></label>
                    <label>Location (optional) <input value={location} onChange={(e) => setLocation(e.target.value)} disabled={!editing} /></label>
                    <label>Short Bio (optional) <textarea value={bio} onChange={(e) => setBio(e.target.value)} disabled={!editing} /></label>
                </section>

                <section>
                    <h2>Account Information</h2>
                    <p>Role: {profile.role} · Created: {profile.created_at} · Email Verified: {profile.email_verified ? 'Verified' : 'Pending'}</p>
                </section>

                <section>
                    <h2>Preferences</h2>
                    <label>
                        Theme
                        <select value={theme} onChange={(e) => setTheme(e.target.value as 'light' | 'dark')} disabled={!editing}>
                            <option value="light">Light</option>
                            <option value="dark">Dark</option>
                        </select>
                    </label>
                </section>
            </form>

            <section>
                <h2>Security</h2>
                <p>Google connection: {profile.google_connected ? 'Connected' : 'Not connected'}</p>
                <p>Active sessions: {profile.active_sessions.length}</p>
                <button type="button" onClick={handleRevokeOthers}>Sign Out of Other Sessions</button>
            </section>

            <section>
                <h2>Privacy</h2>
                <button type="button" onClick={handleExport}>Export Account Data</button>
                <div>
                    <input placeholder="Type DELETE" value={deleteConfirm} onChange={(e) => setDeleteConfirm(e.target.value)} />
                    {profile.auth_provider === 'local' && (
                        <input type="password" value={deletePassword} onChange={(e) => setDeletePassword(e.target.value)} />
                    )}
                    <button type="button" onClick={handleDelete}>Delete Account</button>
                </div>
            </section>
        </div>
    );
};

export default Profile;
