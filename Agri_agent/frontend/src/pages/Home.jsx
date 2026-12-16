import React from 'react';
import { motion } from 'framer-motion';
import { useNavigate } from 'react-router-dom';
import { Activity, Leaf, CloudRain, BarChart3, ArrowRight, ShieldCheck } from 'lucide-react';

export default function Home() {
    const navigate = useNavigate();

    // Determine login state to decide CTA text and route
    const isLoggedIn = !!localStorage.getItem('access_token');

    const handleStart = () => {
        if (isLoggedIn) {
            navigate('/workspace');
        } else {
            navigate('/auth');
        }
    };

    return (
        <div className="min-h-screen bg-[#F8FAFC] font-sans text-slate-900 overflow-hidden relative">

            {/* Background decoration */}
            <div className="absolute top-[-10%] left-[-10%] w-[40%] h-[40%] bg-green-200/30 rounded-full blur-3xl pointer-events-none" />
            <div className="absolute bottom-[-10%] right-[-10%] w-[30%] h-[30%] bg-blue-200/30 rounded-full blur-3xl pointer-events-none" />

            {/* Minimal navigation */}
            <nav className="relative z-10 max-w-7xl mx-auto px-6 py-6 flex justify-between items-center">
                <div className="flex items-center gap-3">
                    <div className="bg-green-600 p-2.5 rounded-2xl shadow-xl shadow-green-100">
                        <Activity className="w-6 h-6 text-white" />
                    </div>
                    <span className="text-2xl font-black text-green-900 tracking-tighter italic">AgriIntel</span>
                </div>
                <button
                    onClick={handleStart}
                    className="text-sm font-bold text-slate-600 hover:text-green-600 transition-colors"
                >
                    {isLoggedIn ? 'Back to Workspace' : 'Login / Register'}
                </button>
            </nav>

            {/* Hero section */}
            <main className="relative z-10 max-w-7xl mx-auto px-6 pt-20 pb-32 flex flex-col items-center text-center">
                <motion.div
                    initial={{ opacity: 0, y: 20 }}
                    animate={{ opacity: 1, y: 0 }}
                    transition={{ duration: 0.5 }}
                    className="inline-flex items-center gap-2 px-4 py-2 rounded-full bg-green-50 text-green-700 font-bold text-xs uppercase tracking-widest mb-8 border border-green-100/50 shadow-sm"
                >
                    <ShieldCheck size={16} />
                    Next-Generation Smart Agriculture Infrastructure
                </motion.div>

                <motion.div
                    initial={{ opacity: 0, y: 20 }}
                    animate={{ opacity: 1, y: 0 }}
                    transition={{ duration: 0.5, delay: 0.1 }}
                >
                    <h1 className="text-6xl md:text-7xl font-black text-slate-900 tracking-tight leading-tight mb-6">
                        AI-Powered <br className="hidden md:block" />
                        <span className="text-transparent bg-clip-text bg-gradient-to-r from-green-500 to-emerald-700">
                            Plant Pathology Diagnostics
                        </span>
                    </h1>
                </motion.div>

                <motion.div
                    initial={{ opacity: 0, y: 20 }}
                    animate={{ opacity: 1, y: 0 }}
                    transition={{ duration: 0.5, delay: 0.2 }}
                    className="max-w-2xl mx-auto mb-12"
                >
                    <p className="text-lg md:text-xl text-slate-500 font-medium leading-relaxed">
                        Upload affected plant images and combine them with real-time weather context. AgriIntel delivers high-accuracy disease identification and expert treatment guidance in seconds.
                    </p>
                </motion.div>

                <motion.div
                    initial={{ opacity: 0, scale: 0.95 }}
                    animate={{ opacity: 1, scale: 1 }}
                    transition={{ duration: 0.5, delay: 0.3 }}
                >
                    <button
                        onClick={handleStart}
                        className="group relative inline-flex items-center justify-center gap-3 px-8 py-5 bg-green-600 text-white rounded-[2rem] font-black text-lg overflow-hidden shadow-2xl shadow-green-200 transition-transform active:scale-95"
                    >
                        <span className="absolute inset-0 w-full h-full -mt-1 rounded-lg opacity-30 bg-gradient-to-b from-transparent via-transparent to-black pointer-events-none"></span>
                        {isLoggedIn ? 'Enter My Workspace' : 'Start Diagnosis for Free'}
                        <ArrowRight className="group-hover:translate-x-1 transition-transform" />
                    </button>
                </motion.div>

                {/* Core feature cards */}
                <motion.div
                    initial={{ opacity: 0, y: 40 }}
                    animate={{ opacity: 1, y: 0 }}
                    transition={{ duration: 0.7, delay: 0.4 }}
                    className="grid grid-cols-1 md:grid-cols-3 gap-6 mt-24 w-full"
                >
                    <div className="bg-white p-8 rounded-[2.5rem] text-left border border-slate-100 shadow-sm hover:shadow-xl hover:-translate-y-1 transition-all">
                        <div className="w-14 h-14 bg-green-50 text-green-600 rounded-2xl flex items-center justify-center mb-6">
                            <Leaf size={28} />
                        </div>
                        <h3 className="text-xl font-black text-slate-800 mb-3">Multi-Image Precision Recognition</h3>
                        <p className="text-slate-500 font-medium text-sm leading-relaxed">Upload multiple affected-area images at once. The AI engine performs cross-angle analysis to produce higher-confidence species and disease results.</p>
                    </div>

                    <div className="bg-white p-8 rounded-[2.5rem] text-left border border-slate-100 shadow-sm hover:shadow-xl hover:-translate-y-1 transition-all">
                        <div className="w-14 h-14 bg-blue-50 text-blue-500 rounded-2xl flex items-center justify-center mb-6">
                            <CloudRain size={28} />
                        </div>
                        <h3 className="text-xl font-black text-slate-800 mb-3">Weather Data Integration</h3>
                        <p className="text-slate-500 font-medium text-sm leading-relaxed">Automatically fetch regional historical temperature and rainfall data so environmental factors are included in pathology reasoning.</p>
                    </div>

                    <div className="bg-white p-8 rounded-[2.5rem] text-left border border-slate-100 shadow-sm hover:shadow-xl hover:-translate-y-1 transition-all">
                        <div className="w-14 h-14 bg-amber-50 text-amber-500 rounded-2xl flex items-center justify-center mb-6">
                            <BarChart3 size={28} />
                        </div>
                        <h3 className="text-xl font-black text-slate-800 mb-3">Diagnosis Record Tracking</h3>
                        <p className="text-slate-500 font-medium text-sm leading-relaxed">All diagnosis records are securely persisted in the cloud and shown in a visual dashboard to help build your crop pathology knowledge base.</p>
                    </div>
                </motion.div>
            </main>
        </div>
    );
}
