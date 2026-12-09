import type { LucideIcon } from 'lucide-react';
import {
  Activity,
  AlertTriangle,
  ChartLine,
  DatabaseZap,
  GitCompareArrows,
  HeartPulse,
  Layers,
  ListChecks,
  ListTree,
  MonitorPlay,
  PlugZap,
  ScanSearch,
  ScrollText,
  ShieldCheck,
  SlidersHorizontal,
  SquareTerminal,
  Users,
} from 'lucide-react';
import { zh } from '@/i18n/zh-CN';
import type { AuthMode, Permission } from '@/api/types';

export interface NavItem {
  key: string;
  label: string;
  to: string;
  icon: LucideIcon;
  permission: Permission;
  end?: boolean;
  /** Account management is meaningless when `auth_mode=none`. */
  hideInIntranet?: boolean;
}

export interface NavGroup {
  key: keyof typeof zh.nav.groups;
  label: string;
  en: string;
  items: NavItem[];
}

export const NAV_GROUPS: NavGroup[] = [
  {
    key: 'pulse',
    label: zh.nav.groups.pulse.label,
    en: zh.nav.groups.pulse.en,
    items: [
      { key: 'overview', label: zh.nav.overview, to: '/', icon: Activity, permission: 'read.core', end: true },
      { key: 'wall', label: zh.nav.wall, to: '/wall', icon: MonitorPlay, permission: 'read.core' },
    ],
  },
  {
    key: 'flow',
    label: zh.nav.groups.flow.label,
    en: zh.nav.groups.flow.en,
    items: [
      { key: 'queue', label: zh.nav.queue, to: '/queue', icon: Layers, permission: 'read.core' },
      { key: 'jobs', label: zh.nav.jobs, to: '/jobs', icon: ListChecks, permission: 'read.core' },
      { key: 'failures', label: zh.nav.failures, to: '/failures', icon: AlertTriangle, permission: 'read.core' },
    ],
  },
  {
    key: 'quality',
    label: zh.nav.groups.quality.label,
    en: zh.nav.groups.quality.en,
    items: [
      { key: 'analytics', label: zh.nav.analytics, to: '/quality/analytics', icon: ChartLine, permission: 'read.core' },
      { key: 'diff', label: zh.nav.diff, to: '/quality/diff', icon: GitCompareArrows, permission: 'read.core' },
      { key: 'rules', label: zh.nav.rules, to: '/quality/rules', icon: ListTree, permission: 'read.core' },
    ],
  },
  {
    key: 'trust',
    label: zh.nav.groups.trust.label,
    en: zh.nav.groups.trust.en,
    items: [
      { key: 'integrity', label: zh.nav.integrity, to: '/trust/integrity', icon: ShieldCheck, permission: 'read.core' },
      { key: 'instances', label: zh.nav.instances, to: '/instances', icon: HeartPulse, permission: 'read.core' },
    ],
  },
  {
    key: 'tools',
    label: zh.nav.groups.tools.label,
    en: zh.nav.groups.tools.en,
    items: [
      { key: 'playground', label: zh.nav.playground, to: '/tools/playground', icon: SquareTerminal, permission: 'tools.playground' },
      { key: 'explorer', label: zh.nav.explorer, to: '/tools/explorer', icon: ScanSearch, permission: 'read.core' },
    ],
  },
  {
    key: 'integration',
    label: zh.nav.groups.integration.label,
    en: zh.nav.groups.integration.en,
    items: [
      { key: 'datasources', label: zh.nav.datasources, to: '/settings/datasources', icon: DatabaseZap, permission: 'read.core' },
      { key: 'services', label: zh.nav.services, to: '/services', icon: PlugZap, permission: 'read.core' },
    ],
  },
  {
    key: 'admin',
    label: zh.nav.groups.admin.label,
    en: zh.nav.groups.admin.en,
    items: [
      { key: 'audit', label: zh.nav.audit, to: '/trust/audit', icon: ScrollText, permission: 'admin.audit' },
      { key: 'users', label: zh.nav.users, to: '/settings/users', icon: Users, permission: 'admin.users', hideInIntranet: true },
      { key: 'thresholds', label: zh.nav.thresholds, to: '/settings/thresholds', icon: SlidersHorizontal, permission: 'admin.settings' },
    ],
  },
];

/**
 * Permission + auth-mode projection of the rail. Shared by the Rail and the
 * command palette so both hide `用户管理` when the console runs with
 * `auth_mode=none` (zero-login intranet mode).
 */
export function filterNavGroups(
  groups: NavGroup[],
  hasPermission: (permission: Permission) => boolean,
  authMode: AuthMode,
): NavGroup[] {
  return groups
    .map((group) => ({
      ...group,
      items: group.items.filter(
        (item) =>
          hasPermission(item.permission) &&
          !(authMode === 'none' && item.hideInIntranet),
      ),
    }))
    .filter((group) => group.items.length > 0);
}
