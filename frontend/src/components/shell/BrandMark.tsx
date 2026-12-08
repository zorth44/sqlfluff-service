import { cn } from '@/lib/cn';

/** Precision glyph: a hairline aperture with a calm accent dot. */
export function BrandMark({
  size = 24,
  className,
}: {
  size?: number;
  className?: string;
}) {
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 24 24"
      fill="none"
      aria-hidden="true"
      className={cn('shrink-0', className)}
    >
      <rect x="1" y="1" width="22" height="22" rx="5" stroke="currentColor" strokeOpacity="0.28" />
      <path
        d="M6.8 8.2h3.05l2.15 3.15 2.15-3.15H17v7.6h-1.95v-4.4l-1.75 2.45h-1.05L10.5 11.4v4.4H6.8V8.2Z"
        fill="currentColor"
      />
      <circle cx="18.2" cy="5.8" r="1.35" fill="var(--ok)" />
      <path d="M4.5 19.5h4" stroke="currentColor" strokeOpacity="0.4" strokeLinecap="round" />
      <path d="M15.5 19.5h4" stroke="currentColor" strokeOpacity="0.4" strokeLinecap="round" />
    </svg>
  );
}
