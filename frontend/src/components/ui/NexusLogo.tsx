interface NexusLogoProps {
  size?: number;
  className?: string;
}

/**
 * NexusOS brand mark: a geometric 'N' inside a hexagon.
 * Uses currentColor — pass text-emerald-* classes (or rely on the defaults)
 * so dark mode is supported via Tailwind's dark: variants.
 */
export default function NexusLogo({ size = 24, className = '' }: NexusLogoProps) {
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 24 24"
      fill="none"
      className={`text-emerald-600 dark:text-emerald-400 ${className}`.trim()}
      aria-hidden="true"
    >
      {/* Hexagon outline */}
      <path
        d="M12 1.5 21.5 7v10L12 22.5 2.5 17V7L12 1.5Z"
        stroke="currentColor"
        strokeWidth="1.6"
        strokeLinejoin="round"
      />
      {/* Geometric N */}
      <path
        d="M8.5 16.5V8l7 8V8"
        stroke="currentColor"
        strokeWidth="1.6"
        strokeLinecap="round"
        strokeLinejoin="round"
        className="text-emerald-500 dark:text-emerald-300"
      />
    </svg>
  );
}