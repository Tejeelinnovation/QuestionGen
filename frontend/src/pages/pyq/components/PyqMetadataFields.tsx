import React, { useMemo } from 'react';
import {
  PYQ_BOARD_OPTIONS,
  PYQ_LANGUAGE_OPTIONS,
  PYQ_STANDARD_OPTIONS,
  parseStandardValue,
  type SelectOption,
} from '../../../constants/educationData';
import { SearchableSelect } from '../../../components/ui/searchable-select';
import { SearchableSubjectSelect } from '../../../components/ui/searchable-subject-select';

interface PyqMetadataFieldsProps {
  idPrefix: string;
  board: string;
  onBoardChange: (value: string) => void;
  standard: string;
  onStandardChange: (value: string) => void;
  subject: string;
  onSubjectChange: (value: string) => void;
  medium: string;
  onMediumChange: (value: string) => void;
  existingBoards?: string[];
  existingStandards?: number[];
  existingSubjects?: string[];
  existingMediums?: string[];
  disabled?: boolean;
}

/** Merge base options with dynamic values already present in workspace stock/reports. */
function mergeDynamicOptions(
  baseOptions: SelectOption[],
  extras: string[] = [],
  formatExtraLabel?: (val: string) => string
): SelectOption[] {
  const seen = new Set(baseOptions.map((o) => o.value.toLowerCase()));
  const extraItems: SelectOption[] = [];

  for (const raw of extras) {
    const clean = raw.trim();
    if (!clean || seen.has(clean.toLowerCase())) continue;
    seen.add(clean.toLowerCase());
    extraItems.push({
      value: clean,
      label: formatExtraLabel ? formatExtraLabel(clean) : clean,
      category: 'Saved in Stock',
      searchTags: [clean.toLowerCase(), 'saved', 'custom'],
    });
  }

  return [...baseOptions, ...extraItems];
}

export const PyqMetadataFields: React.FC<PyqMetadataFieldsProps> = ({
  idPrefix,
  board,
  onBoardChange,
  standard,
  onStandardChange,
  subject,
  onSubjectChange,
  medium,
  onMediumChange,
  existingBoards = [],
  existingStandards = [],
  existingSubjects = [],
  existingMediums = [],
  disabled = false,
}) => {
  const boardOptions = useMemo(
    () => mergeDynamicOptions(PYQ_BOARD_OPTIONS, existingBoards),
    [existingBoards]
  );

  const standardOptions = useMemo(
    () =>
      mergeDynamicOptions(
        PYQ_STANDARD_OPTIONS,
        existingStandards.map((s) => String(s)),
        (val) => `Class ${val} (Std ${val})`
      ),
    [existingStandards]
  );

  const languageOptions = useMemo(
    () => mergeDynamicOptions(PYQ_LANGUAGE_OPTIONS, existingMediums),
    [existingMediums]
  );

  const handleStandardSelect = (val: string) => {
    const parsed = parseStandardValue(val);
    onStandardChange(parsed !== null ? String(parsed) : val.trim());
  };

  return (
    <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
      <div className="space-y-1">
        <label
          htmlFor={`${idPrefix}-board-trigger`}
          className="text-[11px] font-heading font-semibold text-ink block"
        >
          Board *
        </label>
        <SearchableSelect
          id={`${idPrefix}-board`}
          value={board}
          onChange={onBoardChange}
          options={boardOptions}
          placeholder="Select or add board..."
          searchPlaceholder="Search board or type custom name..."
          disabled={disabled}
          required={true}
          allowCustom={true}
        />
      </div>

      <div className="space-y-1">
        <label
          htmlFor={`${idPrefix}-standard-trigger`}
          className="text-[11px] font-heading font-semibold text-ink block"
        >
          Class / Std *
        </label>
        <SearchableSelect
          id={`${idPrefix}-standard`}
          value={standard}
          onChange={handleStandardSelect}
          options={standardOptions}
          placeholder="Select or enter class..."
          searchPlaceholder="Search class (1-12) or enter number..."
          disabled={disabled}
          required={true}
          allowCustom={true}
        />
      </div>

      <div className="space-y-1">
        <label
          htmlFor={`${idPrefix}-subject`}
          className="text-[11px] font-heading font-semibold text-ink block"
        >
          Subject *
        </label>
        <SearchableSubjectSelect
          id={`${idPrefix}-subject`}
          value={subject}
          onChange={onSubjectChange}
          extraOptions={existingSubjects}
          placeholder="Select or type custom subject..."
          disabled={disabled}
          required={true}
        />
      </div>

      <div className="space-y-1">
        <label
          htmlFor={`${idPrefix}-language-trigger`}
          className="text-[11px] font-heading font-semibold text-ink block"
        >
          Language *
        </label>
        <SearchableSelect
          id={`${idPrefix}-language`}
          value={medium}
          onChange={onMediumChange}
          options={languageOptions}
          placeholder="Select or add language..."
          searchPlaceholder="Search language or type custom name..."
          disabled={disabled}
          required={true}
          allowCustom={true}
        />
      </div>
    </div>
  );
};
