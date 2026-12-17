import { getProficiencyLabel } from '../constants/proficiencyTiers';

export interface FriendlyVersionMeta {
  /** e.g., "Starter • Set 1" (tiered) or "Version A" (standard) */
  displayName: string;
  /** e.g., "Set 1" (tiered) or "Version A" (standard) */
  shortSetName: string;
  /** e.g., "Starter" or null */
  tierLabel: string | null;
  /** e.g., 1..10 or null */
  tierNumber: number | null;
  /** e.g., 1..N or null */
  setNumber: number | null;
  /** e.g., "Starter_Set_1" or "Version_A" */
  fileSlug: string;
}

export interface VersionLike {
  version_label?: string | null;
  proficiency_tier?: number | null;
  proficiency_label?: string | null;
  variant_index?: number | null;
  friendly_label?: string | null;
}

/**
 * Converts internal robotic codes like "T1-S1" into clear academic labels
 * such as "Starter • Set 1" across all UI views and downloads.
 */
export function formatFriendlyVersionName(v?: VersionLike | null): FriendlyVersionMeta {
  const rawLabel = String(v?.version_label || 'A').trim() || 'A';
  let tierNumber: number | null =
    typeof v?.proficiency_tier === 'number' && v.proficiency_tier >= 1
      ? v.proficiency_tier
      : null;
  let setNumber: number | null =
    typeof v?.variant_index === 'number' && v.variant_index >= 1
      ? v.variant_index
      : null;

  const match = rawLabel.match(/^T(\d+)-S(\d+)$/i);
  if (match) {
    if (tierNumber === null) tierNumber = Number(match[1]);
    if (setNumber === null) setNumber = Number(match[2]);
  }

  if (tierNumber !== null && tierNumber >= 1) {
    const tierLabel = (v?.proficiency_label || getProficiencyLabel(tierNumber)).trim();
    const resolvedSet = Math.max(1, setNumber || 1);
    const displayName = v?.friendly_label?.trim() || `${tierLabel} • Set ${resolvedSet}`;
    const safeSlug = tierLabel.replace(/[\\/:*?"<>|\s]+/g, '_').replace(/^_+|_+$/g, '') || `Level_${tierNumber}`;
    return {
      displayName,
      shortSetName: `Set ${resolvedSet}`,
      tierLabel,
      tierNumber,
      setNumber: resolvedSet,
      fileSlug: `${safeSlug}_Set_${resolvedSet}`,
    };
  }

  const safeRaw = rawLabel.replace(/[\\/:*?"<>|\s]+/g, '_').replace(/^_+|_+$/g, '') || 'A';
  return {
    displayName: v?.friendly_label?.trim() || `Version ${rawLabel}`,
    shortSetName: `Version ${rawLabel}`,
    tierLabel: null,
    tierNumber: null,
    setNumber: null,
    fileSlug: `Version_${safeRaw}`,
  };
}
