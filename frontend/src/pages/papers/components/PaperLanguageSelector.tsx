import React from 'react';
import { Globe, AlertTriangle, Info } from 'lucide-react';
import { CustomSelect } from '../../../components/ui/custom-select';
import type { LanguageReport } from '../../../types';
import { useBreakpoint } from '../../../hooks/useBreakpoint';

interface PaperLanguageSelectorProps {
  report: LanguageReport | null;
  selectedLanguage: string;
  onChangeLanguage: (code: string) => void;
  loading?: boolean;
  disabled?: boolean;
}

const REASON_LABEL: Record<string, string> = {
  most_content: 'Most content',
  detected: 'Detected in source',
  possible_match: 'Possible match',
  always_available: 'Always available',
};

export const PaperLanguageSelector: React.FC<PaperLanguageSelectorProps> = ({
  report,
  selectedLanguage,
  onChangeLanguage,
  loading = false,
  disabled = false,
}) => {
  const breakpoint = useBreakpoint();

  const selectable = report?.selectable_options?.length
    ? report.selectable_options
    : [
        {
          code: 'en',
          label: 'English',
          native_label: 'English',
          percent: 100,
          reason: 'always_available',
          rtl: false,
        },
      ];

  const selectOptions = selectable.map((opt) => {
    const pctPart = opt.percent > 0 ? ` — ${opt.percent}%` : '';
    const nativePart =
      opt.native_label && opt.native_label !== opt.label ? ` (${opt.native_label})` : '';
    const badge = REASON_LABEL[opt.reason] ? ` · ${REASON_LABEL[opt.reason]}` : '';
    return {
      value: opt.code,
      label: `${opt.label}${nativePart}${pctPart}${badge}`,
    };
  });

  const activeOpt = selectable.find((o) => o.code === selectedLanguage) || selectable[0];
  const isEnglishOnly = activeOpt.code === 'en';

  const threshold = report?.translation_threshold ?? 25;
  const matchingPct = (report?.breakdown || [])
    .filter((b) => b.code === activeOpt.code)
    .reduce((sum, b) => sum + Number(b.percent || 0), 0);
  const nonSelectedPct = report
    ? Math.max(0, Math.round((100 - matchingPct) * 10) / 10)
    : 0;
  const isTranslationHeavy = Boolean(report && report.total_letters_analyzed > 0 && nonSelectedPct >= threshold);
  const hasAmbiguity = Boolean(report && report.ambiguous_groups && report.ambiguous_groups.length > 0);

  return (
    <div
      className={`bg-surface border border-border rounded-card shadow-card space-y-3.5 ${
        breakpoint === 'mobile' ? 'p-4' : 'p-6'
      }`}
    >
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2 border-b border-border/80 pb-3">
        <div className="space-y-0.5">
          <div className="flex items-center gap-2">
            <Globe className="w-4 h-4 text-forest shrink-0" />
            <h2 className="font-heading font-bold text-sm sm:text-base text-ink">
              Question Paper Language
            </h2>
          </div>
          <p className="text-[11px] sm:text-xs text-ink/60">
            Defaulted to the highest detected content. All source content is included &amp; translated cleanly.
          </p>
        </div>

        {!loading && activeOpt && (
          <span className="pill pill-forest text-[10px] font-semibold self-start sm:self-auto shrink-0">
            {isEnglishOnly ? 'English Only' : `Bilingual: ${activeOpt.label} + English`}
          </span>
        )}
      </div>

      {/* Dropdown */}
      <div className="space-y-1.5">
        <label className="block text-[11px] font-mono uppercase tracking-wider text-ink/60 font-semibold">
          Primary Language
        </label>
        {loading ? (
          <div className="h-10 rounded-card bg-bg border border-border animate-pulse" />
        ) : (
          <CustomSelect
            value={activeOpt.code}
            onChange={(val) => onChangeLanguage(val)}
            options={selectOptions}
            placeholder="Select paper language..."
            disabled={disabled}
            className="w-full"
          />
        )}
      </div>

      {/* Ambiguity note when shared script (e.g. Devanagari / Arabic) needs teacher confirmation */}
      {!loading && hasAmbiguity && (
        <div className="flex items-start gap-2 rounded-card border border-amber-500/30 bg-amber-500/10 p-3 text-xs text-amber-800">
          <AlertTriangle className="w-4 h-4 shrink-0 mt-0.5" />
          <span>{report!.ambiguous_groups[0].reason}</span>
        </div>
      )}

      {/* Explicit translation time warning when teacher picks a minority language or source is heavily mixed */}
      {!loading && isTranslationHeavy && (
        <div className="flex items-start gap-2 rounded-card border border-ember/35 bg-ember/10 p-3 text-xs text-ember">
          <AlertTriangle className="w-4 h-4 shrink-0 mt-0.5" />
          <span>
            <strong>Extra generation time:</strong> About <strong>{nonSelectedPct}%</strong> of your source content is in another language. Translating all of it into{' '}
            <strong>{activeOpt.label}</strong> ensures nothing is skipped, and will add extra processing time.
          </span>
        </div>
      )}

      {/* Output format preview note */}
      <div className="flex items-start gap-2 rounded-card border border-border/70 bg-bg/60 p-3 text-[11px] text-ink/75">
        <Info className="w-3.5 h-3.5 text-forest shrink-0 mt-0.5" />
        <span>
          {isEnglishOnly
            ? 'Every question, option, and model solution will be generated in English only.'
            : `Every question, option, and model solution will appear strictly in ${activeOpt.label}${activeOpt.rtl ? ' (RTL)' : ''} first, followed cleanly by English — zero mixing with other languages. Headers & section instructions will also be bilingual.`}
        </span>
      </div>
    </div>
  );
};
