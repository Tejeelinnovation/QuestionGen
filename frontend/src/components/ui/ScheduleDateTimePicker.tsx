import React, { useEffect, useMemo, useRef, useState } from 'react';
import { Calendar, ChevronLeft, ChevronRight, Clock, X } from 'lucide-react';

interface ScheduleDateTimePickerProps {
  id?: string;
  value: string;
  onChange: (value: string) => void;
  placeholder?: string;
  disabled?: boolean;
  minDateTime?: string;
}

const WEEKDAYS = ['Su', 'Mo', 'Tu', 'We', 'Th', 'Fr', 'Sa'];
const MONTHS = [
  'January', 'February', 'March', 'April', 'May', 'June',
  'July', 'August', 'September', 'October', 'November', 'December',
];
const MINUTE_OPTIONS = ['00', '05', '10', '15', '20', '25', '30', '35', '40', '45', '50', '55'];

function pad2(n: number): string {
  return String(n).padStart(2, '0');
}

function toLocalIsoMinute(d: Date): string {
  return `${d.getFullYear()}-${pad2(d.getMonth() + 1)}-${pad2(d.getDate())}T${pad2(d.getHours())}:${pad2(d.getMinutes())}`;
}

function parseLocalIso(val: string): Date | null {
  if (!val) return null;
  const parsed = new Date(val);
  return Number.isNaN(parsed.getTime()) ? null : parsed;
}

function formatReadableDateTime(val: string): string {
  const dt = parseLocalIso(val);
  if (!dt) return '';
  const datePart = dt.toLocaleDateString(undefined, {
    day: '2-digit',
    month: 'short',
    year: 'numeric',
  });
  const timePart = dt.toLocaleTimeString(undefined, {
    hour: '2-digit',
    minute: '2-digit',
    hour12: true,
  });
  return `${datePart} • ${timePart}`;
}

/**
 * Custom Schedule Date & Time Picker replacing raw browser datetime-local inputs.
 * Emits/consumes local `YYYY-MM-DDTHH:mm` strings for full compatibility.
 */
