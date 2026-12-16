const isPlainObject = (value) =>
  Object.prototype.toString.call(value) === '[object Object]';

const safeTrim = (value) => (typeof value === 'string' ? value.trim() : '');

const parseMaybeJson = (value) => {
  if (typeof value !== 'string') {
    return value;
  }

  const trimmed = value.trim();
  if (!trimmed || !['[', '{'].includes(trimmed[0])) {
    return value;
  }

  try {
    return JSON.parse(trimmed);
  } catch {
    return value;
  }
};

export const hasDisplayValue = (value) => {
  const parsedValue = parseMaybeJson(value);

  if (typeof parsedValue === 'boolean' || typeof parsedValue === 'number') {
    return true;
  }

  if (typeof parsedValue === 'string') {
    return parsedValue.trim().length > 0;
  }

  if (Array.isArray(parsedValue)) {
    return parsedValue.some((item) => hasDisplayValue(item));
  }

  if (isPlainObject(parsedValue)) {
    return Object.values(parsedValue).some((item) => hasDisplayValue(item));
  }

  return false;
};

const getTextValue = (value) => {
  const parsedValue = parseMaybeJson(value);

  if (typeof parsedValue === 'string') {
    return parsedValue.trim();
  }

  if (typeof parsedValue === 'number') {
    return String(parsedValue);
  }

  return '';
};

const joinObjectValues = (value) => {
  if (!isPlainObject(value)) {
    return '';
  }

  if (hasDisplayValue(value.summary)) {
    return getTextValue(value.summary);
  }

  if (typeof value.used === 'boolean') {
    return value.used;
  }

  const values = Object.values(value)
    .flatMap((item) => {
      if (Array.isArray(item)) {
        return item.filter((entry) => hasDisplayValue(entry)).map((entry) => formatUnknownValue(entry));
      }
      return hasDisplayValue(item) ? [formatUnknownValue(item)] : [];
    })
    .filter(Boolean);

  return values.join(' · ');
};

const formatUnknownValue = (value) => {
  const parsedValue = parseMaybeJson(value);

  if (typeof parsedValue === 'boolean') {
    return parsedValue ? 'true' : 'false';
  }

  if (typeof parsedValue === 'string') {
    return parsedValue.trim();
  }

  if (typeof parsedValue === 'number') {
    return String(parsedValue);
  }

  if (Array.isArray(parsedValue)) {
    return parsedValue
      .filter((item) => hasDisplayValue(item))
      .map((item) => formatUnknownValue(item))
      .join(' · ');
  }

  if (isPlainObject(parsedValue)) {
    return joinObjectValues(parsedValue) || JSON.stringify(parsedValue, null, 2);
  }

  return '';
};

export const getLocalizedModeLabel = (mode, t) => {
  const normalizedMode = safeTrim(mode).toLowerCase();
  const modeLabelMap = {
    agent: t('report_mode_agent'),
    pipeline: t('report_mode_pipeline'),
    single_shot: t('report_mode_single_shot'),
  };

  return modeLabelMap[normalizedMode] || formatUnknownValue(mode);
};

export const formatWeatherContext = (value, t) => {
  const parsedValue = parseMaybeJson(value);

  if (typeof parsedValue === 'boolean') {
    return t(parsedValue ? 'common_yes' : 'common_no');
  }

  if (typeof parsedValue === 'string') {
    const normalizedValue = parsedValue.trim().toLowerCase();
    if (normalizedValue === 'true') {
      return t('common_yes');
    }
    if (normalizedValue === 'false') {
      return t('common_no');
    }
    return parsedValue.trim();
  }

  if (isPlainObject(parsedValue)) {
    const joinedValue = joinObjectValues(parsedValue);
    return typeof joinedValue === 'boolean'
      ? t(joinedValue ? 'common_yes' : 'common_no')
      : joinedValue;
  }

  if (Array.isArray(parsedValue)) {
    return parsedValue
      .filter((item) => hasDisplayValue(item))
      .map((item) => formatUnknownValue(item))
      .join('\n');
  }

  return formatUnknownValue(parsedValue);
};

