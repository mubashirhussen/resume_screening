import React from 'react';
import { RankedCandidate, SkippedFile } from '../types/resume';

interface ScreeningResultsProps {
    candidates: RankedCandidate[];
    skippedFiles?: SkippedFile[];
}

export const ScreeningResults: React.FC<ScreeningResultsProps> = ({
    candidates,
    skippedFiles = [],
}) => {
    return (
        <div>
            <h2>Ranked Candidates ({candidates.length})</h2>
            {candidates.length === 0 ? (
                <p>No valid PDF resumes were ranked.</p>
            ) : (
                <table style={{ width: '100%', borderCollapse: 'collapse', marginTop: '12px' }}>
                    <thead>
                        <tr>
                            <th>Rank</th>
                            <th>Candidate</th>
                            <th>Predicted Role</th>
                            <th>Match Score</th>
                            <th>Matched Skills</th>
                            <th>Missing Skills</th>
                            <th>Qualification &amp; Experience</th>
                        </tr>
                    </thead>
                    <tbody>
                        {candidates.map((c) => {
                            const displayName =
                                c.candidate_name && c.candidate_name !== 'Not specified'
                                    ? c.candidate_name
                                    : c.candidate_id;
                            const expText =
                                c.experience_years && c.experience_years !== 'Not specified'
                                    ? `${c.experience_level} (${c.experience_years})`
                                    : c.experience_level;
                            return (
                                <tr key={`${c.rank}-${c.candidate_id}`}>
                                    <td>#{c.rank}</td>
                                    <td>
                                        <strong>{displayName}</strong>
                                        <div><small>{c.filename} ({c.extraction_method})</small></div>
                                    </td>
                                    <td>{c.predicted_role}</td>
                                    <td>
                                        <strong>{c.overall_score.toFixed(1)}%</strong>
                                        <div><small>{c.score_explanation}</small></div>
                                    </td>
                                    <td>{c.matched_skills.length ? c.matched_skills.join(', ') : 'None'}</td>
                                    <td>{c.missing_skills.length ? c.missing_skills.join(', ') : 'All matched'}</td>
                                    <td>
                                        {c.qualification} / {expText}
                                    </td>
                                </tr>
                            );
                        })}
                    </tbody>
                </table>
            )}
            {skippedFiles.length > 0 && (
                <div style={{ marginTop: '16px' }}>
                    <strong>Skipped / Deduplicated Files ({skippedFiles.length}):</strong>
                    <ul>
                        {skippedFiles.map((s, idx) => (
                            <li key={`${s.filename}-${idx}`}>
                                {s.filename} [{s.status}]: {s.reason}
                            </li>
                        ))}
                    </ul>
                </div>
            )}
        </div>
    );
};

export default ScreeningResults;