export const ScheduleDateTimePicker: React.FC<ScheduleDateTimePickerProps> = ({
  id,
  value,
  onChange,
  placeholder = 'Select date & time (Optional)',
  disabled = false,
  minDateTime,
}) => {
  const [isOpen, setIsOpen] = useState(false);
  const containerRef = useRef<HTMLDivElement | null>(null);

  const parsedValue = useMemo(() => parseLocalIso(value), [value]);
  const baseDate = useMemo(() => parsedValue || new Date(), [parsedValue]);

  const [viewYear, setViewYear] = useState<number>(baseDate.getFullYear());
  const [viewMonth, setViewMonth] = useState<number>(baseDate.getMonth());

  useEffect(() => {
    if (isOpen) {
      const ref = parseLocalIso(value) || parseLocalIso(minDateTime || '') || new Date();
      setViewYear(ref.getFullYear());
      setViewMonth(ref.getMonth());
    }
  }, [isOpen, value, minDateTime]);

  useEffect(() => {
    if (!isOpen) return;
    const handleOutside = (e: MouseEvent) => {
      if (containerRef.current && !containerRef.current.contains(e.target as Node)) {
        setIsOpen(false);
      }
    };
    const handleEscape = (e: KeyboardEvent) => {
      if (e.key === 'Escape') setIsOpen(false);
    };
    document.addEventListener('mousedown', handleOutside);
    document.addEventListener('keydown', handleEscape);
    return () => {
      document.removeEventListener('mousedown', handleOutside);
      document.removeEventListener('keydown', handleEscape);
    };
  }, [isOpen]);

  const activeHours24 = parsedValue ? parsedValue.getHours() : 9;
  const activeMinutes = parsedValue ? parsedValue.getMinutes() : 0;
  const isPm = activeHours24 >= 12;
  const activeHour12 = activeHours24 % 12 === 0 ? 12 : activeHours24 % 12;

  const commitDate = (year: number, month: number, day: number, hour24: number, minute: number) => {
    const dt = new Date(year, month, day, hour24, minute, 0, 0);
    onChange(toLocalIsoMinute(dt));
  };

  const handleSelectDay = (day: number) => {
    commitDate(viewYear, viewMonth, day, activeHours24, activeMinutes);
  };

  const handleChangeTime = (nextHour12: number, nextMinute: number, nextPm: boolean) => {
    let hour24 = nextHour12 % 12;
    if (nextPm) hour24 += 12;
    const target = parsedValue || new Date(viewYear, viewMonth, new Date().getDate());
    commitDate(target.getFullYear(), target.getMonth(), target.getDate(), hour24, nextMinute);
  };

  const applyPreset = (preset: 'now' | 'plus1h' | 'tomorrow9' | 'nextWeek') => {
    const d = new Date();
    d.setSeconds(0, 0);
    if (preset === 'now') {
      onChange(toLocalIsoMinute(d));
    } else if (preset === 'plus1h') {
      d.setHours(d.getHours() + 1);
      onChange(toLocalIsoMinute(d));
    } else if (preset === 'tomorrow9') {
      d.setDate(d.getDate() + 1);
      d.setHours(9, 0, 0, 0);
      onChange(toLocalIsoMinute(d));
    } else if (preset === 'nextWeek') {
      d.setDate(d.getDate() + 7);
      d.setHours(18, 0, 0, 0);
      onChange(toLocalIsoMinute(d));
    }
    setIsOpen(false);
  };

  const calendarDays = useMemo(() => {
    const firstWeekday = new Date(viewYear, viewMonth, 1).getDay();
    const totalDays = new Date(viewYear, viewMonth + 1, 0).getDate();
    const cells: Array<number | null> = [];
    for (let i = 0; i < firstWeekday; i += 1) cells.push(null);
    for (let d = 1; d <= totalDays; d += 1) cells.push(d);
    return cells;
  }, [viewYear, viewMonth]);

  const minDateObj = useMemo(() => parseLocalIso(minDateTime || ''), [minDateTime]);
  const today = new Date();

  const shiftMonth = (delta: number) => {
    const next = new Date(viewYear, viewMonth + delta, 1);
    setViewYear(next.getFullYear());
    setViewMonth(next.getMonth());
  };

  const formattedDisplay = formatReadableDateTime(value);

  return (
    <div ref={containerRef} className="relative">
      <div className="flex items-center gap-1.5">
        <button
          id={id}
          type="button"
          disabled={disabled}
          onClick={() => setIsOpen((o) => !o)}
          className={`w-full min-h-[42px] px-3 py-2 rounded-card border text-left text-xs transition-all flex items-center justify-between gap-2 cursor-pointer disabled:opacity-50 ${
            isOpen
              ? 'border-forest bg-surface ring-1 ring-forest/20'
              : 'border-border bg-bg hover:border-forest/60'
          }`}
        >
          <span className="inline-flex items-center gap-2 min-w-0">
            <Calendar className="w-3.5 h-3.5 text-forest shrink-0" />
            <span className={`truncate ${formattedDisplay ? 'text-ink font-medium' : 'text-ink/45'}`}>
              {formattedDisplay || placeholder}
            </span>
          </span>
          <Clock className="w-3.5 h-3.5 text-ink/40 shrink-0" />
        </button>

        {value && !disabled && (
          <button
            type="button"
            onClick={() => onChange('')}
            title="Clear date & time"
            aria-label="Clear date & time"
            className="w-9 h-[42px] rounded-card border border-border bg-bg hover:border-ember hover:text-ember text-ink/55 flex items-center justify-center shrink-0 cursor-pointer transition-colors"
          >
            <X className="w-3.5 h-3.5" />
          </button>
        )}
      </div>

      {isOpen && (
        <div className="fixed inset-x-3 bottom-4 sm:absolute sm:inset-x-auto sm:bottom-auto sm:left-0 sm:top-full sm:mt-1.5 z-50 w-auto sm:w-[310px] rounded-card border border-border bg-surface shadow-float p-3.5 space-y-3">
          {/* Quick Presets */}
          <div className="flex flex-wrap gap-1.5">
            <button
              type="button"
              onClick={() => applyPreset('now')}
              className="px-2.5 py-1 rounded-pill bg-bg border border-border hover:border-forest text-[10px] font-heading font-semibold text-ink cursor-pointer"
            >
              Now
            </button>
            <button
              type="button"
              onClick={() => applyPreset('plus1h')}
              className="px-2.5 py-1 rounded-pill bg-bg border border-border hover:border-forest text-[10px] font-heading font-semibold text-ink cursor-pointer"
            >
              +1 Hour
            </button>
            <button
              type="button"
              onClick={() => applyPreset('tomorrow9')}
              className="px-2.5 py-1 rounded-pill bg-bg border border-border hover:border-forest text-[10px] font-heading font-semibold text-ink cursor-pointer"
            >
              Tomorrow 9 AM
            </button>
            <button
              type="button"
              onClick={() => applyPreset('nextWeek')}
              className="px-2.5 py-1 rounded-pill bg-bg border border-border hover:border-forest text-[10px] font-heading font-semibold text-ink cursor-pointer"
            >
              +7 Days
            </button>
          </div>

          {/* Month Navigation */}
          <div className="flex items-center justify-between pt-1 border-t border-border/60">
            <button
              type="button"
              onClick={() => shiftMonth(-1)}
              className="w-7 h-7 rounded-full hover:bg-surface-muted flex items-center justify-center text-ink/70 cursor-pointer"
              aria-label="Previous month"
            >
              <ChevronLeft className="w-4 h-4" />
            </button>
            <span className="font-heading font-bold text-xs text-ink">
              {MONTHS[viewMonth]} {viewYear}
            </span>
            <button
              type="button"
              onClick={() => shiftMonth(1)}
              className="w-7 h-7 rounded-full hover:bg-surface-muted flex items-center justify-center text-ink/70 cursor-pointer"
              aria-label="Next month"
            >
              <ChevronRight className="w-4 h-4" />
            </button>
          </div>

          {/* Calendar Grid */}
          <div className="grid grid-cols-7 gap-1 text-center">
            {WEEKDAYS.map((wd) => (
              <div key={wd} className="text-[10px] font-mono text-ink/45 py-0.5">
                {wd}
              </div>
            ))}
            {calendarDays.map((day, idx) => {
              if (day === null) {
                return <div key={`blank-${idx}`} className="h-8" />;
              }
              const isSelected =
                parsedValue !== null &&
                parsedValue.getFullYear() === viewYear &&
                parsedValue.getMonth() === viewMonth &&
                parsedValue.getDate() === day;
              const isToday =
                today.getFullYear() === viewYear &&
                today.getMonth() === viewMonth &&
                today.getDate() === day;
              const cellEndOfDay = new Date(viewYear, viewMonth, day, 23, 59, 59);
              const isBeforeMin = minDateObj !== null && cellEndOfDay < minDateObj;

              return (
                <button
                  key={`d-${day}`}
                  type="button"
                  disabled={isBeforeMin}
                  onClick={() => handleSelectDay(day)}
                  className={`h-8 rounded-full text-xs font-mono transition-colors flex items-center justify-center cursor-pointer disabled:opacity-30 disabled:cursor-not-allowed ${
                    isSelected
                      ? 'bg-forest text-white font-bold shadow-xs'
                      : isToday
                      ? 'border border-forest text-forest font-semibold hover:bg-forest/10'
                      : 'text-ink hover:bg-surface-muted'
                  }`}
                >
                  {day}
                </button>
              );
            })}
          </div>

          {/* Clean 12-Hour Time Picker */}
          <div className="pt-2.5 border-t border-border/70 flex items-center justify-between gap-2">
            <div className="flex items-center gap-1.5">
              <select
                aria-label="Hour"
                value={activeHour12}
                onChange={(e) => handleChangeTime(Number(e.target.value), activeMinutes, isPm)}
                className="px-2 py-1.5 rounded-card border border-border bg-bg text-xs font-mono text-ink focus:border-forest focus:outline-none cursor-pointer"
              >
                {Array.from({ length: 12 }, (_, i) => i + 1).map((h) => (
                  <option key={h} value={h}>
                    {pad2(h)}
                  </option>
                ))}
              </select>
              <span className="font-mono text-ink/50 font-bold">:</span>
              <select
                aria-label="Minute"
                value={activeMinutes}
                onChange={(e) => handleChangeTime(activeHour12, Number(e.target.value), isPm)}
                className="px-2 py-1.5 rounded-card border border-border bg-bg text-xs font-mono text-ink focus:border-forest focus:outline-none cursor-pointer"
              >
                {Array.from({ length: 60 }, (_, m) => m).map((m) => (
                  <option key={m} value={m}>
                    {pad2(m)}
                  </option>
                ))}
              </select>
              {!MINUTE_OPTIONS.includes(pad2(activeMinutes)) && null}
            </div>

            <div className="inline-flex rounded-pill border border-border overflow-hidden bg-bg">
              <button
                type="button"
                onClick={() => handleChangeTime(activeHour12, activeMinutes, false)}
                className={`px-2.5 py-1 text-[11px] font-heading font-bold cursor-pointer ${
                  !isPm ? 'bg-forest text-white' : 'text-ink/70 hover:bg-surface-muted'
                }`}
              >
                AM
              </button>
              <button
                type="button"
                onClick={() => handleChangeTime(activeHour12, activeMinutes, true)}
                className={`px-2.5 py-1 text-[11px] font-heading font-bold cursor-pointer ${
                  isPm ? 'bg-forest text-white' : 'text-ink/70 hover:bg-surface-muted'
                }`}
              >
                PM
              </button>
            </div>
          </div>

          <div className="flex items-center justify-between pt-2 border-t border-border/60">
            <button
              type="button"
              onClick={() => {
                onChange('');
                setIsOpen(false);
              }}
              className="text-[11px] font-heading font-semibold text-ember hover:underline cursor-pointer"
            >
              Clear
            </button>
            <button
              type="button"
              onClick={() => {
                if (!parsedValue) {
                  applyPreset('now');
                } else {
                  setIsOpen(false);
                }
              }}
              className="px-3.5 py-1.5 rounded-pill bg-forest text-white font-heading font-semibold text-[11px] hover:bg-forest/90 cursor-pointer"
            >
              Done
            </button>
          </div>
        </div>
      )}
    </div>
  );
};
