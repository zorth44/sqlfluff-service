import { NavLink, useNavigate } from 'react-router-dom';
import { LogOut, PlugZap, X } from 'lucide-react';
import { BrandMark } from './BrandMark';
import { ThemeToggle } from './ThemeToggle';
import { NAV_GROUPS, filterNavGroups } from './nav';
import { useAuth } from '@/auth/AuthProvider';
import { zh } from '@/i18n/zh-CN';
import { cn } from '@/lib/cn';

export interface RailProps {
  onNavigate?: () => void;
  onClose?: () => void;
}

export function Rail({ onNavigate, onClose }: RailProps) {
  const auth = useAuth();
  const navigate = useNavigate();
  const intranetMode = auth.authMode === 'none';

  const groups = filterNavGroups(NAV_GROUPS, auth.hasPermission, auth.authMode);

  const displayName = auth.user?.display_name || auth.user?.username || '—';
  const initials = displayName.slice(0, 2).toUpperCase();
  const roleLabel = auth.user ? zh.auth.roles[auth.user.role] : '—';

  const onLogout = async () => {
    try {
      await auth.logout();
    } finally {
      navigate('/login', { replace: true });
    }
  };

  return (
    <div className="flex h-full flex-col">
      <div className="flex h-14 shrink-0 items-center gap-2.5 border-b border-line px-4">
        <BrandMark size={24} className="text-accent" />
        <div className="min-w-0 flex-1">
          <div className="truncate text-[12px] font-semibold leading-tight tracking-[-0.01em] text-ink">
            {auth.meta?.title || zh.app.title}
          </div>
          <div className="mono mt-0.5 text-[10px] uppercase tracking-[0.2em] text-faint">
            {zh.app.stream} · 01
          </div>
        </div>
        {onClose && (
          <button
            type="button"
            onClick={onClose}
            data-nav-initial-focus
            aria-label={zh.common.close}
            className="inline-flex size-6 items-center justify-center rounded-[3px] text-faint hover:bg-panel2 hover:text-ink lg:hidden"
          >
            <X size={14} />
          </button>
        )}
      </div>

      <nav
        aria-label={zh.a11y.mainNavigation}
        className="min-h-0 flex-1 overflow-y-auto px-2.5 py-3"
      >
        {groups.map((group) => (
          <div key={group.key} className="mb-4 last:mb-1">
            <div className="mb-1 flex items-center justify-between px-2">
              <span className="eyebrow">{group.label}</span>
              <span className="mono text-[10px] tracking-[0.16em] text-faint">{group.en}</span>
            </div>
            <div className="space-y-px">
              {group.items.map((item) => {
                const Icon = item.icon;
                return (
                  <NavLink
                    key={item.key}
                    to={item.to}
                    end={item.end}
                    onClick={onNavigate}
                    className={({ isActive }) =>
                      cn(
                        'group relative flex h-[30px] items-center gap-2.5 rounded-[4px] px-2 text-[12px] transition-colors duration-[140ms]',
                        isActive
                          ? 'bg-accent-soft text-ink'
                          : 'text-muted hover:bg-panel2 hover:text-ink',
                      )
                    }
                  >
                    {({ isActive }) => (
                      <>
                        {isActive && (
                          <span className="absolute bottom-1.5 left-0 top-1.5 w-[2px] rounded-full bg-accent" />
                        )}
                        <Icon
                          size={14}
                          strokeWidth={1.7}
                          className={cn(
                            'shrink-0 transition-colors duration-[140ms]',
                            isActive ? 'text-accent' : 'text-faint group-hover:text-muted',
                          )}
                        />
                        <span className="truncate">{item.label}</span>
                        {isActive && (
                          <span className="ml-auto size-1 rounded-full bg-accent/80" aria-hidden="true" />
                        )}
                      </>
                    )}
                  </NavLink>
                );
              })}
            </div>
          </div>
        ))}
      </nav>

      <div className="shrink-0 space-y-2 border-t border-line p-2.5">
        <div className="flex items-center justify-between gap-2 px-1">
          <span className="eyebrow">{zh.theme.label}</span>
          <ThemeToggle />
        </div>

        {auth.warning && (
          <div className="rounded-[4px] border border-[color-mix(in_srgb,var(--warn)_32%,transparent)] bg-warn-soft px-2 py-1.5 text-[10px] leading-relaxed text-warn-ink">
            {auth.warning}
          </div>
        )}

        <div className="flex items-center gap-2 rounded-[4px] border border-line bg-[color-mix(in_srgb,var(--panel-2)_50%,transparent)] px-2 py-2">
          {intranetMode ? (
            <>
              <span
                aria-hidden="true"
                className="flex size-6 shrink-0 items-center justify-center rounded-full border border-[color-mix(in_srgb,var(--accent)_30%,transparent)] bg-accent-soft text-accent-ink"
              >
                <PlugZap size={11} strokeWidth={1.9} />
              </span>
              <div className="min-w-0 flex-1">
                <div className="truncate text-[11.5px] font-medium leading-tight text-ink">
                  {zh.auth.intranetMode}
                </div>
                <div className="mono mt-0.5 truncate text-[10px] tracking-[0.04em] text-faint">
                  {roleLabel} · {zh.auth.intranetHint}
                </div>
              </div>
              <span
                className="size-1.5 shrink-0 rounded-full bg-ok"
                title={zh.auth.intranetHint}
                aria-label={zh.auth.intranetHint}
              />
            </>
          ) : (
            <>
              <span
                aria-hidden="true"
                className="mono flex size-6 shrink-0 items-center justify-center rounded-full border border-[color-mix(in_srgb,var(--accent)_28%,transparent)] bg-accent-soft text-[10px] font-medium text-accent-ink"
              >
                {initials}
              </span>
              <div className="min-w-0 flex-1">
                <div className="truncate text-[11.5px] font-medium leading-tight text-ink">
                  {displayName}
                </div>
                <div className="mono mt-0.5 truncate text-[10px] tracking-[0.04em] text-faint">
                  {roleLabel} · {auth.user?.role ?? '—'}
                </div>
              </div>
              <button
                type="button"
                onClick={() => void onLogout()}
                title={zh.auth.logout}
                aria-label={zh.auth.logout}
                className="inline-flex size-6 shrink-0 items-center justify-center rounded-[3px] text-faint transition-colors duration-[140ms] hover:bg-panel2 hover:text-ink"
              >
                <LogOut size={13} strokeWidth={1.8} />
              </button>
            </>
          )}
        </div>

        <div className="mono flex items-center justify-between px-1 text-[10px] text-faint">
          <span className="truncate">
            {auth.meta?.version ? `v${auth.meta.version}` : 'v—'}
            {auth.isDemo ? ` · ${zh.app.demo}` : ''}
          </span>
          <span>{zh.app.singleInstance}</span>
        </div>
      </div>
    </div>
  );
}
