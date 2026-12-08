import { useState } from 'react';
import { z } from 'zod';
import {
  AlertTriangle,
  Check,
  Copy,
  KeyRound,
  Pencil,
  Plus,
  Search,
  UserPlus,
  Users,
} from 'lucide-react';
import type { OpsUser, Role } from '@/api/types';
import {
  useCreateUser,
  useResetUserPassword,
  useUpdateUser,
  useUsers,
} from '@/api/queries';
import { OpsApiError } from '@/api/client';
import { useUrlFilters } from '@/lib/urlState';
import { useDebouncedValue } from '@/lib/hooks';
import { zh } from '@/i18n/zh-CN';
import { formatDateTime } from '@/lib/time';
import { copyText } from '@/lib/clipboard';
import { Badge, type BadgeTone } from '@/components/ui/Badge';
import { Button } from '@/components/ui/Button';
import { Card } from '@/components/ui/Card';
import { Dialog } from '@/components/ui/Dialog';
import { EmptyState } from '@/components/ui/EmptyState';
import { Input } from '@/components/ui/Input';
import { Select } from '@/components/ui/Select';
import { SkeletonRows } from '@/components/ui/Skeleton';
import { useToast } from '@/components/ui/Toast';
import { FilterBar } from '@/components/data/FilterBar';
import { Pagination } from '@/components/data/Pagination';
import { FreshnessBadge } from '@/components/shell/FreshnessBadge';

const copy = {
  eyebrow: 'ADMIN · 用户与角色',
  title: '用户管理',
  description: '控制台账号、角色与认证来源；一次性密码仅在重置时显示。',
  add: '新建用户',
  createTitle: '新建用户',
  editTitle: '编辑用户',
  resetTitle: '一次性密码重置',
  username: '用户名',
  displayName: '显示名称',
  password: '初始密码',
  role: '角色',
  authSource: '认证来源',
  active: '状态',
  activeOn: '启用',
  activeOff: '停用',
  lastLogin: '最近登录',
  createdAt: '创建时间',
  actions: '操作',
  edit: '编辑',
  reset: '重置密码',
  never: '从未',
  searchPlaceholder: '搜索用户名或显示名称',
  allRoles: '全部角色',
  allStates: '全部状态',
  enabled: '启用',
  disabled: '停用',
  local: '本地',
  proxy: '代理',
  noUsers: '没有匹配的用户',
  noUsersHint: '调整搜索或筛选条件后重试。',
  loadFailed: '用户列表加载失败',
  retry: '重试',
  createFailed: '创建用户失败',
  updateFailed: '更新用户失败',
  created: '用户已创建',
  updated: '用户已更新',
  save: '保存',
  saving: '保存中…',
  cancel: '取消',
  close: '关闭',
  usernameRequired: '请输入用户名。',
  usernameLength: '用户名至少 3 个字符。',
  usernamePattern: '仅允许字母、数字、点、下划线、连字符。',
  displayRequired: '请输入显示名称。',
  passwordLength: '密码至少 8 位。',
  resetConfirm: '确认重置',
  resetting: '重置中…',
  resetHint: '重置后该用户必须使用一次性密码登录，并被要求修改密码。',
  resetWarning: '一次性密码仅显示一次，关闭后无法再次查看。',
  resetDone: '密码已重置',
  resetFailed: '密码重置失败',
  copyPassword: '复制密码',
  copied: '已复制',
  copyFailed: '复制失败，请手动选择文本',
  user: '用户',
  roleHint: '角色决定权限边界：查看者只读，操作员可执行受控操作，管理员可管理控制台。',
  activeHint: '停用后该用户无法登录，但账号与审计记录保留。',
  authNote: '认证来源由账号创建方式决定，无法在前端修改。',
  resetTarget: (username: string) => `为「${username}」生成一次性密码`,
  resetConsequence1: '现有密码立即失效。',
  resetConsequence2: '用户下次登录后必须修改密码。',
  resetConsequence3: '本次操作会写入审计日志。',
  total: (count: number) => `共 ${count} 个账号`,
};

const usersSchema = z.object({
  page: z.coerce.number().int().min(1).default(1),
  page_size: z.coerce.number().int().min(10).max(100).default(50),
  text: z.string().default(''),
  role: z.enum(['', 'viewer', 'operator', 'admin']).default(''),
  active: z.enum(['', '1', '0']).default(''),
});

