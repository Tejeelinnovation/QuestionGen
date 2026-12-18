import { useCallback, useEffect, useMemo, useState } from 'react';
import { formatFriendlyApiError, pyqApi, type PastPaperDocument, type PyqAnalysisReport, type PyqSummaryNote } from '../../api/pyq';
import { classesApi } from '../../api/classes';
import { useAuth } from '../../auth/AuthContext';
import { useToast } from '../../context/ToastContext';

export function usePyqWorkspace() {
  const { user, hasCapability } = useAuth();
  const toast = useToast();

  const isSuperAdmin = hasCapability('CREATE_SCHOOL');
  const canManage = isSuperAdmin || (Boolean(user?.school_pyq_analysis_enabled) && hasCapability('MANAGE_PYQ_PAPERS'));
  const canView =
    isSuperAdmin ||
    (Boolean(user?.school_pyq_analysis_enabled) &&
      (hasCapability('VIEW_PYQ_INSIGHTS') || hasCapability('MANAGE_PYQ_PAPERS')));

  const [papers, setPapers] = useState<PastPaperDocument[]>([]);
  const [reports, setReports] = useState<PyqAnalysisReport[]>([]);
  const [instituteStandards, setInstituteStandards] = useState<string[] | undefined>(undefined);
  const [selectedReport, setSelectedReport] = useState<PyqAnalysisReport | null>(null);

  const [isLoading, setIsLoading] = useState(true);
  const [isLoadingReport, setIsLoadingReport] = useState(false);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);

  // Filters
  const [boardFilter, setBoardFilter] = useState<string>('ALL');
  const [standardFilter, setStandardFilter] = useState<string>('ALL');
  const [subjectSearch, setSubjectSearch] = useState<string>('');
  const [paperScopeFilter, setPaperScopeFilter] = useState<'all' | 'mine' | 'global' | 'school'>(
    () => (isSuperAdmin ? 'all' : 'mine')
  );

  const loadWorkspace = useCallback(async () => {
    if (!canView) {
      setIsLoading(false);
      return;
    }
    setIsLoading(true);
    setErrorMessage(null);
    try {
      const [papersData, reportsData, classesData] = await Promise.all([
        canManage ? pyqApi.getPapers() : Promise.resolve([] as PastPaperDocument[]),
        pyqApi.getReports(),
        canManage && !isSuperAdmin ? classesApi.getClasses().catch(() => null) : Promise.resolve(null),
      ]);
      setPapers(papersData);
      setReports(reportsData);
      if (Array.isArray(classesData)) {
        const levels = new Set<string>();
        classesData.forEach((c) => {
          if (c.academic_level) levels.add(c.academic_level);
          if (c.program) levels.add(c.program);
          if (c.standard !== null && c.standard !== undefined) levels.add(`Class ${c.standard}`);
        });
        setInstituteStandards(Array.from(levels).sort());
      } else {
        setInstituteStandards(undefined);
      }
      if (reportsData.length > 0) {
        setSelectedReport((prev) => {
          const keepId = prev?.id;
          const targetId = keepId && reportsData.some((r) => r.id === keepId) ? keepId : reportsData[0].id;
          // Fetch full report detail
          setIsLoadingReport(true);
          pyqApi
            .getReportDetail(targetId)
            .then((full) => setSelectedReport(full))
            .catch(() => {})
            .finally(() => setIsLoadingReport(false));
          return prev;
        });
      } else {
        setSelectedReport(null);
      }
    } catch (err: any) {
      setErrorMessage(err.response?.data?.detail || 'Failed to load PYQ workspace.');
    } finally {
      setIsLoading(false);
    }
  }, [canView, canManage, isSuperAdmin]);

  useEffect(() => {
    loadWorkspace();
  }, [loadWorkspace]);

  const selectReport = async (reportId: number) => {
    setIsLoadingReport(true);
    try {
      const detail = await pyqApi.getReportDetail(reportId);
      setSelectedReport(detail);
    } catch (err: any) {
      toast.error(err.response?.data?.detail || 'Failed to load report details.');
    } finally {
      setIsLoadingReport(false);
    }
  };

  const filteredReports = useMemo(() => {
    return reports.filter((r) => {
      if (boardFilter !== 'ALL' && r.board.toLowerCase() !== boardFilter.toLowerCase()) return false;
      const rLevel = r.academic_level_display || r.academic_level || (r.standard ? `Class ${r.standard}` : 'General');
      if (standardFilter !== 'ALL' && rLevel.toLowerCase() !== standardFilter.toLowerCase()) return false;
      if (subjectSearch.trim()) {
        const q = subjectSearch.toLowerCase();
        if (!r.subject.toLowerCase().includes(q) && !r.title.toLowerCase().includes(q)) return false;
      }
      return true;
    });
  }, [reports, boardFilter, standardFilter, subjectSearch]);

  const myUploadedCount = useMemo(
    () => papers.filter((p) => Boolean(user?.id) && p.uploaded_by === user?.id).length,
    [papers, user?.id]
  );

  const filteredPapers = useMemo(() => {
    return papers.filter((p) => {
      if (paperScopeFilter === 'mine' && (!user?.id || p.uploaded_by !== user.id)) return false;
      if (paperScopeFilter === 'global' && !p.is_global) return false;
      if (paperScopeFilter === 'school' && p.is_global) return false;
      if (boardFilter !== 'ALL' && p.board.toLowerCase() !== boardFilter.toLowerCase()) return false;
      const pLevel = p.academic_level_display || p.academic_level || (p.standard ? `Class ${p.standard}` : 'General');
      if (standardFilter !== 'ALL' && pLevel.toLowerCase() !== standardFilter.toLowerCase()) return false;
      if (subjectSearch.trim()) {
        const q = subjectSearch.toLowerCase();
        if (!p.subject.toLowerCase().includes(q) && !p.title.toLowerCase().includes(q)) return false;
      }
      return true;
    });
  }, [papers, paperScopeFilter, boardFilter, standardFilter, subjectSearch, user?.id]);

  const distinctBoards = useMemo(() => {
    const s = new Set<string>();
    papers.forEach((p) => s.add(p.board));
    reports.forEach((r) => s.add(r.board));
    return Array.from(s).sort();
  }, [papers, reports]);

  const distinctStandards = useMemo(() => {
    const s = new Set<string>();
    papers.forEach((p) => {
      const lbl = p.academic_level_display || p.academic_level || (p.standard ? `Class ${p.standard}` : '');
      if (lbl) s.add(lbl);
    });
    reports.forEach((r) => {
      const lbl = r.academic_level_display || r.academic_level || (r.standard ? `Class ${r.standard}` : '');
      if (lbl) s.add(lbl);
    });
    return Array.from(s).sort();
  }, [papers, reports]);

  const distinctSubjects = useMemo(() => {
    const s = new Set<string>();
    papers.forEach((p) => { if (p.subject?.trim()) s.add(p.subject.trim()); });
    reports.forEach((r) => { if (r.subject?.trim()) s.add(r.subject.trim()); });
    return Array.from(s).sort();
  }, [papers, reports]);

  const distinctMediums = useMemo(() => {
    const s = new Set<string>();
    papers.forEach((p) => { if (p.medium?.trim()) s.add(p.medium.trim()); });
    reports.forEach((r) => { if (r.medium?.trim()) s.add(r.medium.trim()); });
    return Array.from(s).sort();
  }, [papers, reports]);

  const toggleReportStatus = async (report: PyqAnalysisReport) => {
    const nextStatus = report.status === 'PUBLISHED' ? 'DRAFT' : 'PUBLISHED';
    try {
      const updated = await pyqApi.updateReport(report.id, { status: nextStatus });
      setSelectedReport(updated);
      setReports((prev) => prev.map((r) => (r.id === updated.id ? updated : r)));
      toast.success(
        nextStatus === 'PUBLISHED'
          ? 'Summary notes published to enabled students.'
          : 'Summary notes moved to Draft (hidden from students).'
      );
    } catch (err: any) {
      toast.error(formatFriendlyApiError(err, 'Failed to update report status.'));
    }
  };

  const updateSummaryNote = async (report: PyqAnalysisReport, noteIndex: number, updatedNote: PyqSummaryNote) => {
    const currentNotes = [...(report.summary_notes_json || [])];
    currentNotes[noteIndex] = updatedNote;
    try {
      const updated = await pyqApi.updateReport(report.id, { summary_notes_json: currentNotes });
      setSelectedReport(updated);
      setReports((prev) => prev.map((r) => (r.id === updated.id ? updated : r)));
      toast.success(`Updated summary notes for "${updatedNote.topic_name}".`);
    } catch (err: any) {
      toast.error(err.response?.data?.detail || 'Failed to save edited summary note.');
      throw err;
    }
  };

  const deletePaper = async (paperId: number) => {
    try {
      await pyqApi.deletePaper(paperId);
      setPapers((prev) => prev.filter((p) => p.id !== paperId));
      toast.success('Past paper removed from stock.');
    } catch (err: any) {
      toast.error(err.response?.data?.detail || 'Could not delete paper.');
    }
  };

  const deleteReport = async (reportId: number) => {
    try {
      await pyqApi.deleteReport(reportId);
      const remaining = reports.filter((r) => r.id !== reportId);
      setReports(remaining);
      if (selectedReport?.id === reportId) {
        if (remaining.length > 0) {
          selectReport(remaining[0].id);
        } else {
          setSelectedReport(null);
        }
      }
      toast.success('PYQ report deleted.');
    } catch (err: any) {
      toast.error(err.response?.data?.detail || 'Could not delete report.');
    }
  };

  const downloadDocx = async (report: PyqAnalysisReport) => {
    try {
      await pyqApi.downloadReportDocx(report.id, report.title);
      toast.success('Summary notes Word (.docx) downloaded.');
    } catch (err: any) {
      toast.error(err.response?.data?.detail || 'Failed to export Word document.');
    }
  };

  return {
    user,
    isSuperAdmin,
    canManage,
    canView,
    papers,
    reports,
    filteredPapers,
    myUploadedCount,
    filteredReports,
    selectedReport,
    isLoading,
    isLoadingReport,
    errorMessage,
    boardFilter,
    setBoardFilter,
    standardFilter,
    setStandardFilter,
    subjectSearch,
    setSubjectSearch,
    paperScopeFilter,
    setPaperScopeFilter,
    distinctBoards,
    distinctStandards,
    distinctSubjects,
    distinctMediums,
    instituteStandards,
    loadWorkspace,
    selectReport,
    toggleReportStatus,
    updateSummaryNote,
    deletePaper,
    deleteReport,
    downloadDocx,
  };
}
