import React from 'react';
import { useBreakpoint } from '../../hooks/useBreakpoint';
import { StudentLevelsDesktop } from './StudentLevelsDesktop';
import { StudentLevelsTablet } from '../tablet/tiers/StudentLevelsTablet';
import { StudentLevelsMobile } from '../mobile/tiers/StudentLevelsMobile';

export const StudentLevelsPage: React.FC = () => {
  const breakpoint = useBreakpoint();
  if (breakpoint === 'mobile') return <StudentLevelsMobile />;
  if (breakpoint === 'tablet') return <StudentLevelsTablet />;
  return <StudentLevelsDesktop />;
};