const ROLE_OPTIONS = [
  { value: 'viewer', label: zh.auth.roles.viewer },
  { value: 'operator', label: zh.auth.roles.operator },
  { value: 'admin', label: zh.auth.roles.admin },
];

const FILTER_ROLE_OPTIONS = [{ value: '', label: copy.allRoles }, ...ROLE_OPTIONS];

const ROLE_TONE: Record<Role, BadgeTone> = {
  viewer: 'neutral',
  operator: 'accent',
  admin: 'warn',
};

const createSchema = z.object({
  username: z
    .string()
    .trim()
    .min(1, copy.usernameRequired)
    .min(3, copy.usernameLength)
    .max(64, '用户名最多 64 个字符。')
    .regex(/^[a-zA-Z0-9._-]+$/, copy.usernamePattern),
  display_name: z.string().trim().min(1, copy.displayRequired).max(80, '显示名称最多 80 个字符。'),
  password: z.string().min(8, copy.passwordLength).max(128, '密码最多 128 位。'),
  role: z.enum(['viewer', 'operator', 'admin']),
});

const editSchema = z.object({
  display_name: z.string().trim().min(1, copy.displayRequired).max(80, '显示名称最多 80 个字符。'),
  role: z.enum(['viewer', 'operator', 'admin']),
  is_active: z.boolean(),
});

type CreateForm = z.infer<typeof createSchema>;
type EditForm = z.infer<typeof editSchema>;

const EMPTY_CREATE: CreateForm = {
  username: '',
  display_name: '',
  password: '',
  role: 'viewer',
};

function errorText(error: unknown): string {
  if (error instanceof OpsApiError) {
    const known = zh.errors[error.code as keyof typeof zh.errors];
    return typeof known === 'string' ? known : error.message;
  }
  return error instanceof Error ? error.message : zh.errors.UNKNOWN;
}

const ROLE_LABEL: Record<string, string> = {
  viewer: zh.auth.roles.viewer,
  operator: zh.auth.roles.operator,
  admin: zh.auth.roles.admin,
};

function roleLabel(role: Role | string): string {
  return ROLE_LABEL[role] ?? role;
}

