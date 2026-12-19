'use client';

import { useEffect } from 'react';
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
  const direction = isRtlLocale(language) ? 'rtl' : 'ltr';

  // The saved locale may differ from the server locale on first hydration.
  useEffect(() => {
    document.documentElement.lang = language;
    document.documentElement.dir = direction;
  }, [language, direction]);

  return (
    <html
      lang={language}
      dir={direction}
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
