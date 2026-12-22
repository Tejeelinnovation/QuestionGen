import React from 'react';
import { useBreakpoint } from '../../hooks/useBreakpoint';
import { CustomEvalBuilderDesktop } from './CustomEvalBuilderDesktop';
import { CustomEvalBuilderTablet } from '../tablet/tiers/CustomEvalBuilderTablet';
import { CustomEvalBuilderMobile } from '../mobile/tiers/CustomEvalBuilderMobile';

export const CustomEvalBuilderPage: React.FC = () => {
  const breakpoint = useBreakpoint();
  if (breakpoint === 'mobile') return <CustomEvalBuilderMobile />;
  if (breakpoint === 'tablet') return <CustomEvalBuilderTablet />;
  return <CustomEvalBuilderDesktop />;
};