export const normalizeExternalSources = (value, t) => {
  const parsedValue = parseMaybeJson(value);

  if (!hasDisplayValue(parsedValue)) {
    return [];
  }

  const normalizeItem = (item) => {
    if (!hasDisplayValue(item)) {
      return null;
    }

    if (typeof item === 'string') {
      return {
        title: item.trim(),
        url: '',
        source: '',
        snippet: '',
      };
    }

    if (isPlainObject(item)) {
      const title =
        getTextValue(item.title) ||
        getTextValue(item.name) ||
        getTextValue(item.label) ||
        getTextValue(item.snippet) ||
        getTextValue(item.summary) ||
        getTextValue(item.description);
      const url = getTextValue(item.url) || getTextValue(item.link);
      const source =
        getTextValue(item.source) ||
        getTextValue(item.provider) ||
        getTextValue(item.source_type);
      const snippet =
        getTextValue(item.snippet) ||
        getTextValue(item.summary) ||
        getTextValue(item.description);

      return {
        title: title || t('report_source_fallback'),
        url,
        source,
        snippet,
      };
    }

    return {
      title: formatUnknownValue(item) || t('report_source_fallback'),
      url: '',
      source: '',
      snippet: '',
    };
  };

  if (Array.isArray(parsedValue)) {
    return parsedValue.map(normalizeItem).filter(Boolean);
  }

  if (isPlainObject(parsedValue) && Array.isArray(parsedValue.results)) {
    return parsedValue.results.map(normalizeItem).filter(Boolean);
  }

  const singleItem = normalizeItem(parsedValue);
  return singleItem ? [singleItem] : [];
};

export const normalizeTraceItems = (value) => {
  const parsedValue = parseMaybeJson(value);

  if (!hasDisplayValue(parsedValue)) {
    return [];
  }

  if (Array.isArray(parsedValue)) {
    return parsedValue
      .flatMap((item) => normalizeTraceItems(item))
      .filter((item) => item.length > 0);
  }

  if (typeof parsedValue === 'string') {
    return parsedValue
      .split('\n')
      .map((item) => item.trim())
      .filter(Boolean);
  }

  if (isPlainObject(parsedValue)) {
    if (Array.isArray(parsedValue.steps)) {
      return normalizeTraceItems(parsedValue.steps);
    }
    if (hasDisplayValue(parsedValue.summary)) {
      return normalizeTraceItems(parsedValue.summary);
    }
    return [JSON.stringify(parsedValue, null, 2)];
  }

  return [String(parsedValue)];
};

const normalizeActionText = (result, t) => {
  const actionText = getTextValue(result.action);
  if (actionText) {
    return actionText;
  }

  if (Array.isArray(result.recommended_actions) && result.recommended_actions.length > 0) {
    return result.recommended_actions
      .filter((item) => hasDisplayValue(item))
      .map((item, index) => `${index + 1}. ${formatUnknownValue(item)}`)
      .join('\n');
  }

  return t('report_no_treatment');
};

export const getDiagnosisViewModel = (diagnosisResult, t) => {
  const result = diagnosisResult || {};
  const plantSpecies =
    getTextValue(result.plant_species) ||
    getTextValue(result.fallback_plant_name) ||
    t('report_unknown_value');
  const disease =
    getTextValue(result.disease) ||
    getTextValue(result.disease_name) ||
    t('report_unknown_value');
  const confidence = getTextValue(result.confidence) || t('report_not_available');
  const analysis = getTextValue(result.analysis) || t('report_no_analysis');
  const actionText = normalizeActionText(result, t);
  const modeLabel = getLocalizedModeLabel(result.mode_used, t);
  const weatherContext = formatWeatherContext(result.weather_context_used, t);
  const externalSources = normalizeExternalSources(result.external_sources_used, t);
  const groundingSummary = getTextValue(result.source_grounding_summary);
  const traceItems = normalizeTraceItems(result.tool_trace_summary);
  const uncertaintyNotes = getTextValue(result.uncertainty_notes);

  return {
    plantSpecies,
    disease,
    confidence,
    analysis,
    actionText,
    modeCode: safeTrim(result.mode_used).toLowerCase(),
    modeLabel,
    weatherContext,
    externalSources,
    groundingSummary,
    traceItems,
    uncertaintyNotes,
    hasEvidence:
      hasDisplayValue(result.mode_used) ||
      hasDisplayValue(result.weather_context_used) ||
      externalSources.length > 0 ||
      hasDisplayValue(result.source_grounding_summary) ||
      traceItems.length > 0 ||
      hasDisplayValue(result.uncertainty_notes),
  };
};

const escapeHtml = (value) =>
  String(value ?? '')
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;');

const formatTextBlock = (value) => escapeHtml(value).replace(/\n/g, '<br />');

const renderPdfBlock = (label, value) => `
  <div style="margin-bottom: 18px;">
    <div style="font-size: 12px; font-weight: 700; letter-spacing: 0.08em; text-transform: uppercase; color: #64748b; margin-bottom: 6px;">
      ${escapeHtml(label)}
    </div>
    <div style="font-size: 15px; font-weight: 600; line-height: 1.7; color: #1e293b; white-space: pre-wrap;">
      ${formatTextBlock(value)}
    </div>
  </div>
`;

