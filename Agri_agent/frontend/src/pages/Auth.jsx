import React, { useState } from 'react';
import { motion, AnimatePresence } from 'framer-motion';
import { useTranslation } from 'react-i18next';
import axios from 'axios';
import { 
    Mail, Lock, ArrowLeft, Loader2, CheckCircle2, 
    ShieldCheck, AlertCircle, Eye, EyeOff, Check
} from 'lucide-react';
import { useNavigate } from 'react-router-dom';

export default function Auth() {
    const { t, i18n } = useTranslation();
    const navigate = useNavigate();

    const [step, setStep] = useState('form'); // form, success
    const [mode, setMode] = useState('login');

    const [email, setEmail] = useState('');
    const [password, setPassword] = useState('');
    const [confirmPassword, setConfirmPassword] = useState('');

    const [showPassword, setShowPassword] = useState(false);
    const [showConfirmPassword, setShowConfirmPassword] = useState(false);
    const [isLoading, setIsLoading] = useState(false);
    const [error, setError] = useState('');

    // Password strength checks
    const checks = {
        length: password.length >= 8 && password.length <= 20,
        upper: /[A-Z]/.test(password),
        lower: /[a-z]/.test(password),
        number: /[0-9]/.test(password),
        special: /[@$!%*?&]/.test(password),
        match: mode === 'register' ? (password === confirmPassword && confirmPassword !== '') : true
    };
    const isPasswordValid = Object.values(checks).every(Boolean);

    const handleSubmit = async (e) => {
        e.preventDefault();
        setIsLoading(true);
        setError('');

        try {
            // Keep base path aligned with backend API
            const API_BASE = "http://127.0.0.1:8000/api/auth";

            if (mode === 'register') {
                // Register via backend /register endpoint
                await axios.post(`${API_BASE}/register`, {
                    email,
                    password,
                    lang: i18n.language
                });

                setStep('success');
                // After successful registration, switch to login mode automatically
                setTimeout(() => {
                    setMode('login');
                    setStep('form');
                    setPassword('');
                    setConfirmPassword('');
                }, 2000);

            } else {
                // Login: FastAPI OAuth2 expects FormData
                const formData = new FormData();
                formData.append('username', email); // OAuth2 standard field name is username
                formData.append('password', password);

                const res = await axios.post(`${API_BASE}/login`, formData);

                // Unified token storage
                localStorage.setItem('access_token', res.data.access_token);

                setStep('success');
                // Redirect to workspace after successful login
                setTimeout(() => navigate('/workspace'), 1500);
            }
        } catch (err) {
            // Capture detailed backend error
            setError(err.response?.data?.detail || "Operation failed, please try again.");
        } finally {
            setIsLoading(false);
        }
    };

    const Requirement = ({ met, text }) => (
        <div className={`flex items-center gap-2 text-xs font-bold transition-colors ${met ? 'text-green-500' : 'text-slate-300'}`}>
            {met ? <Check size={12} strokeWidth={3} /> : <div className="w-3 h-3 border-2 border-slate-200 rounded-full" />}
            {text}
        </div>
    );

    return (
        <div className="min-h-screen bg-slate-50 font-sans text-slate-900 pb-20">
            <div className="flex flex-col items-center justify-center pt-20 px-6">
                <motion.div initial={{ opacity: 0 }} animate={{ opacity: 1 }}>
                    <button
                        onClick={() => navigate('/')}
                        className="flex items-center gap-2 text-slate-400 hover:text-green-600 font-bold text-sm mb-6 transition-colors group"
                    >
                        <ArrowLeft size={16} className="group-hover:-translate-x-1 transition-transform" />
                        Back to Home
                    </button>
                </motion.div>

                <motion.div layout className="w-full max-w-md bg-white rounded-[2.5rem] shadow-2xl p-10 border border-slate-100 min-h-[500px] flex flex-col justify-center overflow-hidden">
                    <AnimatePresence mode="wait">
                        {step === 'success' ? (
                            <motion.div key="success" initial={{ scale: 0.9, opacity: 0 }} animate={{ scale: 1, opacity: 1 }} className="text-center">
                                <div className="w-20 h-20 bg-green-100 text-green-600 rounded-full flex items-center justify-center mx-auto mb-6">
                                    <CheckCircle2 size={40}/>
                                </div>
                                <h2 className="text-2xl font-black mb-2 text-slate-900">
                                    {mode === 'login' ? 'Login Successful' : 'Registration Successful'}
                                </h2>
                                <p className="text-slate-500 font-medium mb-8">
                                    {mode === 'login' ? 'Redirecting to workspace...' : 'Please sign in with your new account'}
                                </p>
                                <Loader2 className="animate-spin mx-auto text-green-500" />
                            </motion.div>
                        ) : (
                            <motion.div key={mode} initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }}>
                                <div className="flex bg-slate-100 p-1.5 rounded-2xl mb-8">
                                    <button onClick={() => {setMode('login'); setError('')}} className={`flex-1 py-2.5 rounded-xl text-sm font-bold transition-all ${mode === 'login' ? 'bg-white text-green-600 shadow-sm' : 'text-slate-500'}`}>Login</button>
                                    <button onClick={() => {setMode('register'); setError('')}} className={`flex-1 py-2.5 rounded-xl text-sm font-bold transition-all ${mode === 'register' ? 'bg-white text-green-600 shadow-sm' : 'text-slate-500'}`}>Register</button>
                                </div>

                                <h2 className="text-3xl font-black mb-2 tracking-tight text-slate-900">
                                    {mode === 'login' ? 'Welcome Back' : 'Create Account'}
                                </h2>
                                <p className="text-slate-500 mb-8 font-medium text-sm">
                                    {mode === 'register' ? 'Join AgriIntel and start smart agriculture' : 'Continue your plant health diagnosis'}
                                </p>

                                {error && (
                                    <div className="mb-6 p-4 bg-red-50 text-red-600 border border-red-100 rounded-2xl text-xs font-bold flex items-center gap-2 animate-pulse">
                                        <AlertCircle size={14}/>{error}
                                    </div>
                                )}

                                <form onSubmit={handleSubmit} className="space-y-4">
                                    <div className="relative group">
                                        <Mail className="absolute left-4 top-1/2 -translate-y-1/2 text-slate-400 group-focus-within:text-green-500 transition-colors" size={18}/>
                                        <input required type="email" value={email} onChange={e => setEmail(e.target.value)} placeholder="Email" className="w-full pl-12 pr-4 py-4 bg-slate-50 border border-slate-100 rounded-2xl outline-none focus:ring-2 focus:ring-green-500/20 font-medium" />
                                    </div>

                                    <div className="relative group">
                                        <Lock className="absolute left-4 top-1/2 -translate-y-1/2 text-slate-400 group-focus-within:text-green-500 transition-colors" size={18}/>
                                        <input required type={showPassword ? "text" : "password"} value={password} onChange={e => setPassword(e.target.value)} placeholder="Password" className="w-full pl-12 pr-12 py-4 bg-slate-50 border border-slate-100 rounded-2xl outline-none focus:ring-2 focus:ring-green-500/20 font-medium" />
                                        <button type="button" onClick={() => setShowPassword(!showPassword)} className="absolute right-4 top-1/2 -translate-y-1/2 text-slate-400 hover:text-green-500">
                                            {showPassword ? <EyeOff size={18}/> : <Eye size={18}/>}
                                        </button>
                                    </div>

                                    {mode === 'register' && (
                                        <motion.div initial={{ height: 0, opacity: 0 }} animate={{ height: 'auto', opacity: 1 }} className="space-y-4">
                                            <div className="relative group">
                                                <ShieldCheck className="absolute left-4 top-1/2 -translate-y-1/2 text-slate-400 group-focus-within:text-green-500 transition-colors" size={18}/>
                                                <input required type={showConfirmPassword ? "text" : "password"} value={confirmPassword} onChange={e => setConfirmPassword(e.target.value)} placeholder="Confirm Password" className="w-full pl-12 pr-12 py-4 bg-slate-50 border border-slate-100 rounded-2xl outline-none focus:ring-2 focus:ring-green-500/20 font-medium" />
                                                <button type="button" onClick={() => setShowConfirmPassword(!showConfirmPassword)} className="absolute right-4 top-1/2 -translate-y-1/2 text-slate-400 hover:text-green-500">
                                                    {showConfirmPassword ? <EyeOff size={18}/> : <Eye size={18}/>}
                                                </button>
                                            </div>
                                            <div className="p-4 bg-slate-50 rounded-2xl grid grid-cols-1 gap-2 border border-slate-100">
                                                <Requirement met={checks.length} text="8-20 characters" />
                                                <Requirement met={checks.upper && checks.lower} text="Contains uppercase and lowercase letters" />
                                                <Requirement met={checks.number} text="Contains numbers" />
                                                <Requirement met={checks.special} text="Contains special characters" />
                                                <Requirement met={checks.match} text="Passwords match" />
                                            </div>
                                        </motion.div>
                                    )}

                                    <button
                                        disabled={isLoading || (mode === 'register' && !isPasswordValid)}
                                        className={`w-full py-4 rounded-2xl font-bold flex items-center justify-center shadow-xl transition-all active:scale-[0.98] ${
                                            (isLoading || (mode === 'register' && !isPasswordValid))
                                            ? 'bg-slate-200 text-slate-400 cursor-not-allowed shadow-none'
                                            : 'bg-green-600 text-white shadow-green-100 hover:bg-green-700'
                                        }`}
                                    >
                                        {isLoading ? <Loader2 className="animate-spin" /> : (mode === 'login' ? 'Sign In' : 'Sign Up')}
                                    </button>
                                </form>
                            </motion.div>
                        )}
                    </AnimatePresence>
                </motion.div>
            </div>
        </div>
    );
}
