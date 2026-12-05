import React, { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { useAuth } from '../context/AuthContext';
import {
    applyToPortalJob,
    JobApplication,
    JobPosting,
    listMyApplications,
    listPortalJobs,
} from '../services/portalService';

const Dashboard: React.FC = () => {
    const { user } = useAuth();
    const [openJobs, setOpenJobs] = useState<JobPosting[]>([]);
    const [myApps, setMyApps] = useState<JobApplication[]>([]);
    const [selectedFiles, setSelectedFiles] = useState<Record<string, File | null>>({});
    const [message, setMessage] = useState('');
    const [error, setError] = useState('');

    const refreshApplicantData = async () => {
        try {
            const [jobs, apps] = await Promise.all([listPortalJobs('open'), listMyApplications()]);
            setOpenJobs(jobs);
            setMyApps(apps);
        } catch {
            // Keep view resilient
        }
    };

    useEffect(() => {
        if (user?.role === 'applicant') {
            refreshApplicantData();
        }
    }, [user]);

    const handleApply = async (postingId: string) => {
        const file = selectedFiles[postingId];
        setError('');
        setMessage('');
        if (!file) {
            setError('Please select a resume file before submitting.');
            return;
        }
        try {
            const app = await applyToPortalJob(postingId, file);
            setMessage(
                `Submitted to ${app.job_title} · AI Match: ${app.ai_match_score.toFixed(1)}% · Predicted Role: ${app.predicted_role}`
            );
            await refreshApplicantData();
        } catch (err: unknown) {
            const detail =
                (err as { response?: { data?: { detail?: string } } })?.response?.data?.detail ||
                'Could not submit application.';
            setError(detail);
        }
    };

    if (user?.role === 'applicant') {
        return (
            <div style={{ padding: '24px', maxWidth: '960px', margin: '0 auto' }}>
                <h1>Applicant Portal</h1>
                <p>Browse open roles, submit your resume in any supported format, and track your status.</p>
                {message && <p role="status" style={{ color: '#059669' }}>{message}</p>}
                {error && <p role="alert" style={{ color: '#dc2626' }}>{error}</p>}

                <h2>Open Roles</h2>
                {openJobs.length === 0 ? (
                    <p>No open roles published right now.</p>
                ) : (
                    openJobs.map((job) => (
                        <div key={job.posting_id} style={{ border: '1px solid #d1d5db', padding: '14px', borderRadius: '8px', marginBottom: '12px' }}>
                            <h3>{job.title} ({job.department})</h3>
                            <p>{job.job_description}</p>
                            <input
                                type="file"
                                onChange={(e) =>
                                    setSelectedFiles((prev) => ({
                                        ...prev,
                                        [job.posting_id]: e.target.files?.[0] || null,
                                    }))
                                }
                            />
                            <button type="button" onClick={() => handleApply(job.posting_id)} style={{ marginLeft: '8px' }}>
                                Submit Resume &amp; Apply
                            </button>
                        </div>
                    ))
                )}

                <h2>My Applications</h2>
                {myApps.length === 0 ? (
                    <p>No applications submitted yet.</p>
                ) : (
                    <ul>
                        {myApps.map((app) => (
                            <li key={app.application_id}>
                                <strong>{app.job_title}</strong> ({app.resume_filename}) — AI Match: {app.ai_match_score.toFixed(1)}% · Status: {app.status}
                            </li>
                        ))}
                    </ul>
                )}
            </div>
        );
    }

    return (
        <div className="dashboard" style={{ padding: '24px', maxWidth: '900px', margin: '0 auto' }}>
            <h1>Recruiter Dashboard</h1>
            <nav>
                <ul>
                    <li>
                        <Link to="/upload">Upload Resume</Link>
                    </li>
                    <li>
                        <Link to="/jobs">Manage Jobs</Link>
                    </li>
                    <li>
                        <Link to="/screening">Screen Resumes</Link>
                    </li>
                </ul>
            </nav>
        </div>
    );
};

export default Dashboard;
