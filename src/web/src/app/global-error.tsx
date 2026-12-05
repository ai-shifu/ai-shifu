'use client';

import { useTranslation } from 'react-i18next';
import AppErrorFallback from '@/components/error/AppErrorFallback';
import { initialLanguage, normalizeLanguage } from '@/i18n';
import { isRtlLocale } from '@/lib/i18n-locales';

type GlobalErrorPageProps = {
  error: Error & {
    digest?: string;
  };
  reset: () => void;
};

export default function GlobalErrorPage({
  error,
  reset,
}: GlobalErrorPageProps) {
  const { i18n } = useTranslation(undefined, { useSuspense: false });
  const language = normalizeLanguage(i18n?.language || initialLanguage);
  return (
    <html
      lang={language}
      dir={isRtlLocale(language) ? 'rtl' : 'ltr'}
      suppressHydrationWarning
    >
      <body>
        <AppErrorFallback
          error={error}
          reset={reset}
        />
      </body>
    </html>
  );
}
