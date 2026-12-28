import { useState, useEffect } from 'react';
import { papersApi } from '../api/papers';
import type { LanguageReport } from '../types';

export function usePaperLanguageReport(paperId: number | null) {
  const [languageReport, setLanguageReport] = useState<LanguageReport | null>(null);
  const [outputLanguage, setOutputLanguage] = useState<string>('en');
  const [isLoadingLanguage, setIsLoadingLanguage] = useState<boolean>(false);

  useEffect(() => {
    if (!paperId) return;
    let cancelled = false;
    setIsLoadingLanguage(true);
    papersApi
      .getPaperLanguageReport(paperId)
      .then((res) => {
        if (cancelled) return;
        setLanguageReport(res.language_report || null);
        setOutputLanguage(
          res.output_language || res.language_report?.default_language || 'en'
        );
      })
      .catch(() => {
        if (!cancelled) {
          setLanguageReport(null);
          setOutputLanguage('en');
        }
      })
      .finally(() => {
        if (!cancelled) setIsLoadingLanguage(false);
      });
    return () => {
      cancelled = true;
    };
  }, [paperId]);

  return {
    languageReport,
    outputLanguage,
    setOutputLanguage,
    isLoadingLanguage,
  };
}
