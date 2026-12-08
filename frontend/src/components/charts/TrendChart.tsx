import {
  CartesianGrid,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts';
import { cn } from '@/lib/cn';
import { formatDayLabel } from '@/lib/time';
import { zh } from '@/i18n/zh-CN';
import { EmptyState } from '@/components/ui/EmptyState';

export interface TrendSeries {
  key: string;
  label: string;
  color?: string;
}

export interface TrendChartProps {
  data: Array<Record<string, string | number | null>>;
  series: TrendSeries[];
  xKey?: string;
  height?: number;
  yFormatter?: (value: number) => string;
  className?: string;
}

const DEFAULT_COLORS = [
  'var(--accent)',
  'var(--ok)',
  'var(--warn)',
  'var(--danger)',
  'var(--sev-minor)',
  'var(--sev-major)',
];

const AXIS_TICK = { fill: 'var(--chart-axis)', fontSize: 10, fontFamily: 'var(--font-mono)' };

/**
 * Recharts line chart themed exclusively through design tokens.
 * Recharts is route-lazy in Wave 2; this component owns the import boundary.
 */
export function TrendChart({
  data,
  series,
  xKey = 'day',
  height = 220,
  yFormatter,
  className,
}: TrendChartProps) {
  if (data.length === 0 || series.length === 0) {
    return (
      <div className={cn('flex items-center justify-center', className)} style={{ height }}>
        <EmptyState compact title={zh.charts.noData} />
      </div>
    );
  }

  const resolved = series.map((item, index) => ({
    ...item,
    color: item.color ?? DEFAULT_COLORS[index % DEFAULT_COLORS.length],
  }));

  return (
    <div className={cn('min-w-0', className)}>
      <div className="mb-3 flex flex-wrap items-center gap-x-4 gap-y-1.5" aria-label={zh.charts.legend}>
        {resolved.map((item) => (
          <span key={item.key} className="inline-flex items-center gap-1.5 text-[10px] text-muted">
            <span
              aria-hidden="true"
              className="h-[2px] w-3 rounded-full"
              style={{ backgroundColor: item.color }}
            />
            {item.label}
          </span>
        ))}
      </div>

      <ResponsiveContainer width="100%" height={height}>
        <LineChart data={data} margin={{ top: 4, right: 4, bottom: 0, left: 0 }}>
          <CartesianGrid
            vertical={false}
            stroke="var(--chart-grid)"
            strokeDasharray="2 4"
          />
          <XAxis
            dataKey={xKey}
            tick={AXIS_TICK}
            tickLine={false}
            axisLine={{ stroke: 'var(--line)' }}
            minTickGap={28}
            tickFormatter={(value: string) => formatDayLabel(value)}
            tickMargin={8}
          />
          <YAxis
            width={46}
            tick={AXIS_TICK}
            tickLine={false}
            axisLine={false}
            tickFormatter={(value: number) => (yFormatter ? yFormatter(value) : String(value))}
            tickMargin={4}
          />
          <Tooltip
            cursor={{ stroke: 'var(--line-strong)', strokeDasharray: '2 3' }}
            contentStyle={{
              background: 'var(--overlay-panel)',
              border: '1px solid var(--line-strong)',
              borderRadius: 4,
              boxShadow: 'var(--shadow-overlay)',
              fontSize: 11,
              padding: '6px 9px',
            }}
            labelStyle={{
              color: 'var(--text-muted)',
              fontSize: 10,
              fontFamily: 'var(--font-mono)',
              marginBottom: 3,
            }}
            itemStyle={{ color: 'var(--text)', fontSize: 11, padding: 0 }}
            formatter={(value) => (yFormatter ? yFormatter(Number(value)) : String(value))}
          />
          {resolved.map((item) => (
            <Line
              key={item.key}
              type="monotone"
              dataKey={item.key}
              name={item.label}
              stroke={item.color}
              strokeWidth={1.5}
              dot={false}
              activeDot={{ r: 2.5, strokeWidth: 0 }}
              connectNulls
              isAnimationActive={false}
            />
          ))}
        </LineChart>
      </ResponsiveContainer>
    </div>
  );
}
