import React from 'react';
import { Link } from 'react-router-dom';

const Dashboard: React.FC = () => {
    return (
        <div className="dashboard">
            <h1>Dashboard</h1>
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