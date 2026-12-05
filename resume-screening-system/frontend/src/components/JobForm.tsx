import React, { useState } from 'react';
import { createJob } from '../services/api';

const JobForm: React.FC = () => {
    const [jobTitle, setJobTitle] = useState('');
    const [jobDescription, setJobDescription] = useState('');
    const [requiredSkills, setRequiredSkills] = useState('');
    const [statusMessage, setStatusMessage] = useState<string | null>(null);
    const [error, setError] = useState<string | null>(null);
    const [submitting, setSubmitting] = useState(false);

    const handleSubmit = async (e: React.FormEvent) => {
        e.preventDefault();
        setStatusMessage(null);
        setError(null);
        const fullDescription = jobTitle.trim()
            ? `# Job Description: ${jobTitle.trim()}\n\n${jobDescription.trim()}`
            : jobDescription.trim();
        if (fullDescription.length < 10) {
            setError('Please enter at least 10 characters in the job description.');
            return;
        }

        setSubmitting(true);
        try {
            const parsedSkills = requiredSkills
                .split(',')
                .map((s) => s.trim())
                .filter(Boolean);
            const created = await createJob({
                job_description: fullDescription,
                required_skills: parsedSkills.length ? parsedSkills : undefined,
            });
            setStatusMessage(
                `Saved Job ID ${created.job_id} — Extracted required skills: ${
                    created.required_skills.length ? created.required_skills.join(', ') : 'None'
                }`
            );
        } catch (err: unknown) {
            setError(err instanceof Error ? err.message : 'Failed to submit job description.');
        } finally {
            setSubmitting(false);
        }
    };

    return (
        <form onSubmit={handleSubmit} style={{ maxWidth: '720px', margin: '24px auto', padding: '16px' }}>
            <h2>Create Job Description</h2>
            <div style={{ marginBottom: '12px' }}>
                <label htmlFor="jobTitle">Job Title</label>
                <input
                    type="text"
                    id="jobTitle"
                    style={{ width: '100%', display: 'block', marginTop: '4px' }}
                    value={jobTitle}
                    onChange={(e) => setJobTitle(e.target.value)}
                    required
                />
            </div>
            <div style={{ marginBottom: '12px' }}>
                <label htmlFor="jobDescription">Job Description</label>
                <textarea
                    id="jobDescription"
                    rows={8}
                    style={{ width: '100%', display: 'block', marginTop: '4px' }}
                    value={jobDescription}
                    onChange={(e) => setJobDescription(e.target.value)}
                    required
                />
            </div>
            <div style={{ marginBottom: '12px' }}>
                <label htmlFor="requiredSkills">Required Skills (optional, comma-separated)</label>
                <input
                    type="text"
                    id="requiredSkills"
                    style={{ width: '100%', display: 'block', marginTop: '4px' }}
                    value={requiredSkills}
                    onChange={(e) => setRequiredSkills(e.target.value)}
                />
            </div>
            <button type="submit" disabled={submitting}>
                {submitting ? 'Submitting...' : 'Submit Job'}
            </button>
            {statusMessage && <p style={{ color: 'green', marginTop: '10px' }}>{statusMessage}</p>}
            {error && <p style={{ color: 'red', marginTop: '10px' }}>{error}</p>}
        </form>
    );
};

export default JobForm;
