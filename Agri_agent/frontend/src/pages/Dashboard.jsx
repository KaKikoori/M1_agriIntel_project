import React, { useEffect, useState } from 'react';
import axios from 'axios';
import { motion } from 'framer-motion';
import {
    LineChart, Line, XAxis, YAxis, CartesianGrid, Tooltip, ResponsiveContainer,
    PieChart, Pie, Cell, Legend
} from 'recharts';
import { ArrowLeft, BarChart3, PieChart as PieIcon, Activity, Zap, Info } from 'lucide-react';
import { useNavigate } from 'react-router-dom';

const COLORS = ['#10b981', '#3b82f6', '#f59e0b', '#ef4444', '#8b5cf6'];

export default function Dashboard() {
    const [stats, setStats] = useState({ top_diseases: [], daily_trend: [] });
    const [loading, setLoading] = useState(true);
    const navigate = useNavigate();

    useEffect(() => {
        const fetchStats = async () => {
            try {
                const token = localStorage.getItem('access_token');
                const res = await axios.get('http://127.0.0.1:8000/api/diagnose/stats', {
                    headers: { 'Authorization': `Bearer ${token}` }
                });
                setStats(res.data);
            } catch (err) {
                console.error("Failed to fetch statistics", err);
            } finally {
                setLoading(false);
            }
        };
        fetchStats();
    }, []);

    // Defensive optional chaining for empty arrays
    const totalDiagnoses = stats?.daily_trend?.reduce((sum, day) => sum + day.count, 0) || 0;

    return (
        <div className="min-h-screen bg-[#F8FAFC] p-6 md:p-12 font-sans text-slate-900">
            <div className="max-w-6xl mx-auto">

                {/* Top navigation */}
                <div className="flex justify-between items-center mb-10 border-b border-slate-100 pb-8">
                    <div>
                        <button onClick={() => navigate('/workspace')} className="flex items-center gap-2 text-slate-400 hover:text-green-600 font-bold text-sm mb-4 transition-colors group">
                            <ArrowLeft size={16} className="group-hover:-translate-x-1 transition-transform" />
                            Back to Workspace
                        </button>
                        <h1 className="text-4xl font-black text-slate-900 tracking-tight flex items-center gap-3">
                            <BarChart3 className="text-blue-500" size={36} />
                            Dashboard
                        </h1>
                    </div>
                </div>

                {loading ? (
                    <div className="flex justify-center items-center h-64 text-green-500">
                        <Activity className="animate-spin" size={48} />
                    </div>
                ) : (
                    <div className="grid grid-cols-1 lg:grid-cols-3 gap-8">

                        {/* 1. Key metric cards */}
                        <motion.div initial={{opacity:0,y:10}} animate={{opacity:1,y:0}} className="lg:col-span-3 grid grid-cols-1 md:grid-cols-2 gap-6 mb-2">
                            <div className="bg-white p-7 rounded-3xl border border-slate-100 shadow-sm flex items-center gap-5">
                                <div className="p-4 bg-green-50 text-green-600 rounded-2xl shadow-inner"><Activity size={28}/></div>
                                <div>
                                    <p className="text-[11px] font-black text-slate-400 uppercase tracking-widest">Total Diagnoses (Last 7 Days)</p>
                                    <p className="text-4xl font-black text-slate-950 tracking-tighter mt-1">{totalDiagnoses} <span className="text-sm text-slate-300">AI analyses</span></p>
                                </div>
                            </div>
                            <div className="bg-white p-7 rounded-3xl border border-slate-100 shadow-sm flex items-center gap-5">
                                <div className="p-4 bg-amber-50 text-amber-600 rounded-2xl shadow-inner"><Zap size={28}/></div>
                                <div>
                                    <p className="text-[11px] font-black text-slate-400 uppercase tracking-widest">Tracked Disease Types</p>
                                    <p className="text-4xl font-black text-slate-950 tracking-tighter mt-1">{stats?.top_diseases?.length || 0} <span className="text-sm text-slate-300">major diseases</span></p>
                                </div>
                            </div>
                        </motion.div>

                        {/* 2. Line chart */}
                        <motion.div initial={{opacity:0,y:10}} animate={{opacity:1,y:0}} transition={{delay:0.1}} className="lg:col-span-2 bg-white p-8 rounded-[2.5rem] shadow-sm border border-slate-100">
                            <div className="flex items-center gap-3 mb-8">
                                <Activity className="text-blue-500" size={20} />
                                <h2 className="text-xl font-black text-slate-800 tracking-tight">AgriIntel AI Activity Trend</h2>
                            </div>
                            <div className="h-72 w-full font-bold text-sm">
                                {(stats?.daily_trend?.length || 0) > 1 ? (
                                    <ResponsiveContainer width="100%" height="100%">
                                        <LineChart data={stats.daily_trend}>
                                            <CartesianGrid strokeDasharray="3 3" vertical={false} stroke="#f1f5f9" />
                                            <XAxis dataKey="date" axisLine={false} tickLine={false} tick={{fill: '#94a3b8', fontSize: 11}} dy={10} />
                                            <YAxis axisLine={false} tickLine={false} tick={{fill: '#94a3b8', fontSize: 11}} dx={-10} allowDecimals={false} />
                                            <Tooltip contentStyle={{ borderRadius: '1rem', border: 'none', padding: '12px', boxShadow: '0 10px 15px -3px rgb(0 0 0 / 0.1)' }} />
                                            <Line type="monotone" dataKey="count" stroke="#3b82f6" strokeWidth={4} dot={{ r: 5, fill: '#3b82f6', strokeWidth: 3, stroke: '#fff' }} activeDot={{ r: 7 }} name="Diagnosis Count" />
                                        </LineChart>
                                    </ResponsiveContainer>
                                ) : (
                                    <div className="h-full flex flex-col items-center justify-center text-slate-300 gap-3 border-2 border-dashed border-slate-100 rounded-3xl bg-slate-50">
                                        <Info size={32}/><p>At least 2 days of data are required to draw the trend chart.</p>
                                    </div>
                                )}
                            </div>
                        </motion.div>

                        {/* 3. Pie chart */}
                        <motion.div initial={{opacity:0,y:10}} animate={{opacity:1,y:0}} transition={{delay:0.2}} className="bg-white p-8 rounded-[2.5rem] shadow-sm border border-slate-100 flex flex-col">
                            <div className="flex items-center gap-3 mb-8">
                                <PieIcon className="text-green-500" size={20} />
                                <h2 className="text-xl font-black text-slate-800 tracking-tight">Top 5 Disease Distribution</h2>
                            </div>
                            <div className="flex-1 w-full font-bold text-xs relative">
                                {(stats?.top_diseases?.length || 0) > 0 ? (
                                    <ResponsiveContainer width="100%" height="100%">
                                        <PieChart>
                                            <Pie
                                                data={stats.top_diseases} cx="50%" cy="45%"
                                                innerRadius={60} outerRadius={85} paddingAngle={5} dataKey="value"
                                            >
                                                {stats.top_diseases.map((entry, index) => (
                                                    <Cell key={`cell-${index}`} fill={COLORS[index % COLORS.length]} stroke="transparent" />
                                                ))}
                                            </Pie>
                                            <Tooltip contentStyle={{ borderRadius: '1rem', border: 'none', padding: '12px', boxShadow: '0 10px 15px -3px rgb(0 0 0 / 0.1)' }} />
                                            <Legend verticalAlign="bottom" height={36} iconType="circle" wrapperStyle={{ fontSize: '11px', color: '#64748b', paddingTop: '10px' }} />
                                        </PieChart>
                                    </ResponsiveContainer>
                                ) : (
                                    <div className="h-full flex items-center justify-center text-slate-300 rounded-3xl bg-slate-50">No disease statistics available</div>
                                )}
                            </div>
                        </motion.div>

                    </div>
                )}
            </div>
        </div>
    );
}
