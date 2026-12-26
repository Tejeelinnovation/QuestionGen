import React, { useEffect, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { Shuffle, Send, Loader2 } from 'lucide-react';
import { batchRosterApi } from '../../../api/batchRoster';
import { classesApi } from '../../../api/classes';
import { CustomSelect } from '../../../components/ui/custom-select';
import { useToast } from '../../../context/ToastContext';
import type { PaperVersionSummary } from '../../../types';

interface RandomVersionsPanelProps {
  paperId: number;
  versions: PaperVersionSummary[];
  onVersionsCreated?: () => void;
}

export const RandomVersionsPanel: React.FC<RandomVersionsPanelProps> = ({
  paperId,
  versions,
  onVersionsCreated,
}) => {
  const navigate = useNavigate();
  const toast = useToast();
  const [classes, setClasses] = useState<Array<{ id: number; name: string }>>([]);
  const [classId, setClassId] = useState<string>('');
  const [count, setCount] = useState<number>(4);
  const [method, setMethod] = useState<'shuffle' | 'paraphrased'>('shuffle');
  const [shuffleOptions, setShuffleOptions] = useState<boolean>(true);
  const [isBusy, setIsBusy] = useState<boolean>(false);

  const untieredFinalized = versions.filter((v) => !v.proficiency_tier && v.status === 'FINALIZED');
  const sourceVersion = untieredFinalized[0] || versions[0];

  useEffect(() => {
    classesApi
      .getClasses()
      .then((list: any[]) => {
        const mapped = (list || []).map((c) => ({ id: c.id, name: c.name || `Std ${c.standard}-${c.section}` }));
        setClasses(mapped);
        if (mapped.length > 0 && !classId) setClassId(String(mapped[0].id));
      })
      .catch(() => {});
  }, []);

  if (!sourceVersion) return null;

  const handleGenerateAndDeliver = async () => {
    if (!classId) {
      toast.warning('Please select a class first.');
      return;
    }
    setIsBusy(true);
    try {
      const created = await batchRosterApi.createRandomVersions(paperId, {
        source_version_id: sourceVersion.id,
        count,
        method,
        shuffle_options: shuffleOptions,
        auto_finalize: true,
      });
      const vIds = created.versions.map((v) => v.id);
      const delivered = await batchRosterApi.deliverRandomVersions(paperId, {
        class_section_id: Number(classId),
        version_ids: vIds,
        mode: 'ONLINE',
      });
      if (created.paraphrase_fallback) {
        toast.warning(
          `AI paraphrasing unavailable — distributed ${delivered.version_count} shuffled versions instead to ${delivered.total_students_assigned} students.`
        );
      } else {
        toast.success(
          `Distributed ${delivered.version_count} ${created.method === 'paraphrased' ? 'paraphrased' : 'shuffled'} versions to ${delivered.total_students_assigned} students.`
        );
      }
      onVersionsCreated?.();
      navigate(`/deliveries/batch/${delivered.batch_id}/results`);
    } catch (err: any) {
      toast.error(err?.response?.data?.detail || 'Failed to create or assign random versions.');
    } finally {
      setIsBusy(false);
    }
  };

  return (
    <div className="bg-surface border border-border rounded-card p-5 shadow-card space-y-4">
      <div className="flex items-start gap-3">
        <div className="w-9 h-9 rounded-full bg-forest/10 flex items-center justify-center shrink-0">
          <Shuffle className="w-4 h-4 text-forest" />
        </div>
        <div className="space-y-0.5">
          <h3 className="font-heading font-bold text-sm text-ink">
            Random Versions Dispatch
          </h3>
          <p className="text-[11px] text-ink/60">
            Shuffle into multiple sets (0 extra AI calls) and assign evenly at random to the whole class.
          </p>
        </div>
      </div>

      <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
        <div className="space-y-1">
          <label className="text-[10px] font-mono uppercase text-ink/55">Number of Versions</label>
          <div className="flex items-center gap-1.5">
            {[2, 4, 6, 8].map((n) => (
              <button
                key={n}
                type="button"
                onClick={() => setCount(n)}
                className={`px-2.5 py-1.5 rounded-pill text-xs font-heading font-bold border cursor-pointer ${
                  count === n ? 'bg-forest text-white border-forest' : 'bg-bg text-ink border-border'
                }`}
              >
                {n}
              </button>
            ))}
            <input
              type="number"
              min={1}
              max={26}
              value={count}
              onChange={(e) => setCount(Math.max(1, Math.min(26, Number(e.target.value) || 1)))}
              className="w-14 px-2 py-1 rounded-pill border border-border bg-bg text-xs font-mono text-center"
            />
          </div>
        </div>

        <div className="space-y-1">
          <label className="text-[10px] font-mono uppercase text-ink/55">Assign To Class</label>
          <CustomSelect
            value={classId}
            onChange={setClassId}
            searchable={false}
            placeholder="Select class"
            options={classes.map((c) => ({ value: String(c.id), label: c.name }))}
          />
        </div>
      </div>

      <div className="space-y-1.5">
        <label className="text-[10px] font-mono uppercase text-ink/55">Version Style</label>
        <div className="inline-flex rounded-pill bg-bg p-1 border border-border w-full">
          <button
            type="button"
            onClick={() => setMethod('shuffle')}
            className={`flex-1 py-1.5 rounded-pill text-[11px] font-heading font-semibold cursor-pointer ${
              method === 'shuffle' ? 'bg-forest text-white' : 'text-ink/70 hover:text-ink'
            }`}
          >
            Shuffle Order (Instant)
          </button>
          <button
            type="button"
            onClick={() => setMethod('paraphrased')}
            className={`flex-1 py-1.5 rounded-pill text-[11px] font-heading font-semibold cursor-pointer ${
              method === 'paraphrased' ? 'bg-forest text-white' : 'text-ink/70 hover:text-ink'
            }`}
          >
            Paraphrased Sets (AI)
          </button>
        </div>
      </div>

      <label className="flex items-center gap-2 text-xs text-ink/80 cursor-pointer">
        <input
          type="checkbox"
          checked={shuffleOptions}
          onChange={(e) => setShuffleOptions(e.target.checked)}
          className="accent-forest"
        />
        <span>Also shuffle MCQ option order (answers remapped safely)</span>
      </label>

      <button
        type="button"
        disabled={isBusy || !classId}
        onClick={handleGenerateAndDeliver}
        className="w-full py-2.5 rounded-pill bg-forest text-white font-heading font-semibold text-xs hover:bg-forest-dark transition-colors flex items-center justify-center gap-2 cursor-pointer disabled:opacity-50"
      >
        {isBusy ? <Loader2 className="w-4 h-4 animate-spin" /> : <Send className="w-3.5 h-3.5" />}
        <span>{isBusy ? 'Creating & Assigning...' : `Create ${count} Random Versions & Assign`}</span>
      </button>
    </div>
  );
};