export default function UsersPage() {
  const { value: filters, setValue: setFilters } = useUrlFilters(usersSchema);
  const { toast } = useToast();
  const debouncedText = useDebouncedValue(filters.text, 200);

  const users = useUsers({
    page: filters.page,
    page_size: filters.page_size,
    text: debouncedText.trim() || undefined,
    role: filters.role || undefined,
    is_active: filters.active === '' ? undefined : filters.active === '1',
  });

  const createUser = useCreateUser();
  const updateUser = useUpdateUser();
  const resetPassword = useResetUserPassword();

  const [createOpen, setCreateOpen] = useState(false);
  const [createForm, setCreateForm] = useState<CreateForm>(EMPTY_CREATE);
  const [createErrors, setCreateErrors] = useState<Partial<Record<keyof CreateForm, string>>>({});
  const [createServerError, setCreateServerError] = useState<string | null>(null);

  const [editing, setEditing] = useState<OpsUser | null>(null);
  const [editForm, setEditForm] = useState<EditForm>({
    display_name: '',
    role: 'viewer',
    is_active: true,
  });
  const [editErrors, setEditErrors] = useState<Partial<Record<keyof EditForm, string>>>({});
  const [editServerError, setEditServerError] = useState<string | null>(null);

  const [resetTarget, setResetTarget] = useState<OpsUser | null>(null);
  const [otp, setOtp] = useState<string | null>(null);
  const [otpCopied, setOtpCopied] = useState(false);
  const [resetError, setResetError] = useState<string | null>(null);

  const rows = users.data?.items ?? [];

  const openCreate = () => {
    setCreateForm(EMPTY_CREATE);
    setCreateErrors({});
    setCreateServerError(null);
    setCreateOpen(true);
  };

  const submitCreate = () => {
    const parsed = createSchema.safeParse(createForm);
    if (!parsed.success) {
      const errors: Partial<Record<keyof CreateForm, string>> = {};
      for (const issue of parsed.error.issues) {
        const key = issue.path[0] as keyof CreateForm;
        if (key && !errors[key]) errors[key] = issue.message;
      }
      setCreateErrors(errors);
      return;
    }
    setCreateErrors({});
    setCreateServerError(null);
    createUser.mutate(parsed.data, {
      onSuccess: (user) => {
        toast({ title: copy.created, description: user.username, variant: 'success' });
        setCreateOpen(false);
      },
      onError: (error) => setCreateServerError(errorText(error)),
    });
  };

  const openEdit = (user: OpsUser) => {
    setEditing(user);
    setEditForm({
      display_name: user.display_name,
      role: user.role,
      is_active: user.is_active,
    });
    setEditErrors({});
    setEditServerError(null);
  };

  const submitEdit = () => {
    if (!editing) return;
    const parsed = editSchema.safeParse(editForm);
    if (!parsed.success) {
      const errors: Partial<Record<keyof EditForm, string>> = {};
      for (const issue of parsed.error.issues) {
        const key = issue.path[0] as keyof EditForm;
        if (key && !errors[key]) errors[key] = issue.message;
      }
      setEditErrors(errors);
      return;
    }
    setEditErrors({});
    setEditServerError(null);
    updateUser.mutate(
      { id: editing.id, body: parsed.data },
      {
        onSuccess: (user) => {
          toast({ title: copy.updated, description: user.username, variant: 'success' });
          setEditing(null);
        },
        onError: (error) => setEditServerError(errorText(error)),
      },
    );
  };

  const openReset = (user: OpsUser) => {
    setResetTarget(user);
    setOtp(null);
    setOtpCopied(false);
    setResetError(null);
    resetPassword.reset();
  };

  const closeReset = () => {
    if (resetPassword.isPending) return;
    setResetTarget(null);
    setOtp(null);
    setResetError(null);
    resetPassword.reset();
  };

  const confirmReset = () => {
    if (!resetTarget) return;
    setResetError(null);
    resetPassword.mutate(resetTarget.id, {
      onSuccess: (result) => {
        setOtp(result.password);
        toast({ title: copy.resetDone, description: resetTarget.username, variant: 'success' });
      },
      onError: (error) => setResetError(errorText(error)),
    });
  };

  const copyOtp = async () => {
    if (!otp) return;
    const ok = await copyText(otp);
    if (!ok) {
      toast({ title: copy.copyFailed, variant: 'error' });
      return;
    }
    setOtpCopied(true);
    toast({ title: copy.copied, variant: 'success' });
    window.setTimeout(() => setOtpCopied(false), 1_400);
  };

  return (
    <div className="page">
      <div className="page-header flex-wrap">
        <div className="min-w-0">
          <div className="eyebrow">{copy.eyebrow}</div>
          <h1 className="page-title">{copy.title}</h1>
          <p className="page-desc">{copy.description}</p>
        </div>
        <div className="flex shrink-0 flex-wrap items-center gap-2">
          <FreshnessBadge freshness={users.data?.freshness} tier="T3" />
          <Button
            variant="primary"
            leadingIcon={<UserPlus size={13} strokeWidth={1.9} />}
            onClick={openCreate}
          >
            {copy.add}
          </Button>
        </div>
      </div>

      <FilterBar>
        <Input
          value={filters.text}
          onChange={(event) => setFilters({ text: event.target.value })}
          placeholder={copy.searchPlaceholder}
          aria-label={copy.searchPlaceholder}
          leading={<Search size={12} strokeWidth={1.8} />}
          containerClassName="w-[250px]"
        />
        <Select
          value={filters.role}
          onChange={(event) => setFilters({ role: event.target.value as typeof filters.role })}
          options={FILTER_ROLE_OPTIONS}
          aria-label={copy.role}
          containerClassName="w-[128px]"
        />
        <Select
          value={filters.active}
          onChange={(event) => setFilters({ active: event.target.value as typeof filters.active })}
          options={[
            { value: '', label: copy.allStates },
            { value: '1', label: copy.enabled },
            { value: '0', label: copy.disabled },
          ]}
          aria-label={copy.active}
          containerClassName="w-[118px]"
        />
        <span className="ml-auto tnum text-[10px] text-faint">{copy.total(users.data?.total ?? 0)}</span>
      </FilterBar>

      <Card className="mt-4 overflow-hidden">
        <div className="overflow-x-auto">
          {users.isPending ? (
            <div className="p-4">
              <SkeletonRows rows={8} />
            </div>
          ) : users.isError ? (
            <EmptyState
              icon={<AlertTriangle size={15} strokeWidth={1.7} />}
              title={copy.loadFailed}
              description={errorText(users.error)}
              action={
                <Button variant="secondary" size="sm" onClick={() => void users.refetch()}>
                  {copy.retry}
                </Button>
              }
            />
          ) : rows.length === 0 ? (
            <EmptyState
              compact
              icon={<Users size={15} strokeWidth={1.7} />}
              title={copy.noUsers}
              description={copy.noUsersHint}
              action={
                <Button
                  variant="secondary"
                  size="sm"
                  leadingIcon={<Plus size={11} strokeWidth={2} />}
                  onClick={openCreate}
                >
                  {copy.add}
                </Button>
              }
            />
          ) : (
            <table className="data-table">
              <thead>
                <tr>
                  <th>{copy.username}</th>
                  <th>{copy.displayName}</th>
                  <th>{copy.role}</th>
                  <th>{copy.authSource}</th>
                  <th>{copy.active}</th>
                  <th>{copy.lastLogin}</th>
                  <th>{copy.createdAt}</th>
                  <th className="text-right">{copy.actions}</th>
                </tr>
              </thead>
              <tbody>
                {rows.map((user) => (
                  <tr key={user.id}>
                    <td>
                      <span className="mono text-[11px] text-ink">{user.username}</span>
                      {user.must_change_password && (
                        <Badge tone="warn" size="sm" className="ml-1.5">
                          需改密
                        </Badge>
                      )}
                    </td>
                    <td>
                      <span className="block max-w-[220px] truncate text-[11.5px] text-ink" title={user.display_name}>
                        {user.display_name}
                      </span>
                    </td>
                    <td>
                      <Badge tone={ROLE_TONE[user.role]} size="sm" dot>
                        {roleLabel(user.role)}
                      </Badge>
                    </td>
                    <td>
                      <Badge tone="neutral" size="sm" mono>
                        {user.auth_source === 'local'
                          ? copy.local
                          : user.auth_source === 'proxy'
                            ? copy.proxy
                            : user.auth_source}
                      </Badge>
                    </td>
                    <td>
                      <Badge tone={user.is_active ? 'ok' : 'muted'} size="sm" dot>
                        {user.is_active ? copy.activeOn : copy.activeOff}
                      </Badge>
                    </td>
                    <td>
                      <span className="mono tnum whitespace-nowrap text-[10.5px] text-muted">
                        {user.last_login_at ? formatDateTime(user.last_login_at, { includeZone: true }) : copy.never}
                      </span>
                    </td>
                    <td>
                      <span className="mono tnum whitespace-nowrap text-[10px] text-faint">
                        {formatDateTime(user.created_at, { includeZone: true })}
                      </span>
                    </td>
                    <td>
                      <div className="flex items-center justify-end gap-1">
                        <Button
                          variant="ghost"
                          size="sm"
                          leadingIcon={<Pencil size={10} strokeWidth={1.9} />}
                          onClick={() => openEdit(user)}
                        >
                          {copy.edit}
                        </Button>
                        <Button
                          variant="ghost"
                          size="sm"
                          leadingIcon={<KeyRound size={10} strokeWidth={1.9} />}
                          onClick={() => openReset(user)}
                        >
                          {copy.reset}
                        </Button>
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </div>
        <div className="border-t border-line px-4">
          <Pagination
            page={filters.page}
            pageSize={filters.page_size}
            total={users.data?.total ?? 0}
            hasNext={users.data?.has_next}
            onPageChange={(page) => setFilters({ page })}
            onPageSizeChange={(pageSize) => setFilters({ page_size: pageSize })}
            className="px-0"
          />
        </div>
      </Card>

      <Dialog
        open={createOpen}
        onOpenChange={(open) => {
          if (!open && !createUser.isPending) setCreateOpen(false);
        }}
        labelledBy="create-user-title"
        closeOnScrim={!createUser.isPending}
        closeOnEscape={!createUser.isPending}
        className="max-w-[500px]"
      >
        <div className="shrink-0 border-b border-line px-5 py-4">
          <div className="eyebrow">NEW ACCOUNT</div>
          <h2 id="create-user-title" className="mt-1 text-[14px] font-semibold text-ink">
            {copy.createTitle}
          </h2>
        </div>
        <div className="min-h-0 flex-1 space-y-3 overflow-y-auto px-5 py-4">
          <Input
            label={copy.username}
            value={createForm.username}
            onChange={(event) => {
              setCreateForm((previous) => ({ ...previous, username: event.target.value }));
              setCreateErrors((previous) => ({ ...previous, username: undefined }));
            }}
            error={createErrors.username}
            mono
            autoComplete="off"
            spellCheck={false}
            required
          />
          <Input
            label={copy.displayName}
            value={createForm.display_name}
            onChange={(event) => {
              setCreateForm((previous) => ({ ...previous, display_name: event.target.value }));
              setCreateErrors((previous) => ({ ...previous, display_name: undefined }));
            }}
            error={createErrors.display_name}
            autoComplete="off"
            required
          />
          <Input
            label={copy.password}
            type="password"
            value={createForm.password}
            onChange={(event) => {
              setCreateForm((previous) => ({ ...previous, password: event.target.value }));
              setCreateErrors((previous) => ({ ...previous, password: undefined }));
            }}
            error={createErrors.password}
            hint="至少 8 位；请通过安全渠道交付给用户。"
            autoComplete="new-password"
            required
          />
          <Select
            label={copy.role}
            value={createForm.role}
            onChange={(event) =>
              setCreateForm((previous) => ({
                ...previous,
                role: event.target.value as Role,
              }))
            }
            options={ROLE_OPTIONS}
            hint={copy.roleHint}
          />
          {createServerError && (
            <div
              role="alert"
              className="rounded-[4px] border border-[color-mix(in_srgb,var(--danger)_32%,transparent)] bg-danger-soft px-3 py-2 text-[11px] leading-relaxed text-danger-ink"
            >
              {createServerError}
            </div>
          )}
        </div>
        <div className="flex shrink-0 items-center justify-end gap-2 border-t border-line bg-[color-mix(in_srgb,var(--panel-2)_35%,transparent)] px-5 py-3">
          <Button
            variant="ghost"
            onClick={() => setCreateOpen(false)}
            disabled={createUser.isPending}
          >
            {copy.cancel}
          </Button>
          <Button variant="primary" loading={createUser.isPending} onClick={submitCreate}>
            {createUser.isPending ? copy.saving : copy.save}
          </Button>
        </div>
      </Dialog>

      <Dialog
        open={editing !== null}
        onOpenChange={(open) => {
          if (!open && !updateUser.isPending) setEditing(null);
        }}
        labelledBy="edit-user-title"
        closeOnScrim={!updateUser.isPending}
        closeOnEscape={!updateUser.isPending}
        className="max-w-[500px]"
      >
        <div className="shrink-0 border-b border-line px-5 py-4">
          <div className="eyebrow">EDIT ACCOUNT</div>
          <h2 id="edit-user-title" className="mt-1 text-[14px] font-semibold text-ink">
            {copy.editTitle}
            {editing && <span className="mono ml-2 text-[11px] font-normal text-faint">{editing.username}</span>}
          </h2>
        </div>
        <div className="min-h-0 flex-1 space-y-3 overflow-y-auto px-5 py-4">
          <Input
            label={copy.displayName}
            value={editForm.display_name}
            onChange={(event) => {
              setEditForm((previous) => ({ ...previous, display_name: event.target.value }));
              setEditErrors((previous) => ({ ...previous, display_name: undefined }));
            }}
            error={editErrors.display_name}
          />
          <Select
            label={copy.role}
            value={editForm.role}
            onChange={(event) =>
              setEditForm((previous) => ({
                ...previous,
                role: event.target.value as Role,
              }))
            }
            options={ROLE_OPTIONS}
            hint={copy.roleHint}
          />
          <label className="flex items-center justify-between gap-3 rounded-[4px] border border-line px-3 py-2">
            <span>
              <span className="block text-[11.5px] text-ink">{copy.active}</span>
              <span className="mt-0.5 block text-[10px] text-faint">{copy.activeHint}</span>
            </span>
            <input
              type="checkbox"
              checked={editForm.is_active}
              onChange={(event) =>
                setEditForm((previous) => ({ ...previous, is_active: event.target.checked }))
              }
              className="size-4 shrink-0 accent-[var(--accent)]"
            />
          </label>
          <p className="text-[10px] leading-relaxed text-faint">{copy.authNote}</p>
          {editServerError && (
            <div
              role="alert"
              className="rounded-[4px] border border-[color-mix(in_srgb,var(--danger)_32%,transparent)] bg-danger-soft px-3 py-2 text-[11px] leading-relaxed text-danger-ink"
            >
              {editServerError}
            </div>
          )}
        </div>
        <div className="flex shrink-0 items-center justify-end gap-2 border-t border-line bg-[color-mix(in_srgb,var(--panel-2)_35%,transparent)] px-5 py-3">
          <Button variant="ghost" onClick={() => setEditing(null)} disabled={updateUser.isPending}>
            {copy.cancel}
          </Button>
          <Button variant="primary" loading={updateUser.isPending} onClick={submitEdit}>
            {updateUser.isPending ? copy.saving : copy.save}
          </Button>
        </div>
      </Dialog>

      <Dialog
        open={resetTarget !== null}
        onOpenChange={(open) => {
          if (!open) closeReset();
        }}
        labelledBy="reset-password-title"
        closeOnScrim={!resetPassword.isPending}
        closeOnEscape={!resetPassword.isPending}
        className="max-w-[480px]"
      >
        <div className="shrink-0 border-b border-line px-5 py-4">
          <div className="eyebrow">ONE-TIME PASSWORD</div>
          <h2 id="reset-password-title" className="mt-1 text-[14px] font-semibold text-ink">
            {copy.resetTitle}
          </h2>
          {resetTarget && (
            <p className="mt-1 text-[11px] text-muted">
              {copy.resetTarget(resetTarget.username)}
            </p>
          )}
        </div>
        <div className="min-h-0 flex-1 space-y-3 overflow-y-auto px-5 py-4">
          {otp ? (
            <>
              <div className="rounded-[4px] border border-[color-mix(in_srgb,var(--ok)_30%,transparent)] bg-ok-soft px-3 py-3">
                <div className="eyebrow text-ok-ink">一次性密码</div>
                <div className="mt-2 flex items-center gap-2">
                  <code className="mono min-w-0 flex-1 break-all rounded-[3px] border border-[color-mix(in_srgb,var(--ok)_24%,transparent)] bg-panel px-2.5 py-2 text-[14px] tracking-[0.04em] text-ink">
                    {otp}
                  </code>
                  <Button
                    variant="secondary"
                    size="sm"
                    leadingIcon={otpCopied ? <Check size={11} /> : <Copy size={11} />}
                    onClick={() => void copyOtp()}
                  >
                    {otpCopied ? copy.copied : copy.copyPassword}
                  </Button>
                </div>
              </div>
              <div className="flex items-start gap-2 rounded-[4px] border border-[color-mix(in_srgb,var(--warn)_30%,transparent)] bg-warn-soft px-3 py-2 text-[10.5px] leading-relaxed text-warn-ink">
                <AlertTriangle size={11} strokeWidth={1.9} className="mt-0.5 shrink-0" />
                {copy.resetWarning}
              </div>
            </>
          ) : (
            <>
              <p className="text-[11.5px] leading-relaxed text-muted">{copy.resetHint}</p>
              <ul className="space-y-1.5">
                {[copy.resetConsequence1, copy.resetConsequence2, copy.resetConsequence3].map(
                  (consequence) => (
                    <li key={consequence} className="flex gap-2 text-[11px] leading-relaxed text-muted">
                      <span aria-hidden="true" className="mt-[6px] size-1 shrink-0 rounded-[1px] bg-warn" />
                      <span>{consequence}</span>
                    </li>
                  ),
                )}
              </ul>
            </>
          )}
          {resetError && (
            <div
              role="alert"
              className="rounded-[4px] border border-[color-mix(in_srgb,var(--danger)_32%,transparent)] bg-danger-soft px-3 py-2 text-[11px] leading-relaxed text-danger-ink"
            >
              {resetError}
            </div>
          )}
        </div>
        <div className="flex shrink-0 items-center justify-end gap-2 border-t border-line bg-[color-mix(in_srgb,var(--panel-2)_35%,transparent)] px-5 py-3">
          {otp ? (
            <Button variant="secondary" onClick={closeReset}>
              {copy.close}
            </Button>
          ) : (
            <>
              <Button variant="ghost" onClick={closeReset} disabled={resetPassword.isPending}>
                {copy.cancel}
              </Button>
              <Button
                variant="danger"
                loading={resetPassword.isPending}
                onClick={confirmReset}
              >
                {resetPassword.isPending ? copy.resetting : copy.resetConfirm}
              </Button>
            </>
          )}
        </div>
      </Dialog>
    </div>
  );
}
