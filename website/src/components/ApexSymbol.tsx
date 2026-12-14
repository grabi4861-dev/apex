import React from "react";

interface ApexSymbolProps {
  size?: number;
  spectral?: boolean;
  className?: string;
}

export default function ApexSymbol({
  size = 28,
  spectral = false,
  className = "",
}: ApexSymbolProps) {
  const height = Math.round((size * 32) / 36);
  const gradId = React.useId();

  return (
    <svg
      width={size}
      height={height}
      viewBox="0 0 36 32"
      fill="none"
      xmlns="http://www.w3.org/2000/svg"
      aria-hidden="true"
      className={className}
    >
      {spectral && (
        <defs>
          <linearGradient id={gradId} x1="0" y1="0" x2="36" y2="32" gradientUnits="userSpaceOnUse">
            <stop offset="0%" stopColor="#00D2FD" />
            <stop offset="50%" stopColor="#732EE4" />
            <stop offset="100%" stopColor="#009EBE" />
          </linearGradient>
        </defs>
      )}
      <path
        d="M18 2L2 27.5L6.5 31L15 24.5H11L18 13.5L25 24.5H21L29.5 31L34 27.5L18 2Z"
        fill={spectral ? `url(#${gradId})` : "currentColor"}
      />
    </svg>
  );
}
