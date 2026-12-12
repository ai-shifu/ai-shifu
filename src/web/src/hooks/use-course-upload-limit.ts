import { useCallback, useMemo } from 'react';
import { useTranslation } from 'react-i18next';
import { useEnvStore } from '@/store';
import { useTracking } from '@/hooks/use-tracking';

// Keep the displayed limit exact even when the site configures individual bytes.
function formatLimit(bytes: number, locale: string) {
  const number = new Intl.NumberFormat(locale);
  if (bytes % (1024 * 1024) === 0) {
    return `${number.format(bytes / (1024 * 1024))} MiB`;
  }
  if (bytes % 1024 === 0) return `${number.format(bytes / 1024)} KiB`;
  return `${number.format(bytes)} B`;
}

export function useCourseUploadLimit(surface: 'cover' | 'lesson') {
  const maxBytes = useEnvStore(state => state.courseUploadMaxBytes);
  const { t, i18n } = useTranslation();
  const { trackEvent } = useTracking();
  const locale = i18n.resolvedLanguage ?? i18n.language;
  const maxSize = useMemo(
    () => (maxBytes === null ? null : formatLimit(maxBytes, locale)),
    [maxBytes, locale],
  );

  const checkFileSize = useCallback(
    (file: File) => {
      // An unavailable runtime config cannot tell us which files to reject.
      if (maxBytes === null) return null;
      const tooLarge = file.size > maxBytes;
      void trackEvent('creator_course_image_size_check', {
        surface,
        result: tooLarge ? 'too_large' : 'allowed',
      });
      return tooLarge
        ? t('module.shifuSetting.fileSizeLimit', { maxSize })
        : null;
    },
    [maxBytes, maxSize, surface, t, trackEvent],
  );

  return { checkFileSize, maxSize };
}
