import { useNavigate } from 'react-router-dom';
import { ArrowLeft } from 'lucide-react';
import { Button } from '@/components/ui/Button';
import { zh } from '@/i18n/zh-CN';

export default function NotFoundPage() {
  const navigate = useNavigate();
  return (
    <div className="page">
      <div className="flex min-h-[55vh] flex-col items-center justify-center text-center">
        <div className="mono text-[44px] font-medium leading-none tracking-[-0.04em] text-faint">
          404
        </div>
        <div className="mt-3 h-px w-16 bg-line" />
        <h1 className="mt-4 text-[15px] font-semibold text-ink">{zh.pages.notFound.title}</h1>
        <p className="mt-1.5 max-w-[46ch] text-[11.5px] leading-relaxed text-muted">
          {zh.pages.notFound.description}
        </p>
        <Button
          className="mt-5"
          variant="secondary"
          onClick={() => navigate('/')}
          leadingIcon={<ArrowLeft size={13} strokeWidth={1.9} />}
        >
          {zh.common.back}
        </Button>
      </div>
    </div>
  );
}
