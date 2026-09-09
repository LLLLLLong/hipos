import React from 'react';

interface SvgIconProps {
  width: number;
  height: number;
  strokeWidth: number;
  children: React.ReactNode;
}

const SvgIcon: React.FC<SvgIconProps> = ({ width, height, strokeWidth, children }) => (
  <svg
    aria-hidden
    width={width}
    height={height}
    viewBox="0 0 24 24"
    fill="none"
    stroke="currentColor"
    strokeWidth={strokeWidth}
    strokeLinecap="round"
    strokeLinejoin="round"
  >
    {children}
  </svg>
);

export default SvgIcon;
