import { useState, type FormEvent } from 'react';
import { Navigate, useNavigate, useSearchParams } from 'react-router-dom';
import {
  AlertCircle,
  ArrowRight,
  Eye,
  EyeOff,
  KeyRound,
  FlaskConical,
  UserRound,
} from 'lucide-react';
import { useAuth } from './AuthProvider';
import { AuthLoading } from './AuthLoading';
import { BrandMark } from '@/components/shell/BrandMark';
import { ThemeToggle } from '@/components/shell/ThemeToggle';
import { Button } from '@/components/ui/Button';
import { Input } from '@/components/ui/Input';
import { zh } from '@/i18n/zh-CN';
import { OpsApiError } from '@/api/client';

function safeNext(raw: string | null): string {
  if (!raw) return '/';
  if (!raw.startsWith('/') || raw.startsWith('//')) return '/';
  return raw;
}

export default function LoginPage() {
  const auth = useAuth();
  const navigate = useNavigate();
  const [searchParams] = useSearchParams();
  const next = safeNext(searchParams.get('next'));

  const [username, setUsername] = useState('');
  const [password, setPassword] = useState('');
  const [showPassword, setShowPassword] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [pending, setPending] = useState(false);

  const authModeLabel = zh.auth.authModes[auth.authMode];
  const insecure = auth.authMode === 'none' || Boolean(auth.meta?.insecure_mode);

  if (auth.status === 'loading') return <AuthLoading label={zh.common.loading} />;
  if (auth.status === 'authenticated') return <Navigate to={next} replace />;

  const fillDemo = () => {
    setUsername(zh.auth.demoUsername);
    setPassword(zh.auth.demoPassword);
    setError(null);
  };

  const onSubmit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const trimmed = username.trim();
    if (!trimmed || !password) {
      setError(zh.auth.credentialsRequired);
      return;
    }
    setPending(true);
    setError(null);
    try {
      await auth.login(trimmed, password);
      navigate(next, { replace: true });
    } catch (caught) {
      if (caught instanceof OpsApiError) {
        if (caught.status === 401 || caught.code === 'AUTH_INVALID') {
          setError(zh.auth.invalidCredentials);
        } else if (caught.status === 429 || caught.code === 'RATE_LIMITED') {
          setError(zh.errors.RATE_LIMITED);
        } else {
          setError(caught.message || zh.auth.loginFailed);
        }
      } else {
        setError(zh.auth.loginFailed);
      }
    } finally {
      setPending(false);
    }
  };

  return (
    <div className="grid-field relative flex min-h-screen flex-col">
      <header className="relative z-10 flex items-center justify-between px-6 py-5">
        <div className="flex items-center gap-2.5">
          <BrandMark size={26} className="text-accent" />
          <div>
            <div className="text-[12px] font-semibold tracking-[-0.01em] text-ink">
              {auth.meta?.title || zh.app.title}
            </div>
            <div className="mono mt-0.5 text-[10px] uppercase tracking-[0.18em] text-faint">
              {zh.app.streamLong}
            </div>
          </div>
        </div>
        <ThemeToggle />
      </header>

      <main className="relative z-10 flex flex-1 items-center justify-center px-4 pb-16 pt-4">
        <div className="w-full max-w-[382px] animate-[ops-rise_240ms_var(--ease)]">
          <div className="overlay-panel relative overflow-hidden">
            <div
              aria-hidden="true"
              className="absolute inset-x-0 top-0 h-px bg-[linear-gradient(90deg,transparent,var(--accent),transparent)] opacity-70"
            />

            <div className="px-7 pt-7">
              <div className="flex items-center justify-between">
                <span className="eyebrow">{zh.auth.eyebrow}</span>
                <span className="mono text-[10px] tracking-[0.12em] text-faint">
                  {authModeLabel}
                </span>
              </div>

              <h1 className="mt-3 text-[20px] font-semibold leading-tight tracking-[-0.02em] text-ink">
                {zh.auth.title}
              </h1>
              <p className="mt-1.5 max-w-[32ch] text-[12px] leading-relaxed text-muted">
                {zh.auth.subheading}
              </p>

              {insecure && (
                <div className="mt-4 flex items-start gap-2 rounded-[4px] border border-[color-mix(in_srgb,var(--warn)_36%,transparent)] bg-warn-soft px-2.5 py-2">
                  <AlertCircle size={13} strokeWidth={1.8} className="mt-0.5 shrink-0 text-warn-ink" />
                  <div>
                    <div className="text-[11px] font-medium text-warn-ink">
                      {zh.auth.insecureTitle}
                    </div>
                    <div className="mt-0.5 text-[10.5px] leading-relaxed text-warn-ink">
                      {zh.auth.insecureBody}
                    </div>
                  </div>
                </div>
              )}

              <form className="mt-6 space-y-3.5" onSubmit={onSubmit} noValidate>
                <Input
                  label={zh.auth.username}
                  value={username}
                  onChange={(event) => setUsername(event.target.value)}
                  placeholder={zh.auth.usernamePlaceholder}
                  autoComplete="username"
                  autoFocus
                  leading={<UserRound size={13} strokeWidth={1.8} />}
                  spellCheck={false}
                  required
                />
                <Input
                  label={zh.auth.password}
                  type={showPassword ? 'text' : 'password'}
                  value={password}
                  onChange={(event) => setPassword(event.target.value)}
                  placeholder={zh.auth.passwordPlaceholder}
                  autoComplete="current-password"
                  leading={<KeyRound size={13} strokeWidth={1.8} />}
                  required
                  trailing={
                    <button
                      type="button"
                      onClick={() => setShowPassword((previous) => !previous)}
                      aria-label={showPassword ? zh.auth.hidePassword : zh.auth.showPassword}
                      title={showPassword ? zh.auth.hidePassword : zh.auth.showPassword}
                      className="mr-1 inline-flex size-6 items-center justify-center rounded-[3px] text-faint transition-colors duration-[140ms] hover:bg-panel2 hover:text-ink"
                    >
                      {showPassword ? (
                        <EyeOff size={13} strokeWidth={1.8} />
                      ) : (
                        <Eye size={13} strokeWidth={1.8} />
                      )}
                    </button>
                  }
                />

                {error && (
                  <div
                    role="alert"
                    className="flex items-start gap-2 rounded-[4px] border border-[color-mix(in_srgb,var(--danger)_36%,transparent)] bg-danger-soft px-2.5 py-2 text-[11px] leading-relaxed text-danger-ink"
                  >
                    <AlertCircle size={13} strokeWidth={1.8} className="mt-0.5 shrink-0" />
                    <span>{error}</span>
                  </div>
                )}

                <Button
                  type="submit"
                  variant="primary"
                  size="lg"
                  fullWidth
                  loading={pending}
                  trailingIcon={<ArrowRight size={14} strokeWidth={1.9} />}
                  className="mt-1"
                >
                  {pending ? zh.auth.signingIn : zh.auth.signIn}
                </Button>
              </form>
            </div>

            {auth.isDemo && (
              <div className="mt-6 border-t border-line bg-[color-mix(in_srgb,var(--panel-2)_45%,transparent)] px-7 py-4">
                <div className="flex items-center justify-between gap-3">
                  <div className="min-w-0">
                    <div className="flex items-center gap-1.5 text-[10px] font-medium uppercase tracking-[0.12em] text-warn-ink">
                      <FlaskConical size={11} strokeWidth={1.8} />
                      {zh.auth.demoTitle}
                    </div>
                    <div className="mono mt-1.5 truncate text-[10.5px] text-muted">
                      {zh.auth.demoUsername}
                      <span className="px-1.5 text-faint">/</span>
                      {zh.auth.demoPassword}
                    </div>
                  </div>
                  <Button size="sm" variant="secondary" onClick={fillDemo}>
                    {zh.auth.fillDemo}
                  </Button>
                </div>
                <p className="mt-2 text-[10.5px] leading-relaxed text-faint">{zh.auth.demoHint}</p>
              </div>
            )}

            <div className="flex items-center justify-between gap-3 border-t border-line px-7 py-3">
              <span className="mono truncate text-[10px] tracking-[0.04em] text-faint">
                {zh.auth.secureNote}
              </span>
              <span className="mono shrink-0 text-[10px] text-faint">
                {auth.meta?.version ? `v${auth.meta.version}` : '—'}
              </span>
            </div>
          </div>

          <p className="mt-4 text-center text-[10px] tracking-[0.02em] text-faint">
            {zh.auth.footerNote}
          </p>
        </div>
      </main>

      <div className="pointer-events-none absolute bottom-5 left-6 hidden items-center gap-3 sm:flex">
        <span className="mono text-[10px] uppercase tracking-[0.2em] text-faint">{zh.auth.endpointNote}</span>
        <span className="h-px w-8 bg-line" />
        <span className="mono text-[10px] uppercase tracking-[0.2em] text-faint">{zh.auth.securityNoteShort}</span>
      </div>
    </div>
  );
}
