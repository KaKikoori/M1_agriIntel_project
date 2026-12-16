import React from 'react';
import { useTranslation } from 'react-i18next';

import {
  getDiagnosisViewModel,
  hasDisplayValue,
} from '../utils/diagnosisDisplay';

const getModeBadgeClasses = (modeCode) => {
  const badgeMap = {
    agent: 'bg-emerald-50 text-emerald-700 border-emerald-200',
    pipeline: 'bg-blue-50 text-blue-700 border-blue-200',
    single_shot: 'bg-amber-50 text-amber-700 border-amber-200',
  };

  return badgeMap[modeCode] || 'bg-slate-50 text-slate-700 border-slate-200';
};

const EvidenceBlock = ({ label, children }) => (
  <div className="space-y-2">
    <p className="text-[11px] font-black uppercase tracking-[0.18em] text-slate-400">
      {label}
    </p>
    {children}
  </div>
);

const DiagnosisEvidenceSection = ({ diagnosis }) => {
  const { t } = useTranslation();
  const reportData = getDiagnosisViewModel(diagnosis, t);

  if (!reportData.hasEvidence) {
    return null;
  }

  return (
    <div className="bg-white/70 p-6 rounded-3xl border border-blue-100 shadow-sm space-y-5">
      <div className="flex flex-col gap-2 sm:flex-row sm:items-center sm:justify-between">
        <h3 className="text-lg font-black text-slate-800">{t('report_evidence_title')}</h3>
        {reportData.modeLabel ? (
          <span
            className={`inline-flex w-fit items-center rounded-full border px-3 py-1 text-[11px] font-black uppercase tracking-[0.16em] ${getModeBadgeClasses(reportData.modeCode)}`}
          >
            {reportData.modeLabel}
          </span>
        ) : null}
      </div>

      <div className="space-y-5">
        {reportData.modeLabel ? (
          <EvidenceBlock label={t('report_current_mode_label')}>
            <p className="text-sm font-bold text-slate-700">{reportData.modeLabel}</p>
          </EvidenceBlock>
        ) : null}

        {hasDisplayValue(reportData.weatherContext) ? (
          <EvidenceBlock label={t('report_weather_context_label')}>
            <p className="text-sm font-bold text-slate-700 whitespace-pre-wrap">
              {reportData.weatherContext}
            </p>
          </EvidenceBlock>
        ) : null}

        {reportData.externalSources.length > 0 ? (
          <EvidenceBlock label={t('report_external_sources_label')}>
            <div className="space-y-3">
              {reportData.externalSources.map((source, index) => (
                <div
                  key={`${source.title}-${source.url || index}`}
                  className="rounded-2xl border border-slate-100 bg-slate-50 px-4 py-3"
                >
                  <p className="text-sm font-black text-slate-800">{source.title}</p>
                  {source.snippet ? (
                    <p className="mt-1 text-sm font-medium leading-relaxed text-slate-600 whitespace-pre-wrap">
                      {source.snippet}
                    </p>
                  ) : null}
                  {(source.source || source.url) ? (
                    <div className="mt-2 flex flex-wrap gap-x-3 gap-y-1 text-xs font-bold text-slate-400">
                      {source.source ? <span>{source.source}</span> : null}
                      {source.url ? (
                        <a
                          href={source.url}
                          target="_blank"
                          rel="noreferrer"
                          className="break-all text-blue-600 hover:text-blue-700"
                        >
                          {source.url}
                        </a>
                      ) : null}
                    </div>
                  ) : null}
                </div>
              ))}
            </div>
          </EvidenceBlock>
        ) : null}

        {hasDisplayValue(reportData.groundingSummary) ? (
          <EvidenceBlock label={t('report_grounding_summary_label')}>
            <p className="text-sm font-bold leading-relaxed text-slate-700 whitespace-pre-wrap">
              {reportData.groundingSummary}
            </p>
          </EvidenceBlock>
        ) : null}

        {reportData.traceItems.length > 0 ? (
          <EvidenceBlock label={t('report_tool_trace_label')}>
            {reportData.traceItems.length > 1 ? (
              <ul className="space-y-2 pl-5 text-sm font-bold leading-relaxed text-slate-700 list-disc">
                {reportData.traceItems.map((item, index) => (
                  <li key={`${item}-${index}`} className="whitespace-pre-wrap">
                    {item}
                  </li>
                ))}
              </ul>
            ) : (
              <p className="text-sm font-bold leading-relaxed text-slate-700 whitespace-pre-wrap">
                {reportData.traceItems[0]}
              </p>
            )}
          </EvidenceBlock>
        ) : null}

        {hasDisplayValue(reportData.uncertaintyNotes) ? (
          <div className="rounded-2xl border border-orange-200 bg-orange-50 px-4 py-4">
            <p className="text-[11px] font-black uppercase tracking-[0.18em] text-orange-500">
              {t('report_uncertainty_label')}
            </p>
            <p className="mt-2 text-sm font-bold leading-relaxed text-orange-900 whitespace-pre-wrap">
              {reportData.uncertaintyNotes}
            </p>
          </div>
        ) : null}
      </div>
    </div>
  );
};

export default DiagnosisEvidenceSection;
