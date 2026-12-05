import React, { useEffect, useState } from 'react';
import { ScreeningResults } from '../components/ScreeningResults';
import {
    deleteScreeningSession,
    getExportCsvUrl,
    getScreeningResults,
    listScreeningSessions,
    screenResumes,
} from '../services/screeningService';
import { ScreeningSessionResponse, SessionSummary } from '../types/resume';

const DEFAULT_JD = `# Job Description: Junior Python Developer

**Job Title:** Junior Python Developer
**Department:** Engineering
**Experience:** 0–2 years
**Employment Type:** Full-time

## About the Role
We are looking for a Junior Python Developer to develop, test, and maintain Python-based applications and services.

## Key Responsibilities
- Develop and maintain application features using Python.
- Develop and consume REST APIs and write SQL queries.
- Use Git for version control and write unit tests.

## Required Qualifications
- Bachelor’s degree in Computer Science, Information Technology, or related field.
- Strong fundamentals in Python, REST APIs, JSON, SQL, Git, Communication, and Teamwork.`;

const Screening: React.FC = () => {
    const [files, setFiles] = useState<File[]>([]);
    const [jobDescription, setJobDescription] = useState<string>(DEFAULT_JD);
    const [requiredSkills, setRequiredSkills] = useState<string>('');
    const [keywordWeightPct, setKeywordWeightPct] = useState<number>(55);
    const [session, setSession] = useState<ScreeningSessionResponse | null>(null);
    const [sessions, setSessions] = useState<SessionSummary[]>([]);
    const [loading, setLoading] = useState<boolean>(false);
    const [error, setError] = useState<string | null>(null);

    const refreshSessions = async () => {
        try {
            setSessions(await listScreeningSessions());
        } catch {
            // Backend may not be running during static build/view
        }
    };

    useEffect(() => {
        refreshSessions();
    }, []);

    const handleFileChange = (event: React.ChangeEvent<HTMLInputElement>) => {
        if (event.target.files) {
            setFiles(Array.from(event.target.files));
        }
    };

    const handleScreen = async () => {
        if (jobDescription.trim().length < 10) {
            setError('Please enter a job description of at least 10 characters.');
            return;
        }
        if (files.length === 0) {
            setError('Please select at least one PDF resume.');
            return;
        }
        setLoading(true);
        setError(null);
        try {
            const kw = keywordWeightPct / 100;
            const sem = Number((1 - kw).toFixed(2));
            const res = await screenResumes({
                jobDescription,
                requiredSkills,
                keywordWeight: kw,
                semanticWeight: sem,
                files,
            });
            setSession(res);
            refreshSessions();
        } catch (err) {
            const message = err instanceof Error ? err.message : 'Failed to screen resumes.';
            setError(message);
        } finally {
            setLoading(false);
        }
    };

    const handleLoadSession = async (sessionId: string) => {
        if (!sessionId) return;
        setLoading(true);
        setError(null);
        try {
            const loaded = await getScreeningResults(sessionId);
            setSession(loaded);
            setJobDescription(loaded.job_description);
            setRequiredSkills(loaded.required_skills.join(', '));
        } catch {
            setError(`Could not load session ${sessionId}.`);
        } finally {
            setLoading(false);
        }
    };

    const handleDeleteSession = async () => {
        if (!session) return;
        try {
            await deleteScreeningSession(session.session_id);
            setSession(null);
            refreshSessions();
        } catch {
            setError(`Could not delete session ${session.session_id}.`);
        }
    };

    return (
        <div style={{ maxWidth: '1100px', margin: '0 auto', padding: '24px' }}>
            <h1>Nexus Hire — Resume Screening</h1>
            <div style={{ marginBottom: '12px' }}>
                <label htmlFor="jd-input"><strong>Job Description</strong></label>
                <textarea
                    id="jd-input"
                    rows={10}
                    style={{ width: '100%', display: 'block', marginTop: '6px' }}
                    value={jobDescription}
                    onChange={(e) => setJobDescription(e.target.value)}
                />
            </div>
            <div style={{ marginBottom: '12px' }}>
                <label htmlFor="skills-input"><strong>Required Skills Override (optional)</strong></label>
                <input
                    id="skills-input"
                    type="text"
                    style={{ width: '100%', display: 'block', marginTop: '6px' }}
                    placeholder="Leave blank to auto-extract from Required sections"
                    value={requiredSkills}
                    onChange={(e) => setRequiredSkills(e.target.value)}
                />
            </div>
            <div style={{ marginBottom: '12px' }}>
                <label htmlFor="weight-slider">
                    Keyword Weight: {keywordWeightPct}% | Semantic Weight: {100 - keywordWeightPct}%
                </label>
                <input
                    id="weight-slider"
                    type="range"
                    min={0}
                    max={100}
                    value={keywordWeightPct}
                    onChange={(e) => setKeywordWeightPct(Number(e.target.value))}
                />
            </div>
            <div style={{ marginBottom: '12px' }}>
                <input type="file" multiple onChange={handleFileChange} />
            </div>
            <div style={{ display: 'flex', gap: '10px', flexWrap: 'wrap', marginBottom: '16px' }}>
                <button type="button" onClick={handleScreen} disabled={loading}>
                    {loading ? 'Screening...' : 'Screen & Rank Resumes'}
                </button>
                <select onChange={(e) => handleLoadSession(e.target.value)} defaultValue="">
                    <option value="">Load past session ({sessions.length})...</option>
                    {sessions.map((s) => (
                        <option key={s.session_id} value={s.session_id}>
                            {s.title_preview} ({s.processed_count} ranked)
                        </option>
                    ))}
                </select>
                {session && (
                    <>
                        <a href={getExportCsvUrl(session.session_id)}>Export CSV</a>
                        <button type="button" onClick={handleDeleteSession}>Delete Session</button>
                    </>
                )}
            </div>
            {error && <p style={{ color: 'red' }}>{error}</p>}
            {session && (
                <ScreeningResults
                    candidates={session.ranked_candidates}
                    skippedFiles={session.skipped_files}
                />
            )}
        </div>
    );
};

export default Screening;
