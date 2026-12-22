import React from 'react';
import { useBreakpoint } from '../../hooks/useBreakpoint';
import { TeacherRequestsDesktop } from './TeacherRequestsDesktop';
import { TeacherRequestsTablet } from '../tablet/tiers/TeacherRequestsTablet';
import { TeacherRequestsMobile } from '../mobile/tiers/TeacherRequestsMobile';

export const TeacherRequestsPage: React.FC = () => {
  const breakpoint = useBreakpoint();
  if (breakpoint === 'mobile') return <TeacherRequestsMobile />;
  if (breakpoint === 'tablet') return <TeacherRequestsTablet />;
  return <TeacherRequestsDesktop />;
};
