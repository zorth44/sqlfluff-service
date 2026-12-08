import { useEffect, useId, useMemo, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { Command } from 'cmdk';
import {
  FileText,
  Layers,
  Link2,
  ListChecks,
  Moon,
  Pause,
  Play,
  Search,
  Sun,
} from 'lucide-react';
import { Dialog } from '@/components/ui/Dialog';
import { useToast } from '@/components/ui/Toast';
import { NAV_GROUPS, type NavItem } from '@/components/shell/nav';
import { useLivePause, useSearch } from '@/api/queries';
import { useAuth } from '@/auth/AuthProvider';
import { useTheme } from '@/lib/theme';
import { useDebouncedValue, useLocalStorageState } from '@/lib/hooks';
import { copyCurrentUrl } from '@/lib/clipboard';
import { zh } from '@/i18n/zh-CN';
import { cn } from '@/lib/cn';

const RECENT_STORAGE_KEY = 'ops.recent-pages';

export interface CommandPaletteProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
}

interface PaletteAction {
  id: string;
  label: string;
  hint: string;
  icon: typeof Sun;
  run: () => void | Promise<void>;
}

export function CommandPalette({ open, onOpenChange }: CommandPaletteProps) {
  const navigate = useNavigate();
  const auth = useAuth();
  const { theme, toggleTheme } = useTheme();
  const { paused, togglePaused } = useLivePause();
  const { toast } = useToast();
  const baseId = useId();
  const titleId = `${baseId}-palette-title`;

  const [query, setQuery] = useState('');
  const [recent, setRecent] = useLocalStorageState<string[]>(RECENT_STORAGE_KEY, []);
  const debounced = useDebouncedValue(open ? query.trim() : '', 180);
  const { data: searchData, isFetching } = useSearch(debounced);

  useEffect(() => {
    if (open) setQuery('');
  }, [open]);

  const allowedGroups = useMemo(
    () =>
      NAV_GROUPS.map((group) => ({
        ...group,
        items: group.items.filter((item) => auth.hasPermission(item.permission)),
      })).filter((group) => group.items.length > 0),
    [auth],
  );

  const allItems = useMemo(() => allowedGroups.flatMap((group) => group.items), [allowedGroups]);
  const normalizedQuery = query.trim().toLowerCase();

  const matchesNav = (item: NavItem) =>
    normalizedQuery.length === 0 ||
    item.label.toLowerCase().includes(normalizedQuery) ||
    item.to.toLowerCase().includes(normalizedQuery);

  const navGroups = allowedGroups
    .map((group) => ({ ...group, items: group.items.filter(matchesNav) }))
    .filter((group) => group.items.length > 0);

  const actions: PaletteAction[] = [
    {
      id: 'theme',
      label: zh.overlay.palette.themeAction,
      hint: theme === 'graphite' ? zh.theme.porcelain : zh.theme.graphite,
      icon: theme === 'graphite' ? Sun : Moon,
      run: toggleTheme,
    },
    {
      id: 'pause',
      label: paused ? zh.overlay.palette.resumeAction : zh.overlay.palette.pauseAction,
      hint: paused ? zh.overlay.palette.resumeHint : zh.overlay.palette.pauseHint,
      icon: paused ? Play : Pause,
      run: togglePaused,
    },
    {
      id: 'copy-link',
      label: zh.overlay.palette.copyLinkAction,
      hint: zh.common.copyLink,
      icon: Link2,
      run: async () => {
        const ok = await copyCurrentUrl();
        toast({
          variant: ok ? 'success' : 'error',
          title: ok ? zh.toast.copied : zh.toast.copyFailed,
        });
      },
    },
  ];
  const visibleActions = actions.filter(
    (action) =>
      normalizedQuery.length === 0 || action.label.toLowerCase().includes(normalizedQuery),
  );

  const byPath = useMemo(() => new Map(allItems.map((item) => [item.to, item])), [allItems]);
  const recentItems = normalizedQuery
    ? []
    : recent
        .map((path) => byPath.get(path))
        .filter((item): item is NavItem => Boolean(item))
        .slice(0, 4);

  const showSearch = debounced.length >= 2;
  const jobs = searchData?.jobs ?? [];
  const tasks = searchData?.tasks ?? [];
  const products = searchData?.products ?? [];
  const hasSearchResults = jobs.length + tasks.length + products.length > 0;

  const close = () => onOpenChange(false);

  const go = (to: string) => {
    setRecent((previous) => [to, ...previous.filter((path) => path !== to)].slice(0, 6));
    close();
    navigate(to);
  };

  const runAction = (action: PaletteAction) => {
    close();
    void action.run();
  };

  const nothingMatches =
    navGroups.length === 0 &&
    visibleActions.length === 0 &&
    !showSearch &&
    normalizedQuery.length > 0;

  return (
    <Dialog
      open={open}
      onOpenChange={onOpenChange}
      labelledBy={titleId}
      className="max-w-[560px]"
      closeOnScrim
      closeOnEscape
    >
      <h2 id={titleId} className="sr-only">
        {zh.overlay.commandPalette}
      </h2>

      <Command
        shouldFilter={false}
        loop
        label={zh.overlay.commandPalette}
        className="flex max-h-[min(70vh,540px)] min-h-0 flex-col"
      >
        <div className="flex shrink-0 items-center gap-2.5 border-b border-line px-3.5">
          <Search size={14} strokeWidth={1.9} className="shrink-0 text-faint" aria-hidden="true" />
          <Command.Input
            value={query}
            onValueChange={setQuery}
            autoFocus
            data-autofocus
            spellCheck={false}
            placeholder={zh.overlay.commandHint}
            aria-label={zh.overlay.commandHint}
            className="h-11 min-w-0 flex-1 bg-transparent text-[13px] text-ink outline-none placeholder:text-faint"
          />
          {showSearch && isFetching && (
            <span className="mono shrink-0 animate-pulse text-[10px] text-faint">
              {zh.overlay.palette.searching}
            </span>
          )}
          <span className="kbd shrink-0">Esc</span>
        </div>

        <Command.List className="min-h-0 flex-1 overflow-y-auto p-1.5">
          {navGroups.map((group) => (
            <Command.Group key={group.key} heading={`${group.label} · ${group.en}`}>
              {group.items.map((item) => {
                const Icon = item.icon;
                return (
                  <Command.Item
                    key={item.to}
                    value={`nav-${item.key}`}
                    onSelect={() => go(item.to)}
                  >
                    <Icon size={13} strokeWidth={1.8} className="shrink-0 text-faint" />
                    <span className="min-w-0 flex-1 truncate">{item.label}</span>
                    <span className="mono shrink-0 text-[10px] text-faint">{item.to}</span>
                  </Command.Item>
                );
              })}
            </Command.Group>
          ))}

          {showSearch && (
            <Command.Group heading={zh.overlay.palette.search}>
              {jobs.length > 0 && (
                <>
                  <div className="px-3 pb-1 pt-1 text-[10px] uppercase tracking-[0.1em] text-faint">
                    {zh.overlay.palette.jobs}
                  </div>
                  {jobs.map((job) => (
                    <Command.Item
                      key={job.job_id}
                      value={`job-${job.job_id}`}
                      onSelect={() => go(`/jobs/${encodeURIComponent(job.job_id)}`)}
                    >
                      <ListChecks size={13} strokeWidth={1.8} className="shrink-0 text-faint" />
                      <span className="mono min-w-0 flex-1 truncate text-[11px]">
                        {job.job_id}
                      </span>
                      <span className="min-w-0 max-w-[140px] truncate text-[10px] text-faint">
                        {job.product_name}
                      </span>
                      <span className="mono shrink-0 text-[10px] text-faint">{job.status}</span>
                    </Command.Item>
                  ))}
                </>
              )}

              {tasks.length > 0 && (
                <>
                  <div className="px-3 pb-1 pt-1 text-[10px] uppercase tracking-[0.1em] text-faint">
                    {zh.overlay.palette.tasks}
                  </div>
                  {tasks.map((task) => (
                    <Command.Item
                      key={task.task_id}
                      value={`task-${task.task_id}`}
                      onSelect={() =>
                        go(`/jobs/${encodeURIComponent(task.job_id)}?task=${task.task_id}`)
                      }
                    >
                      <FileText size={13} strokeWidth={1.8} className="shrink-0 text-faint" />
                      <span className="mono min-w-0 flex-1 truncate text-[11px]">
                        {task.task_id}
                      </span>
                      <span className="min-w-0 max-w-[160px] truncate text-[10px] text-faint">
                        {task.file_name ?? '—'}
                      </span>
                    </Command.Item>
                  ))}
                </>
              )}

              {products.length > 0 && (
                <>
                  <div className="px-3 pb-1 pt-1 text-[10px] uppercase tracking-[0.1em] text-faint">
                    {zh.overlay.palette.products}
                  </div>
                  {products.map((product) => (
                    <Command.Item
                      key={product.value}
                      value={`product-${product.value}`}
                      onSelect={() =>
                        go(`/jobs?product_name=${encodeURIComponent(product.value)}`)
                      }
                    >
                      <Layers size={13} strokeWidth={1.8} className="shrink-0 text-faint" />
                      <span className="min-w-0 flex-1 truncate">{product.value}</span>
                      <span className="tnum shrink-0 text-[10px] text-faint">{product.count}</span>
                    </Command.Item>
                  ))}
                </>
              )}

              {!hasSearchResults && !isFetching && (
                <div className="px-3 py-6 text-center text-[11px] text-faint">
                  {zh.overlay.palette.noResults}
                </div>
              )}
            </Command.Group>
          )}

          {visibleActions.length > 0 && (
            <Command.Group heading={zh.overlay.palette.actions}>
              {visibleActions.map((action) => {
                const Icon = action.icon;
                return (
                  <Command.Item
                    key={action.id}
                    value={`action-${action.id}`}
                    onSelect={() => runAction(action)}
                  >
                    <Icon size={13} strokeWidth={1.8} className="shrink-0 text-faint" />
                    <span className="min-w-0 flex-1 truncate">{action.label}</span>
                    <span className="shrink-0 text-[10px] text-faint">{action.hint}</span>
                  </Command.Item>
                );
              })}
            </Command.Group>
          )}

          {recentItems.length > 0 && (
            <Command.Group heading={zh.overlay.palette.recent}>
              {recentItems.map((item) => {
                const Icon = item.icon;
                return (
                  <Command.Item
                    key={`recent-${item.to}`}
                    value={`recent-${item.key}`}
                    onSelect={() => go(item.to)}
                  >
                    <Icon size={13} strokeWidth={1.8} className="shrink-0 text-faint" />
                    <span className="min-w-0 flex-1 truncate">{item.label}</span>
                    <span className="mono shrink-0 text-[10px] text-faint">{item.to}</span>
                  </Command.Item>
                );
              })}
            </Command.Group>
          )}

          {normalizedQuery.length === 1 && (
            <div className="px-3 py-3 text-[10px] text-faint">
              {zh.overlay.palette.searchHint}
            </div>
          )}

          {nothingMatches && (
            <div className="px-3 py-8 text-center text-[12px] text-faint">
              {zh.overlay.commandEmpty}
            </div>
          )}
        </Command.List>

        <div className="flex shrink-0 items-center justify-between border-t border-line px-3 py-2">
          <span className="text-[10px] text-faint">{zh.overlay.palette.keyboardHint}</span>
          <span className={cn('mono text-[10px] tracking-[0.02em] text-faint')}>
            {zh.overlay.palette.kbdHint}
          </span>
        </div>
      </Command>
    </Dialog>
  );
}
