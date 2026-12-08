import { BrandMark } from '@/components/shell/BrandMark';
import { zh } from '@/i18n/zh-CN';

export function AuthLoading({ label = zh.common.loading }: { label?: string }) {
  return (
    <div className="grid-field flex min-h-screen items-center justify-center px-6">
      <div className="flex flex-col items-center gap-3" role="status" aria-live="polite">
        <BrandMark size={30} className="text-accent" />
        <div className="eyebrow">{zh.auth.sessionVerify}</div>
        <div className="relative h-px w-28 overflow-hidden bg-line">
          <div className="absolute inset-y-0 left-0 w-1/3 animate-[ops-shimmer_1.4s_var(--ease)_infinite] bg-accent" />
        </div>
        <span className="sr-only">{label}</span>
      </div>
    </div>
  );
}