const renderPdfSources = (sources, t) => {
  if (!sources.length) {
    return '';
  }

  const items = sources
    .map((source) => {
      const metaParts = [source.source, source.url].filter(Boolean);
      return `
        <li style="margin-bottom: 10px;">
          <div style="font-weight: 700; color: #0f172a;">${escapeHtml(source.title)}</div>
          ${
            source.snippet
              ? `<div style="margin-top: 4px; color: #475569; line-height: 1.6;">${formatTextBlock(source.snippet)}</div>`
              : ''
          }
          ${
            metaParts.length
              ? `<div style="margin-top: 4px; font-size: 12px; color: #64748b;">${escapeHtml(metaParts.join(' · '))}</div>`
              : ''
          }
        </li>
      `;
    })
    .join('');

  return `
    <div style="margin-bottom: 18px;">
      <div style="font-size: 12px; font-weight: 700; letter-spacing: 0.08em; text-transform: uppercase; color: #64748b; margin-bottom: 6px;">
        ${escapeHtml(t('report_external_sources_label'))}
      </div>
      <ul style="padding-left: 18px; margin: 0; color: #1e293b;">
        ${items}
      </ul>
    </div>
  `;
};

const renderPdfTrace = (traceItems, t) => {
  if (!traceItems.length) {
    return '';
  }

  const items = traceItems
    .map((item) => `<li style="margin-bottom: 8px;">${formatTextBlock(item)}</li>`)
    .join('');

  return `
    <div style="margin-bottom: 18px;">
      <div style="font-size: 12px; font-weight: 700; letter-spacing: 0.08em; text-transform: uppercase; color: #64748b; margin-bottom: 6px;">
        ${escapeHtml(t('report_tool_trace_label'))}
      </div>
      <ul style="padding-left: 18px; margin: 0; color: #1e293b; line-height: 1.6;">
        ${items}
      </ul>
    </div>
  `;
};

export const buildPdfHtml = (reportData, t) => {
  const evidenceSection = reportData.hasEvidence
    ? `
      <div style="margin-top: 28px; padding: 22px; border: 1px solid #dbeafe; border-radius: 24px; background: #f8fbff;">
        <div style="font-size: 20px; font-weight: 800; color: #0f172a; margin-bottom: 18px;">
          ${escapeHtml(t('report_evidence_title'))}
        </div>
        ${
          reportData.modeLabel
            ? renderPdfBlock(t('report_current_mode_label'), reportData.modeLabel)
            : ''
        }
        ${
          reportData.weatherContext
            ? renderPdfBlock(t('report_weather_context_label'), reportData.weatherContext)
            : ''
        }
        ${renderPdfSources(reportData.externalSources, t)}
        ${
          reportData.groundingSummary
            ? renderPdfBlock(t('report_grounding_summary_label'), reportData.groundingSummary)
            : ''
        }
        ${renderPdfTrace(reportData.traceItems, t)}
        ${
          reportData.uncertaintyNotes
            ? `
              <div style="padding: 14px 16px; border-radius: 16px; background: #fff7ed; border: 1px solid #fdba74; color: #9a3412;">
                <div style="font-size: 12px; font-weight: 700; letter-spacing: 0.08em; text-transform: uppercase; margin-bottom: 6px;">
                  ${escapeHtml(t('report_uncertainty_label'))}
                </div>
                <div style="line-height: 1.7;">${formatTextBlock(reportData.uncertaintyNotes)}</div>
              </div>
            `
            : ''
        }
      </div>
    `
    : '';

  return `
    <div style="padding: 30px; font-family: Arial, sans-serif; color: #0f172a; background: #ffffff;">
      <h2 style="margin: 0 0 22px; font-size: 28px; font-weight: 800;">${escapeHtml(t('pdf_report_title'))}</h2>
      <div style="padding: 22px; border: 1px solid #e2e8f0; border-radius: 24px; background: #f8fafc;">
        ${renderPdfBlock(t('report_species_label'), reportData.plantSpecies)}
        ${renderPdfBlock(t('report_disease_label'), reportData.disease)}
        ${renderPdfBlock(t('report_confidence_label'), reportData.confidence)}
        ${renderPdfBlock(t('report_analysis_label'), reportData.analysis)}
        ${renderPdfBlock(t('report_treatment_label'), reportData.actionText)}
      </div>
      ${evidenceSection}
    </div>
  `;
};
