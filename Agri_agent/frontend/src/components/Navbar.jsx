import React, { useState, useEffect, useRef } from 'react';
import { Link, useNavigate, useLocation } from 'react-router-dom';
import { useTranslation } from 'react-i18next';
import { motion, AnimatePresence } from 'framer-motion';
import { 
    User, Globe, ChevronDown, CheckCircle2, 
    LogOut, Settings, LayoutDashboard, Leaf, Sprout
} from 'lucide-react';

export default function Navbar() {
    const { t, i18n } = useTranslation();
    const navigate = useNavigate();
    const location = useLocation();

    // State management
    const [isLangOpen, setIsLangOpen] = useState(false);
    const [isLoggedIn, setIsLoggedIn] = useState(false);
    const [isUserMenuOpen, setIsUserMenuOpen] = useState(false);
    const [userEmail, setUserEmail] = useState('');

    // Refs for click-outside handling and timers
    const langRef = useRef(null);
    const userRef = useRef(null);
    const timerRef = useRef(null);

    // 1. Initialize login state and route listener
    useEffect(() => {
        const token = localStorage.getItem('agri_token');
        const email = localStorage.getItem('agri_user_email');
        setIsLoggedIn(!!token);
        setUserEmail(email || '');

        // Close all menus on route changes
        setIsLangOpen(false);
        setIsUserMenuOpen(false);
    }, [location]);

    // 2. Close menus when clicking outside
    useEffect(() => {
        const handleClickOutside = (event) => {
            if (langRef.current && !langRef.current.contains(event.target)) {
                setIsLangOpen(false);
            }
            if (userRef.current && !userRef.current.contains(event.target)) {
                setIsUserMenuOpen(false);
            }
        };
        document.addEventListener('mousedown', handleClickOutside);
        return () => document.removeEventListener('mousedown', handleClickOutside);
    }, []);

    // 3. Auto-close after 3 seconds of inactivity
    const resetTimer = () => {
        if (timerRef.current) clearTimeout(timerRef.current);
        if (isUserMenuOpen || isLangOpen) {
            timerRef.current = setTimeout(() => {
                setIsUserMenuOpen(false);
                setIsLangOpen(false);
            }, 3000); // 3-second countdown
        }
    };

    const clearTimer = () => {
        if (timerRef.current) clearTimeout(timerRef.current);
    };

    const handleLogout = () => {
        localStorage.removeItem('agri_token');
        localStorage.removeItem('agri_user_id');
        localStorage.removeItem('agri_user_email');
        setIsLoggedIn(false);
        navigate('/');
    };

    const languages = [
        { code: 'zh', name: 'Chinese (Simplified)', flag: '🇨🇳' },
        { code: 'en', name: 'English', flag: '🇺🇸' },
        { code: 'jp', name: 'Japanese', flag: '🇯🇵' },
        { code: 'fr', name: 'Français', flag: '🇫🇷' },
        { code: 'de', name: 'Deutsch', flag: '🇩🇪' }
    ];
    const currentLang = languages.find(l => i18n.language.startsWith(l.code)) || languages[0];

    return (
        <nav className="flex items-center justify-between px-8 py-5 bg-white/80 backdrop-blur-md sticky top-0 z-50 border-b border-slate-100">
            {/* Logo - green agriculture style */}
            <Link to="/" className="text-2xl font-black text-green-700 tracking-tighter flex items-center gap-2 group">
                <div className="w-8 h-8 bg-green-600 rounded-lg flex items-center justify-center text-white shadow-lg shadow-green-200 group-hover:scale-110 transition-transform">
                    <Leaf size={18} strokeWidth={2.5} />
                </div>
                Agri <span className="text-slate-400 font-light text-xl italic font-serif">AI</span>
            </Link>

            <div className="flex items-center gap-4 md:gap-6">

                {/* Quick navigation to workspace (shown only when logged in) */}
                {isLoggedIn && (
                    <Link
                        to="/workspace"
                        className="hidden md:flex items-center gap-2 px-4 py-2 rounded-xl text-sm font-bold text-slate-600 hover:text-green-700 hover:bg-green-50 transition-all"
                    >
                        <Sprout size={18} className="text-green-600" />
                        <span>Workspace</span>
                    </Link>
                )}

                {/* --- Language selector --- */}
                <div className="relative" ref={langRef} onMouseMove={resetTimer} onMouseLeave={clearTimer}>
                    <button
                        onClick={() => setIsLangOpen(!isLangOpen)}
                        className="flex items-center gap-2 px-3 py-2 rounded-xl hover:bg-slate-100 transition-all text-slate-600 font-bold text-sm"
                    >
                        <Globe size={18} className="text-green-600" />
                        <span className="text-lg leading-none">{currentLang.flag}</span>
                        <ChevronDown size={14} className={`transition-transform duration-300 ${isLangOpen ? 'rotate-180' : ''}`} />
                    </button>

                    <AnimatePresence>
                        {isLangOpen && (
                            <motion.div
                                initial={{ opacity: 0, y: 10, scale: 0.95 }}
                                animate={{ opacity: 1, y: 0, scale: 1 }}
                                exit={{ opacity: 0, y: 10, scale: 0.95 }}
                                className="absolute right-0 mt-2 w-48 bg-white border border-slate-100 rounded-2xl shadow-2xl py-2 z-50 origin-top-right"
                            >
                                {languages.map((item) => (
                                    <button
                                        key={item.code}
                                        onClick={() => { i18n.changeLanguage(item.code); setIsLangOpen(false); }}
                                        className={`w-full flex items-center gap-3 px-4 py-3 text-sm font-medium transition-colors hover:bg-green-50 ${i18n.language.startsWith(item.code) ? 'text-green-700 bg-green-50/50' : 'text-slate-600'}`}
                                    >
                                        <span className="text-xl">{item.flag}</span> {item.name}
                                        {i18n.language.startsWith(item.code) && <CheckCircle2 size={14} className="ml-auto" />}
                                    </button>
                                ))}
                            </motion.div>
                        )}
                    </AnimatePresence>
                </div>

                {/* --- Account / auth section --- */}
                {isLoggedIn ? (
                    <div className="relative" ref={userRef} onMouseMove={resetTimer} onMouseLeave={clearTimer}>
                        <button
                            onClick={() => setIsUserMenuOpen(!isUserMenuOpen)}
                            className="flex items-center gap-3 pl-3 pr-2 py-1.5 bg-slate-50 hover:bg-white rounded-2xl transition-all border border-slate-200 shadow-sm group"
                        >
                            <span className="text-sm font-bold text-slate-700 px-1 hidden sm:inline">{t('nav_profile', 'My Account')}</span>
                            {/* Avatar uses green gradient */}
                            <div className="w-8 h-8 bg-gradient-to-tr from-green-600 to-emerald-400 rounded-xl flex items-center justify-center text-white shadow-lg shadow-green-100 group-hover:scale-105 transition-transform">
                                <User size={18} />
                            </div>
                        </button>

                        <AnimatePresence>
                            {isUserMenuOpen && (
                                <motion.div
                                    initial={{ opacity: 0, y: 10, scale: 0.95 }}
                                    animate={{ opacity: 1, y: 0, scale: 1 }}
                                    exit={{ opacity: 0, y: 10, scale: 0.95 }}
                                    className="absolute right-0 mt-3 w-60 bg-white border border-slate-100 rounded-[2rem] shadow-2xl py-3 z-50 overflow-hidden"
                                >
                                    <div className="px-6 py-4 mb-2 bg-slate-50/50 border-b border-slate-50">
                                        <p className="text-[10px] font-black text-slate-400 uppercase tracking-[0.2em] mb-1">Agri Account</p>
                                        <p className="text-sm font-bold text-slate-800 truncate">{userEmail}</p>
                                    </div>

                                    {/* Link to workspace */}
                                    <Link to="/workspace" className="flex items-center gap-3 px-6 py-3.5 text-sm font-bold text-slate-600 hover:bg-green-50 hover:text-green-700 transition-colors">
                                        <LayoutDashboard size={18} className="text-green-600" /> {t('nav_workspace', 'Diagnosis Workspace')}
                                    </Link>

                                    <Link to="/settings" className="flex items-center gap-3 px-6 py-3.5 text-sm font-bold text-slate-600 hover:bg-green-50 hover:text-green-700 transition-colors">
                                        <Settings size={18} /> {t('nav_settings', 'Settings')}
                                    </Link>

                                    <div className="h-px bg-slate-50 my-1 mx-4"></div>

                                    <button
                                        onClick={handleLogout}
                                        className="w-full flex items-center gap-3 px-6 py-4 text-sm font-bold text-red-500 hover:bg-red-50 transition-colors text-left"
                                    >
                                        <LogOut size={18} /> {t('nav_logout', 'Log Out')}
                                    </button>
                                </motion.div>
                            )}
                        </AnimatePresence>
                    </div>
                ) : (
                    <Link to="/auth" className="group flex items-center gap-2 px-6 py-2.5 bg-slate-900 text-white rounded-xl font-bold hover:bg-green-600 shadow-xl shadow-slate-200 transition-all active:scale-95">
                        <User size={18} className="text-slate-400 group-hover:text-white" />
                        <span>{t('nav_auth', 'Login/Register')}</span>
                    </Link>
                )}
            </div>
        </nav>
    );
}
