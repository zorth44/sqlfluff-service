import { useId } from 'react';
import { cn } from '@/lib/cn';
import { zh } from '@/i18n/zh-CN';

export interface SparklineProps {
  data: Array<number | null | undefined>;
  width?: number;
  height?: number;
  color?: string;
  className?: string;
  fill?: boolean;
  showBaseline?: boolean;
  ariaLabel?: string;
}

/**
 * Crisp inline SVG sparkline. No axes, no library, no client time math.
 * Stroke uses non-scaling-stroke so it stays hairline under responsive scaling.
 */
export function Sparkline({
  data,
  height = 26,
  color = 'var(--accent)',
  className,
  fill = true,
  showBaseline = false,
  ariaLabel = zh.charts.sparkline,
}: SparklineProps) {
  const rawId = useId().replace(/[^a-zA-Z0-9_-]/g, '');
  const gradientId = `spark-${rawId}`;
  const width = 120;
  const padding = 2;

  const values = data.filter(
    (value): value is number => typeof value === 'number' && Number.isFinite(value),
  );

  if (values.length === 0) {
    return (
      <svg
        viewBox={`0 0 ${width} ${height}`}
        preserveAspectRatio="none"
        role="img"
        aria-label={ariaLabel}
        className={cn('block w-full overflow-visible', className)}
        style={{ height }}
      >
        <line
          x1={0}
          y1={height - 1}
          x2={width}
          y2={height - 1}
          stroke="var(--line)"
          strokeWidth={1}
          vectorEffect="non-scaling-stroke"
        />
      </svg>
    );
  }

  const min = Math.min(...values);
  const max = Math.max(...values);
  const span = max - min;
  const innerHeight = height - padding * 2;

  const points = values.map((value, index) => {
    const x = values.length === 1 ? width / 2 : (index / (values.length - 1)) * width;
    const normalized = span === 0 ? 0.5 : (value - min) / span;
    const y = height - padding - normalized * innerHeight;
    return { x, y };
  });

  const line = points.map((point, index) => `${index === 0 ? 'M' : 'L'}${point.x.toFixed(2)},${point.y.toFixed(2)}`).join(' ');
  const area = `${line} L${width},${height} L0,${height} Z`;
  const last = points[points.length - 1];

  return (
    <svg
      viewBox={`0 0 ${width} ${height}`}
      preserveAspectRatio="none"
      role="img"
      aria-label={ariaLabel}
      className={cn('block w-full overflow-visible', className)}
      style={{ height }}
    >
      {fill && (
        <>
          <defs>
            <linearGradient id={gradientId} x1="0" y1="0" x2="0" y2="1">
              <stop offset="0%" stopColor={color} stopOpacity={0.18} />
              <stop offset="100%" stopColor={color} stopOpacity={0} />
            </linearGradient>
          </defs>
          <path d={area} fill={`url(#${gradientId})`} stroke="none" />
        </>
      )}
      {showBaseline && (
        <line
          x1={0}
          y1={height - 1}
          x2={width}
          y2={height - 1}
          stroke="var(--line)"
          strokeWidth={1}
          vectorEffect="non-scaling-stroke"
        />
      )}
      <path
        d={line}
        fill="none"
        stroke={color}
        strokeWidth={1.25}
        strokeLinejoin="round"
        strokeLinecap="round"
        vectorEffect="non-scaling-stroke"
      />
      <circle cx={last.x} cy={last.y} r={1.75} fill={color} />
    </svg>
  );
}
