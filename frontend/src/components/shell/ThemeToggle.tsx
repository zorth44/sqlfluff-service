import type { ReactNode } from 'react';
import { useTheme } from '@/lib/theme';
import { cn } from '@/lib/cn';
import { zh } from '@/i18n/zh-CN';
import { Moon, Sun } from 'lucide-react';

/** Compact two-state theme switch. Persisted by ThemeProvider. */
export function ThemeToggle({ className }: { className?: string }) {
  const { theme, setTheme } = useTheme();
  return (
    <div
      role="group"
      aria-label={zh.theme.label}
      className={cn(
        'inline-flex items-center gap-0.5 rounded-[5px] border border-line bg-panel2 p-0.5',
        className,
      )}
    >
      <ThemeOption
        active={theme === 'graphite'}
        label={zh.theme.graphite}
        hint={zh.a11y.themeGraphite}
        onClick={() => setTheme('graphite')}
      >
        <Moon size={12} strokeWidth={1.8} />
      </ThemeOption>
      <ThemeOption
        active={theme === 'porcelain'}
        label={zh.theme.porcelain}
        hint={zh.a11y.themePorcelain}
        onClick={() => setTheme('porcelain')}
      >
        <Sun size={12} strokeWidth={1.8} />
      </ThemeOption>
    </div>
  );
}

function ThemeOption({
  active,
  label,
  hint,
  onClick,
  children,
}: {
  active: boolean;
  label: string;
  hint: string;
  onClick: () => void;
  children: ReactNode;
}) {
  return (
    <button
      type="button"
      title={hint}
      aria-label={`${label} · ${hint}`}
      aria-pressed={active}
      onClick={onClick}
      className={cn(
        'inline-flex h-[22px] items-center gap-1 rounded-[3px] px-1.5 text-[10px] transition-colors duration-[140ms]',
        active
          ? 'bg-panel text-ink shadow-[0_0_0_1px_var(--line-strong)]'
          : 'text-faint hover:text-muted',
      )}
    >
      {children}
      <span className="hidden xl:inline">{label}</span>
    </button>
  );
}
