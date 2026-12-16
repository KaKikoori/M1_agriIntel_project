import { BrowserRouter as Router, Routes, Route, Navigate } from 'react-router-dom';
import Home from './pages/Home';       // Home landing page
import Auth from './pages/Auth';
import Workspace from './pages/Workspace';
import History from './pages/History';
import Dashboard from './pages/Dashboard';

// Protected route guard
const ProtectedRoute = ({ children }) => {
  const token = localStorage.getItem('access_token');
  if (!token) return <Navigate to="/auth" replace />;
  return children;
};

function App() {
  return (
    <Router>
      <Routes>
        {/* 1. Default root path shows landing page */}
        <Route path="/" element={<Home />} />

        {/* 2. Login/register page */}
        <Route path="/auth" element={<Auth />} />

        {/* 3. Core feature routes, all protected */}
        <Route path="/workspace" element={<ProtectedRoute><Workspace /></ProtectedRoute>} />
        <Route path="/history" element={<ProtectedRoute><History /></ProtectedRoute>} />
        <Route path="/dashboard" element={<ProtectedRoute><Dashboard /></ProtectedRoute>} />

        {/* Fallback: unknown paths return to home */}
        <Route path="*" element={<Navigate to="/" replace />} />
      </Routes>
    </Router>
  );
}

export default App;
