import React from 'react';
import { BrowserRouter as Router, Navigate, Route, Routes } from 'react-router-dom';
import Header from './components/Header';
import JobForm from './components/JobForm';
import ResumeUpload from './components/ResumUpload';
import { AuthProvider, useAuth } from './context/AuthContext';
import Dashboard from './pages/Dashboard';
import ForgotPassword from './pages/ForgotPassword';
import Home from './pages/Home';
import Login from './pages/Login';
import Profile from './pages/Profile';
import Register from './pages/Register';
import Screening from './pages/Screening';
import VerifyEmail from './pages/VerifyEmail';

const ProtectedRoute: React.FC<{ children: React.ReactElement; requireRecruiter?: boolean }> = ({
  children,
  requireRecruiter = false,
}) => {
  const { isAuthenticated, loading, user } = useAuth();
  if (loading) return <div style={{ padding: '24px' }}>Checking session...</div>;
  if (!isAuthenticated) return <Navigate to="/login" replace />;
  if (requireRecruiter && user?.role !== 'recruiter') {
    return <Navigate to="/dashboard" replace />;
  }
  return children;
};

const App: React.FC = () => {
  return (
    <AuthProvider>
      <Router>
        <Header />
        <Routes>
          <Route path="/" element={<Home />} />
          <Route path="/login" element={<Login />} />
          <Route path="/register" element={<Register />} />
          <Route path="/verify-email" element={<VerifyEmail />} />
          <Route path="/forgot-password" element={<ForgotPassword />} />
          <Route
            path="/dashboard"
            element={
              <ProtectedRoute>
                <Dashboard />
              </ProtectedRoute>
            }
          />
          <Route
            path="/profile"
            element={
              <ProtectedRoute>
                <Profile />
              </ProtectedRoute>
            }
          />
          <Route
            path="/upload"
            element={
              <ProtectedRoute requireRecruiter>
                <ResumeUpload />
              </ProtectedRoute>
            }
          />
          <Route
            path="/jobs"
            element={
              <ProtectedRoute requireRecruiter>
                <JobForm />
              </ProtectedRoute>
            }
          />
          <Route
            path="/screening"
            element={
              <ProtectedRoute requireRecruiter>
                <Screening />
              </ProtectedRoute>
            }
          />
        </Routes>
      </Router>
    </AuthProvider>
  );
};

export default App;
