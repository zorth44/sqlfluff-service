import { useLocation } from 'react-router-dom';
import { Grid2x2 } from 'lucide-react';
import type { PageKey } from '@/i18n/zh-CN';
import { zh } from '@/i18n/zh-CN';
import { Badge } from '@/components/ui/Badge';

const GROUP: Record<PageKey, string> = {
  overview: 'PULSE',
  wall: 'PULSE',
  queue: 'FLOW',
  jobs: 'FLOW',
  failures: 'FLOW',
  analytics: 'QUALITY',
  diff: 'QUALITY',
  rules: 'QUALITY',
  integrity: 'TRUST',
  instances: 'TRUST',
  datasources: 'INTEGRATION',
  explorer: 'TOOLS',
  services: 'INTEGRATION',
  audit: 'ADMIN',
  playground: 'TOOLS',
  users: 'ADMIN',
  thresholds: 'ADMIN',
  notFound: 'SYSTEM',
};

const META: Record<PageKey, { tier: string; endpoint: string }> = {
  overview: { tier: 'T0 + T2', endpoint: '/pulse/overview' },
  wall: { tier: 'T0', endpoint: '/pulse/overview' },
  queue: { tier: 'T0', endpoint: '/queue/summary · /workers' },
  jobs: { tier: 'T1', endpoint: '/jobs · /jobs/{id}' },
  failures: { tier: 'T1', endpoint: '/failures' },
  analytics: { tier: 'T2', endpoint: '/analytics/trends' },
  diff: { tier: 'T3', endpoint: '/jobs/{id}/diff' },
  rules: { tier: 'T0 / T2', endpoint: '/rules · /rules/gaps' },
  integrity: { tier: 'T3', endpoint: '/integrity' },
  instances: { tier: 'T1', endpoint: '/instances' },
  datasources: { tier: 'T1', endpoint: '/datasources' },
  explorer: { tier: '—', endpoint: 'Wave B' },
  services: { tier: '—', endpoint: 'Wave B' },
  audit: { tier: 'T1', endpoint: '/audit' },
  playground: { tier: 'T3', endpoint: '/playground/check' },
  users: { tier: 'T3', endpoint: '/users' },
  thresholds: { tier: 'T1', endpoint: '/settings/thresholds' },
  notFound: { tier: '—', endpoint: '—' },
};

/**
 * Stream E placeholder. Deliberately renders zero fabricated data: it states
 * the module boundary and the API surface Wave 2 will consume.
 */
export function PageStub({ page }: { page: PageKey }) {
  const location = useLocation();
  const meta = META[page];
  const copy = zh.pages[page];

  return (
    <div className="page">
      <div className="page-header flex-wrap">
        <div className="min-w-0">
          <div className="eyebrow">
            {GROUP[page]} · {zh.pageStub.eyebrow}
          </div>
          <h1 className="page-title">{copy.title}</h1>
          <p className="page-desc">{copy.description}</p>
        </div>
        <div className="flex shrink-0 flex-col items-start gap-2 sm:items-end">
          <Badge tone="neutral" dot>
            {zh.pageStub.badge}
          </Badge>
          <span className="mono text-[10px] text-faint" title={location.pathname}>
            {location.pathname}
          </span>
        </div>
      </div>

      <section className="panel relative overflow-hidden">
        <span
          aria-hidden="true"
          className="absolute left-3 top-3 size-2 border-l border-t border-line-strong"
        />
        <span
          aria-hidden="true"
          className="absolute right-3 top-3 size-2 border-r border-t border-line-strong"
        />
        <span
          aria-hidden="true"
          className="absolute bottom-3 left-3 size-2 border-b border-l border-line-strong"
        />
        <span
          aria-hidden="true"
          className="absolute bottom-3 right-3 size-2 border-b border-r border-line-strong"
        />

        <div className="flex flex-col items-center px-6 py-14 text-center">
          <div className="flex size-10 items-center justify-center rounded-[5px] border border-line bg-panel2 text-faint">
            <Grid2x2 size={16} strokeWidth={1.6} />
          </div>
          <div className="eyebrow mt-5">{zh.pageStub.badge}</div>
          <h2 className="mt-2 max-w-[52ch] text-[14px] font-medium leading-snug text-ink">
            {zh.pageStub.title}
          </h2>
          <p className="mt-2 max-w-[64ch] text-[11.5px] leading-relaxed text-muted">
            {zh.pageStub.description}
          </p>

          <dl className="mt-6 grid w-full max-w-[760px] grid-cols-1 gap-px overflow-hidden rounded-[4px] border border-line bg-line text-left sm:grid-cols-3">
            <div className="min-w-0 bg-panel px-3 py-2.5">
              <dt className="eyebrow">{zh.pageStub.tierLabel}</dt>
              <dd className="mono mt-1.5 text-[11px] text-muted">{meta.tier}</dd>
            </div>
            <div className="min-w-0 bg-panel px-3 py-2.5">
              <dt className="eyebrow">{zh.pageStub.endpointLabel}</dt>
              <dd className="mono mt-1.5 break-all text-[10px] leading-relaxed text-muted">
                {meta.endpoint}
              </dd>
            </div>
            <div className="min-w-0 bg-panel px-3 py-2.5">
              <dt className="eyebrow">{zh.pageStub.waveLabel}</dt>
              <dd className="mono mt-1.5 text-[11px] text-muted">{zh.pageStub.waveValue}</dd>
            </div>
          </dl>

          <p className="mt-4 text-[10px] text-faint">{zh.pageStub.footnote}</p>
        </div>
      </section>
    </div>
  );
}
