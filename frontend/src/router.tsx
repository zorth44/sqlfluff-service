import { lazy, Suspense, type ComponentType, type ReactNode } from 'react';
import { createBrowserRouter } from 'react-router-dom';
import { AppShell } from '@/components/shell/AppShell';
import { RequireRole } from '@/auth/RequireRole';
import { AuthLoading } from '@/auth/AuthLoading';
import { Skeleton } from '@/components/ui/Skeleton';
import { zh } from '@/i18n/zh-CN';
import type { Permission } from '@/api/types';

type PageModule = { default: ComponentType };

function lazyPage(loader: () => Promise<PageModule>, fallback: ReactNode = <PageLoading />) {
  const Page = lazy(loader);
  return (
    <Suspense fallback={fallback}>
      <Page />
    </Suspense>
  );
}

function PageLoading() {
  return (
    <div className="page" role="status" aria-live="polite">
      <div className="flex items-center gap-2 text-[10px] text-faint">
        <span className="live-dot" data-paused="true" aria-hidden="true" />
        {zh.a11y.loading}
      </div>
      <div className="mt-4 max-w-[720px] space-y-3">
        <Skeleton className="h-7 w-48" />
        <Skeleton className="h-24 w-full" />
        <Skeleton className="h-3 w-2/3" />
      </div>
      <span className="sr-only">{zh.common.loading}</span>
    </div>
  );
}

function guarded(element: ReactNode, permission: Permission): ReactNode {
  return <RequireRole permission={permission}>{element}</RequireRole>;
}

const OverviewPage = lazyPage(() => import('@/features/pulse/OverviewPage'));
const WallPage = lazyPage(() => import('@/features/pulse/WallPage'), <AuthLoading />);
const QueuePage = lazyPage(() => import('@/features/flow/QueuePage'));
const JobsPage = lazyPage(() => import('@/features/flow/JobsPage'));
const FailuresPage = lazyPage(() => import('@/features/flow/FailuresPage'));
const AnalyticsPage = lazyPage(() => import('@/features/quality/AnalyticsPage'));
const DiffPage = lazyPage(() => import('@/features/quality/DiffPage'));
const RulesPage = lazyPage(() => import('@/features/quality/RulesPage'));
const IntegrityPage = lazyPage(() => import('@/features/trust/IntegrityPage'));
const AuditPage = lazyPage(() => import('@/features/trust/AuditPage'));
const PlaygroundPage = lazyPage(() => import('@/features/tools/PlaygroundPage'));
const ExplorerPage = lazyPage(() => import('@/features/tools/ExplorerPage'));
const ServicesHubPage = lazyPage(() => import('@/features/services/ServicesHubPage'));
const InstancesPage = lazyPage(() => import('@/features/admin/InstancesPage'));
const DatasourcesPage = lazyPage(() => import('@/features/admin/DatasourcesPage'));
const UsersPage = lazyPage(() => import('@/features/admin/UsersPage'));
const ThresholdsPage = lazyPage(() => import('@/features/admin/ThresholdsPage'));
const NotFoundPage = lazyPage(() => import('@/features/StatusPages'));
const LoginPage = lazyPage(() => import('@/auth/LoginPage'), <AuthLoading />);

export const router = createBrowserRouter([
  {
    path: '/login',
    element: LoginPage,
  },
  {
    path: '/wall',
    element: guarded(WallPage, 'read.core'),
  },
  {
    path: '/',
    element: guarded(<AppShell />, 'read.core'),
    children: [
      { index: true, element: OverviewPage },
      { path: 'queue', element: QueuePage },
      { path: 'jobs', element: JobsPage },
      { path: 'jobs/:jobId', element: JobsPage },
      { path: 'failures', element: FailuresPage },
      { path: 'quality/analytics', element: AnalyticsPage },
      { path: 'quality/diff', element: DiffPage },
      { path: 'quality/rules', element: RulesPage },
      { path: 'trust/integrity', element: IntegrityPage },
      { path: 'instances', element: InstancesPage },
      { path: 'trust/audit', element: guarded(AuditPage, 'admin.audit') },
      { path: 'tools/playground', element: guarded(PlaygroundPage, 'tools.playground') },
      { path: 'tools/explorer', element: guarded(ExplorerPage, 'read.core') },
      { path: 'services', element: guarded(ServicesHubPage, 'read.core') },
      { path: 'settings/datasources', element: guarded(DatasourcesPage, 'read.core') },
      { path: 'settings/users', element: guarded(UsersPage, 'admin.users') },
      { path: 'settings/thresholds', element: guarded(ThresholdsPage, 'admin.settings') },
      { path: '*', element: NotFoundPage },
    ],
  },
]);
