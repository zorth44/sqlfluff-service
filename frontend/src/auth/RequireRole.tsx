import type { ReactNode } from 'react';
import { Navigate, useLocation } from 'react-router-dom';
import { LockKeyhole } from 'lucide-react';
import { useAuth } from './AuthProvider';
import { AuthLoading } from './AuthLoading';
import { zh } from '@/i18n/zh-CN';
import type { Permission, Role } from '@/api/types';
import { cn } from '@/lib/cn';

export interface RequireRoleProps {
  children: ReactNode;
  /** Single permission gate, evaluated against the role matrix. */
  permission?: Permission;
  /** Minimum role gate (`viewer < operator < admin`). */
  role?: Role;
}

/**
 * Route guard. Anonymous users are redirected to `/login?next=…`; authenticated
 * users lacking permission get an inline, non-destructive permission state
 * (matching §6.6 error conventions).
 */
export function RequireRole({ children, permission, role }: RequireRoleProps) {
  const auth = useAuth();
  const location = useLocation();

  if (auth.status === 'loading') return <AuthLoading />;

  if (auth.status === 'anonymous') {
    const next = `${location.pathname}${location.search}${location.hash}`;
    return <Navigate to={`/login?next=${encodeURIComponent(next)}`} replace />;
  }

  if (permission && !auth.hasPermission(permission)) {
    return <PermissionDenied permission={permission} currentRole={auth.user?.role ?? null} />;
  }

  if (role && !auth.hasRole(role)) {
    return <PermissionDenied requiredRole={role} currentRole={auth.user?.role ?? null} />;
  }

  return <>{children}</>;
}

function PermissionDenied({
  permission,
  requiredRole,
  currentRole,
}: {
  permission?: Permission;
  requiredRole?: Role;
  currentRole: Role | null;
}) {
  const requirement = permission
    ? `permission:${permission}`
    : requiredRole
      ? `role≥${requiredRole}`
      : 'rbac';
  return (
    <div className="flex min-h-[60vh] items-center justify-center px-6 py-16">
      <div className="panel w-full max-w-[420px] p-7">
        <div className="flex size-9 items-center justify-center rounded-[5px] border border-line bg-panel2 text-faint">
          <LockKeyhole size={16} strokeWidth={1.7} />
        </div>
        <div className="eyebrow mt-5">RBAC · DENIED</div>
        <h1 className="mt-2 text-[15px] font-semibold text-ink">{zh.auth.permissionDeniedTitle}</h1>
        <p className="mt-2 text-[12.5px] leading-relaxed text-muted">
          {zh.auth.permissionDeniedBody}
        </p>
        <div className="mt-5 grid grid-cols-[auto_1fr] gap-x-4 gap-y-2 border-t border-line pt-4 text-[11px]">
          <span className="text-faint">{zh.common.role}</span>
          <span className="mono text-right text-muted">{currentRole ?? '—'}</span>
          <span className="text-faint">{zh.common.required}</span>
          <span className={cn('mono text-right text-warn-ink')}>{requirement}</span>
        </div>
      </div>
    </div>
  );
}
