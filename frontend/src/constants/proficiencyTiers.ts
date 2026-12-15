export interface ProficiencyTierInfo {
  tier: number;
  label: string;
  description: string;
  band: 'foundational' | 'growing' | 'proficient' | 'advanced';
}

export const DEFAULT_PROFICIENCY_TIER = 1;

export const PROFICIENCY_TIERS: ProficiencyTierInfo[] = [
  {
    tier: 1,
    label: 'Starter',
    description: 'Builds foundational concepts with guided practice.',
    band: 'foundational',
  },
  {
    tier: 2,
    label: 'Explorer',
    description: 'Practices core ideas with straightforward recall.',
    band: 'foundational',
  },
  {
    tier: 3,
    label: 'Learner',
    description: 'Reinforces fundamentals through simple applications.',
    band: 'foundational',
  },
  {
    tier: 4,
    label: 'Steady',
    description: 'Applies core concepts across standard exercises.',
    band: 'growing',
  },
  {
    tier: 5,
    label: 'Focused',
    description: 'Handles mixed problem patterns with growing confidence.',
    band: 'growing',
  },
  {
    tier: 6,
    label: 'Capable',
    description: 'Connects multi-concept steps and moderate reasoning.',
    band: 'growing',
  },
  {
    tier: 7,
    label: 'Skilled',
    description: 'Solves analytical questions independently.',
    band: 'proficient',
  },
  {
    tier: 8,
    label: 'Bright',
    description: 'Tackles complex reasoning and conceptual twists.',
    band: 'proficient',
  },
  {
    tier: 9,
    label: 'Scholar',
    description: 'Excels at multi-step synthesis and rigorous logic.',
    band: 'advanced',
  },
  {
    tier: 10,
    label: 'Excellent',
    description: 'Masters challenge-grade synthesis and edge cases.',
    band: 'advanced',
  },
];

export function getProficiencyTierInfo(
  tier?: number | null,
  fallbackLabel?: string | null
): ProficiencyTierInfo {
  const num = typeof tier === 'number' && tier >= 1 && tier <= 10 ? tier : DEFAULT_PROFICIENCY_TIER;
  const matched = PROFICIENCY_TIERS.find((item) => item.tier === num) || PROFICIENCY_TIERS[0];
  if (fallbackLabel && fallbackLabel.trim() && matched.label !== fallbackLabel.trim()) {
    return { ...matched, label: fallbackLabel.trim() };
  }
  return matched;
}

export function getProficiencyLabel(tier?: number | null, fallbackLabel?: string | null): string {
  return getProficiencyTierInfo(tier, fallbackLabel).label;
}
