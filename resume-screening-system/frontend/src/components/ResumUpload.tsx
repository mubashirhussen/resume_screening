import React, { useState } from 'react';
import axios from 'axios';
import { getApiBase } from '../services/screeningService';

const ResumeUpload: React.FC = () => {
    const [file, setFile] = useState<File | null>(null);
    const [uploading, setUploading] = useState(false);
    const [message, setMessage] = useState('');

    const handleFileChange = (event: React.ChangeEvent<HTMLInputElement>) => {
        if (event.target.files && event.target.files[0]) {
            setFile(event.target.files[0]);
        }
    };

    const handleUpload = async () => {
        if (!file) {
            setMessage('Please select a file to upload.');
            return;
        }

        const formData = new FormData();
        formData.append('files', file);

        setUploading(true);
        setMessage('');

        try {
            const response = await axios.post(`${getApiBase()}/api/screening/resumes/upload`, formData, {
                headers: {
                    'Content-Type': 'multipart/form-data',
                },
            });
            setMessage(`Upload complete: batch ${response.data.batch_id} (${response.data.uploaded_count} accepted, ${response.data.skipped_count} skipped)`);
        } catch (error: unknown) {
            const errMsg = error instanceof Error ? error.message : 'Unknown error';
            setMessage('Upload failed: ' + errMsg);
        } finally {
            setUploading(false);
        }
    };

    return (
        <div>
            <h2>Upload Resume</h2>
            <input type="file" onChange={handleFileChange} />
            <button onClick={handleUpload} disabled={uploading}>
                {uploading ? 'Uploading...' : 'Upload'}
            </button>
            {message && <p>{message}</p>}
        </div>
    );
};

export default ResumeUpload;