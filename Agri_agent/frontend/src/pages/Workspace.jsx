import React, { useState } from 'react';
import axios from 'axios';
import { useNavigate } from 'react-router-dom';
import { useTranslation } from 'react-i18next';
import html2pdf from 'html2pdf.js';
import {
  LogOut,
  Database,
  Plus,
  MapPin,
  Navigation,
  FileText,
  UploadCloud,
  X,
  Activity,
  BarChart3,
  Languages,
} from 'lucide-react';

import DiagnosisEvidenceSection from '../components/DiagnosisEvidenceSection';
import { buildPdfHtml, getDiagnosisViewModel } from '../utils/diagnosisDisplay';

const ReportBlock = ({ label, value, className = '' }) => (
  <div className={className}>
    <p className="text-[11px] font-black uppercase tracking-[0.18em] text-slate-400 mb-2">
      {label}
    </p>
    <p className="text-sm font-bold leading-relaxed text-slate-700 whitespace-pre-wrap">
      {value}
    </p>
  </div>
);

const Workspace = () => {
  const { t, i18n } = useTranslation();
  const navigate = useNavigate();

  const [selectedFiles, setSelectedFiles] = useState([]);
  const [previewUrls, setPreviewUrls] = useState([]);
  const [plantName, setPlantName] = useState('');
  const [location, setLocation] = useState(null);
  const [locStatus, setLocStatus] = useState('');
  const [userNotes, setUserNotes] = useState('');
  const [isLoading, setIsLoading] = useState(false);
  const [diagnosisResult, setDiagnosisResult] = useState(null);

  const languages = [
    { code: 'zh', name: 'Chinese' },
    { code: 'en', name: 'English' },
    { code: 'fr', name: 'Français' },
  ];

  const reportData = diagnosisResult ? getDiagnosisViewModel(diagnosisResult, t) : null;

  const handleLanguageChange = (e) => {
    const newLang = e.target.value;
    if (newLang === i18n.language) {
      return;
    }

    if (diagnosisResult) {
      setDiagnosisResult(null);
    }

    i18n.changeLanguage(newLang);
    localStorage.setItem('lang', newLang);
  };

  const handleImageChange = (e) => {
    const files = Array.from(e.target.files);
    if (selectedFiles.length + files.length > 3) {
      alert(t('alert_max_photos'));
      return;
    }
    const newSelectedFiles = [...selectedFiles, ...files];
    setSelectedFiles(newSelectedFiles);
    const newUrls = files.map((file) => URL.createObjectURL(file));
    setPreviewUrls([...previewUrls, ...newUrls]);
    setDiagnosisResult(null);
  };

  const removeImage = (indexToRemove) => {
    setSelectedFiles(selectedFiles.filter((_, index) => index !== indexToRemove));
    setPreviewUrls(previewUrls.filter((_, index) => index !== indexToRemove));
    setDiagnosisResult(null);
  };

  const handleGetLocation = () => {
    setLocStatus('fetching');
    const fetchLocationByIP = async () => {
      try {
        const res = await axios.get('https://ipapi.co/json/');
        if (res.data && res.data.latitude && res.data.longitude) {
          setLocation({ lat: res.data.latitude, lng: res.data.longitude });
          setLocStatus('success');
        } else {
          throw new Error('IP error');
        }
      } catch {
        setLocStatus('error');
      }
    };

    if (!navigator.geolocation) {
      fetchLocationByIP();
      return;
    }

    navigator.geolocation.getCurrentPosition(
      (position) => {
        setLocation({
          lat: position.coords.latitude,
          lng: position.coords.longitude,
        });
        setLocStatus('success');
      },
      () => fetchLocationByIP(),
      { enableHighAccuracy: false, timeout: 8000, maximumAge: 300000 }
    );
  };

  const handleDiagnose = async () => {
    if (selectedFiles.length === 0) {
      alert(t('alert_need_photo'));
      return;
    }

    const token = localStorage.getItem('access_token');
    if (!token) {
      navigate('/auth');
      return;
    }

    setIsLoading(true);
    const formData = new FormData();
    selectedFiles.forEach((file) => formData.append('files', file));
    formData.append('notes', userNotes.trim());
    formData.append('lang', i18n.language);
    formData.append('plant_name', plantName.trim());

    if (location) {
      formData.append('lat', location.lat);
      formData.append('lng', location.lng);
    }

    try {
      const response = await axios.post('http://127.0.0.1:8000/api/diagnose/', formData, {
        headers: {
          Authorization: `Bearer ${token}`,
          'Content-Type': 'multipart/form-data',
        },
      });

      if (response.data?.rejected_as_non_plant) {
        setDiagnosisResult(null);
        alert(t('alert_not_plant'));
        return;
      }

      setDiagnosisResult({
        ...response.data,
        fallback_plant_name: plantName.trim(),
      });
    } catch (err) {
      if (err.response?.status === 401) {
        navigate('/auth');
      } else {
        alert(t('alert_diagnosis_failed'));
      }
    } finally {
      setIsLoading(false);
    }
  };

  const handleLogout = () => {
    localStorage.removeItem('access_token');
    navigate('/auth');
  };

  const exportPDF = () => {
    if (!reportData) {
      return;
    }

    const htmlString = buildPdfHtml(reportData, t);
    html2pdf()
      .set({
        margin: 10,
        filename: `${t('pdf_report_filename')}.pdf`,
      })
      .from(htmlString)
      .save();
  };

  return (
    <div className="min-h-screen bg-[#F8FAFC] p-6 md:p-12 font-sans">
      <div className="max-w-6xl mx-auto space-y-8">
        <header className="flex flex-col md:flex-row justify-between items-center gap-6">
          <div className="flex items-center gap-3">
            <div className="bg-green-600 p-2.5 rounded-2xl shadow-xl shadow-green-100 ring-4 ring-white">
              <Activity className="w-7 h-7 text-white" />
            </div>
            <h1 className="text-3xl font-black text-green-900 tracking-tighter italic">
              AgriIntel
            </h1>
          </div>

          <div className="flex items-center gap-2 bg-white p-2 rounded-full border border-slate-100 shadow-sm pr-4">
            <button
              onClick={() => navigate('/dashboard')}
              className="flex items-center gap-2 bg-blue-50 text-blue-600 px-4 py-2.5 rounded-full text-xs font-black"
            >
              <BarChart3 size={14} strokeWidth={3} /> {t('nav_dashboard')}
            </button>
            <button
              onClick={() => navigate('/history')}
              className="flex items-center gap-2 bg-green-50 text-green-600 px-4 py-2.5 rounded-full text-xs font-black"
            >
              <Database size={14} strokeWidth={3} /> {t('nav_history')}
            </button>
            <div className="w-px h-6 bg-slate-100 mx-1"></div>
            <div className="relative flex items-center gap-1.5 text-slate-500 pl-2">
              <Languages size={16} />
              <select
                value={i18n.language}
                onChange={handleLanguageChange}
                className="bg-transparent pr-1 py-1 text-sm font-bold outline-none cursor-pointer"
              >
                {languages.map((lang) => (
                  <option key={lang.code} value={lang.code}>
                    {lang.name}
                  </option>
                ))}
              </select>
            </div>
            <button
              onClick={handleLogout}
              className="p-2.5 text-slate-300 hover:text-red-500 bg-slate-50 rounded-full ml-1"
            >
              <LogOut size={16} />
            </button>
          </div>
        </header>

        <div className="grid grid-cols-1 lg:grid-cols-12 gap-8 items-start">
          <div className="lg:col-span-5 bg-white p-8 rounded-[3rem] shadow-sm border border-slate-100 flex flex-col gap-6">
            <h2 className="text-2xl font-black text-slate-800 flex items-center">
              <span className="bg-green-600 text-white w-9 h-9 rounded-2xl flex items-center justify-center mr-3 text-base shadow-lg rotate-3 font-mono">
                1
              </span>
              {t('step1_title')}
            </h2>

            <div className="flex flex-col gap-4 bg-slate-50 p-5 rounded-[2rem] border border-slate-100">
              <div>
                <label className="block text-[11px] font-black text-slate-400 uppercase tracking-widest mb-2 ml-1">
                  {t('plant_name_label')}
                </label>
                <div className="relative">
                  <Plus className="absolute left-4 top-1/2 -translate-y-1/2 text-slate-300 w-4 h-4" />
                  <input
                    type="text"
                    value={plantName}
                    onChange={(e) => setPlantName(e.target.value)}
                    placeholder={t('plant_name_placeholder')}
                    className="w-full pl-10 pr-4 py-3.5 rounded-2xl border border-slate-200 text-sm font-bold text-slate-700 outline-none focus:ring-4 focus:ring-green-500/10"
                  />
                </div>
              </div>

              <div>
                <label className="block text-[11px] font-black text-slate-400 uppercase tracking-widest mb-2 ml-1">
                  {t('location_label')}
                </label>
                <button
                  onClick={handleGetLocation}
                  className={`w-full py-3.5 rounded-2xl text-sm font-bold flex items-center justify-center gap-2 transition-all ${
                    locStatus === 'success'
                      ? 'bg-green-600 text-white'
                      : 'bg-white border text-slate-600'
                  }`}
                >
                  <MapPin size={16} />
                  {locStatus === 'success' ? t('location_success') : t('location_btn')}
                </button>
              </div>
            </div>

            <div>
              <label className="block text-[11px] font-black text-slate-400 uppercase tracking-widest mb-2 ml-1">
                {t('upload_label')} <span className="text-green-500">({selectedFiles.length}/3)</span>
              </label>
              <input
                id="multiInput"
                type="file"
                multiple
                accept="image/*"
                className="hidden"
                onChange={handleImageChange}
              />
              <div className="grid grid-cols-3 gap-3">
                {previewUrls.map((url, index) => (
                  <div
                    key={index}
                    className="relative aspect-square rounded-2xl overflow-hidden border-2 border-white ring-1 ring-slate-100 group"
                  >
                    <img src={url} className="w-full h-full object-cover" />
                    <button
                      onClick={() => removeImage(index)}
                      className="absolute top-1 right-1 bg-red-500 text-white w-6 h-6 rounded-full opacity-0 group-hover:opacity-100"
                    >
                      <X size={14} className="mx-auto" />
                    </button>
                  </div>
                ))}
                {selectedFiles.length < 3 && (
                  <label
                    htmlFor="multiInput"
                    className="aspect-square border-2 border-dashed border-slate-200 rounded-2xl flex flex-col items-center justify-center cursor-pointer text-slate-300 hover:text-green-500 hover:bg-green-50 group"
                  >
                    <UploadCloud size={24} className="mb-1 group-hover:scale-110 transition-transform" />
                    <span className="text-[10px] font-black uppercase">{t('upload_add')}</span>
                  </label>
                )}
              </div>
            </div>

            <div>
              <label className="block text-[11px] font-black text-slate-400 uppercase tracking-widest mb-2 ml-1">
                {t('notes_label')}
              </label>
              <textarea
                rows="3"
                value={userNotes}
                onChange={(e) => setUserNotes(e.target.value)}
                className="w-full p-4 bg-slate-50 border border-slate-100 rounded-[1.5rem] focus:ring-4 outline-none text-sm font-bold"
                placeholder={t('notes_placeholder')}
              ></textarea>
            </div>

            <button
              onClick={handleDiagnose}
              disabled={isLoading || selectedFiles.length === 0}
              className={`w-full py-5 rounded-[2.2rem] font-black text-white text-lg ${
                isLoading || selectedFiles.length === 0
                  ? 'bg-slate-200 cursor-not-allowed'
                  : 'bg-green-600'
              }`}
            >
              {isLoading ? t('btn_analyzing') : t('btn_diagnose')}
            </button>
          </div>

          <div className="lg:col-span-7 bg-white p-8 rounded-[3rem] shadow-sm border border-slate-100 flex flex-col min-h-[600px]">
            <div className="flex justify-between items-center mb-8">
              <h2 className="text-2xl font-black text-slate-800 flex items-center">
                <span className="bg-blue-600 text-white w-9 h-9 rounded-2xl flex justify-center mr-3 font-mono -rotate-3">
                  2
                </span>
                {t('step2_title')}
              </h2>
              {reportData && !isLoading && (
                <button
                  onClick={exportPDF}
                  className="flex items-center gap-2 bg-slate-900 text-white px-5 py-2.5 rounded-2xl text-[10px] font-black uppercase"
                >
                  <FileText size={14} /> {t('btn_export_pdf')}
                </button>
              )}
            </div>

            {isLoading ? (
              <div className="flex-1 flex flex-col items-center justify-center space-y-8 animate-in fade-in">
                <div className="relative w-32 h-32">
                  <div className="absolute inset-0 border-[10px] border-slate-50 rounded-full"></div>
                  <div className="absolute inset-0 border-[10px] border-green-500 rounded-full border-t-transparent animate-spin"></div>
                  <div className="absolute inset-6 bg-green-50 rounded-full flex items-center justify-center">
                    <Activity className="w-10 h-10 text-green-600 animate-pulse" />
                  </div>
                </div>
                <div className="text-center">
                  <p className="text-slate-800 font-black text-2xl uppercase">
                    {t('report_analyzing_status')}
                  </p>
                </div>
              </div>
            ) : reportData ? (
              <div className="flex-1 bg-slate-50/40 p-8 rounded-[2.5rem] border border-slate-100 overflow-y-auto space-y-6">
                <div className="bg-white/70 p-6 rounded-3xl border border-slate-100 shadow-sm space-y-6">
                  <div className="grid grid-cols-1 md:grid-cols-2 gap-6">
                    <ReportBlock label={t('report_species_label')} value={reportData.plantSpecies} />
                    <ReportBlock label={t('report_confidence_label')} value={reportData.confidence} />
                  </div>

                  <ReportBlock label={t('report_disease_label')} value={reportData.disease} />
                  <ReportBlock label={t('report_analysis_label')} value={reportData.analysis} />
                  <ReportBlock label={t('report_treatment_label')} value={reportData.actionText} />
                </div>

                <DiagnosisEvidenceSection diagnosis={diagnosisResult} />
              </div>
            ) : (
              <div className="flex-1 flex flex-col items-center justify-center text-slate-200 space-y-6 grayscale opacity-25">
                <div className="w-28 h-28 bg-slate-100 rounded-[2.5rem] flex justify-center items-center">
                  <Navigation className="w-12 h-12 rotate-45" />
                </div>
                <p className="font-black text-[11px] uppercase tracking-[0.4em] text-slate-400">
                  {t('waiting_text')}
                </p>
              </div>
            )}
          </div>
        </div>
      </div>
    </div>
  );
};

export default Workspace;
