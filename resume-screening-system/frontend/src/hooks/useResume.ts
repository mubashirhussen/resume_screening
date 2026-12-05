import { useState } from 'react';
import { uploadResume } from '../services/api';
import { Resume } from '../types/resume';

const useResume = () => {
    const [loading, setLoading] = useState(false);
    const [error, setError] = useState<string | null>(null);
    const [resumeData, setResumeData] = useState<Resume | null>(null);

    const handleResumeUpload = async (file: File) => {
        setLoading(true);
        setError(null);
        try {
            const formData = new FormData();
            formData.append('files', file);
            const data = await uploadResume(formData);
            setResumeData(data);
        } catch (err) {
            setError('Failed to upload resume. Please try again.');
        } finally {
            setLoading(false);
        }
    };

    return {
        loading,
        error,
        resumeData,
        handleResumeUpload,
    };
};

export default useResume;