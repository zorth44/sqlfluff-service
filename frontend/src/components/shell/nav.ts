import type { LucideIcon } from 'lucide-react';
import {
  Activity,
  AlertTriangle,
  ChartLine,
  GitCompareArrows,
  HeartPulse,
  Layers,
  ListChecks,
  ListTree,
  MonitorPlay,
  ScrollText,
  ShieldCheck,
  SlidersHorizontal,
  SquareTerminal,
  Users,
} from 'lucide-react';
import { zh } from '@/i18n/zh-CN';
import type { Permission } from '@/api/types';

export interface NavItem {
  key: string;
  label: string;
  to: string;
  icon: LucideIcon;
  permission: Permission;
  end?: boolean;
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
    ],
  },
  {
    key: 'admin',
    label: zh.nav.groups.admin.label,
    en: zh.nav.groups.admin.en,
    items: [
      { key: 'audit', label: zh.nav.audit, to: '/trust/audit', icon: ScrollText, permission: 'admin.audit' },
      { key: 'users', label: zh.nav.users, to: '/settings/users', icon: Users, permission: 'admin.users' },
      { key: 'thresholds', label: zh.nav.thresholds, to: '/settings/thresholds', icon: SlidersHorizontal, permission: 'admin.settings' },
    ],
  },
];
