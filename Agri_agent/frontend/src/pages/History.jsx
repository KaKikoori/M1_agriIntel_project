import React, { useEffect, useState } from 'react';
import axios from 'axios';
import { motion, AnimatePresence } from 'framer-motion';
import {
  Calendar, Leaf, X, CloudRain, Zap, Activity, Image as ImageIcon, ArrowLeft, Trash2,
  BarChart3, Database // Keep all required icons here
} from 'lucide-react';
import { useNavigate } from 'react-router-dom';

export default function History() {
    const [history, setHistory] = useState([]);
    const [loading, setLoading] = useState(true);
    const [selectedItem, setSelectedItem] = useState(null);
    const navigate = useNavigate();

    const fetchHistory = async () => {
        setLoading(true);
        try {
            const token = localStorage.getItem('access_token');
            const res = await axios.get('http://127.0.0.1:8000/api/diagnose/history', {
                headers: { 'Authorization': `Bearer ${token}` }
            });
            setHistory(res.data);
        } catch (err) {
            console.error("Failed to fetch history", err);
        } finally {
            setLoading(false);
        }
    };

    useEffect(() => {
        fetchHistory();
    }, []);

    const handleDelete = async (diagId) => {
        if (!window.confirm("Are you sure you want to permanently erase this plant protection record? Related images will also be deleted from the server. This action cannot be undone.")) {
            return;
        }
        try {
            const token = localStorage.getItem('access_token');
            await axios.delete(`http://127.0.0.1:8000/api/diagnose/${diagId}`, {
                headers: { 'Authorization': `Bearer ${token}` }
            });
            alert("Record erased successfully.");
            setHistory(history.filter(item => item.id !== diagId));
            if (selectedItem && selectedItem.id === diagId) setSelectedItem(null);
        } catch (err) {
            console.error("Delete failed", err);
            alert("Erase failed. Please try again later.");
        }
    };

    const formatDate = (dateStr) => {
        return new Date(dateStr).toLocaleDateString('zh-CN', {
            month: 'long', day: 'numeric', hour: '2-digit', minute: '2-digit'
        });
    };

    return (
        <div className="min-h-screen bg-[#F8FAFC] p-6 md:p-12 font-sans text-slate-900 overflow-hidden relative">
            <div className="max-w-6xl mx-auto space-y-8">

                {/* Top bar */}
                <div className="flex justify-between items-start mb-12 border-b border-slate-100 pb-8 relative z-10">
                    <div>
                        <button onClick={() => navigate('/workspace')} className="flex items-center gap-2 text-slate-400 hover:text-green-600 font-bold text-sm mb-4 group transition-colors">
                            <ArrowLeft size={16} className="group-hover:-translate-x-1 transition-transform" />
                            Back to Workspace
                        </button>
                        <h1 className="text-4xl font-black tracking-tight flex items-center gap-3">
                            <Database size={36} className="text-green-500"/>
                            AgriIntel Archive
                        </h1>
                        <p className="text-slate-400 font-bold text-xs mt-2 uppercase tracking-widest">
                            {history.length} SECURED RECORDS • AI POWERED
                        </p>
                    </div>
                    <button onClick={() => navigate('/dashboard')} className="flex items-center gap-2 bg-white text-blue-600 px-5 py-3 rounded-full text-sm font-black hover:bg-blue-50 transition-all border border-slate-100 shadow-sm">
                        <BarChart3 size={16} strokeWidth={3} />
                        Dashboard
                    </button>
                </div>

                {loading ? (
                    <div className="grid grid-cols-1 md:grid-cols-3 gap-6 animate-pulse">
                        {[1, 2, 3].map(i => <div key={i} className="h-64 bg-slate-100 rounded-[2.5rem]" />)}
                    </div>
                ) : history.length === 0 ? (
                    <div className="text-center py-32 bg-white rounded-[3rem] border-2 border-dashed border-slate-100">
                        <Leaf className="mx-auto text-slate-100 mb-4" size={48} />
                        <p className="text-slate-400 font-bold italic">The archive is empty...</p>
                    </div>
                ) : (
                    <div className="grid grid-cols-1 md:grid-cols-3 gap-6 relative z-10">
                        {history.map((item, index) => (
                            <motion.div
                                layoutId={`card-${item.id}`}
                                initial={{ opacity: 0, y: 10 }} animate={{ opacity: 1, y: 0 }} transition={{ delay: index * 0.03 }}
                                key={item.id}
                                className="group bg-white p-7 rounded-[2.5rem] border border-slate-100 hover:border-green-500/10 hover:shadow-2xl hover:shadow-green-500/5 transition-all cursor-pointer relative"
                                onClick={() => setSelectedItem(item)}
                            >
                                <div className="flex justify-between items-start mb-6">
                                    <div className="bg-green-50 text-green-600 p-3.5 rounded-2xl group-hover:bg-green-600 group-hover:text-white transition-colors shadow-inner">
                                        <Activity size={20} />
                                    </div>
                                    <div className="flex items-center gap-2">
                                        <div className="text-[10px] font-black text-slate-300 bg-slate-50 px-3 py-1.5 rounded-full">ID: {item.id}</div>
                                        <button
                                            onClick={(e) => {
                                                e.stopPropagation();
                                                handleDelete(item.id);
                                            }}
                                            className="p-1.5 text-slate-300 hover:text-red-500 hover:bg-red-50 rounded-lg transition-colors"
                                        >
                                            <Trash2 size={14} />
                                        </button>
                                    </div>
                                </div>

                                <h3 className="text-xl font-black text-slate-800 mb-1 leading-tight tracking-tight">{item.plant_species}</h3>
                                <p className="text-green-600 font-bold text-sm mb-6">{item.disease}</p>

                                <div className="space-y-3 pt-5 border-t border-slate-50 text-slate-400 text-[11px] font-bold">
                                    <div className="flex items-center gap-2"><Calendar size={14} /> {formatDate(item.created_at)}</div>
                                    <div className="flex items-center gap-2"><ImageIcon size={14} /> {item.image_urls?.length || 0} Images Captured</div>
                                </div>
                            </motion.div>
                        ))}
                    </div>
                )}
            </div>
        </div>
    );
}
