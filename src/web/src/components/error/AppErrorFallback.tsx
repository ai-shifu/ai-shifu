'use client';

import { initialLanguage, normalizeLanguage } from '@/i18n';
import { useEffect, useMemo, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { getAppErrorCatalog } from './app-error-catalog';

type AppError = Error & {
  digest?: string;
};

type ErrorDetails = {
  cause?: string;
  digest?: string;
  message: string;
  name?: string;
  stack?: string;
};

type BrowserDetails = {
  browser: string;
  os: string;
};

type AppErrorFallbackProps = {
  error: AppError;
  reset?: () => void;
};

const CHUNK_LOAD_RELOAD_KEY = 'ai-shifu:chunk-load-auto-reload-at';
const CHUNK_LOAD_RELOAD_TTL_MS = 30_000;
const STACK_LINE_LIMIT = 30;

const getBrowserName = (userAgent: string): string => {
  if (/Edg\//i.test(userAgent)) {
    return 'Edge';
  }

  if (/OPR\//i.test(userAgent) || /Opera/i.test(userAgent)) {
    return 'Opera';
  }

  if (/Firefox\//i.test(userAgent)) {
    return 'Firefox';
  }

  if (/Chrome\//i.test(userAgent) || /CriOS\//i.test(userAgent)) {
    return 'Chrome';
  }

  if (/Safari\//i.test(userAgent)) {
    return 'Safari';
  }

  return 'Other';
};

const getOperatingSystem = (userAgent: string, platform: string): string => {
  if (/Mac/i.test(platform) || /Mac OS X/i.test(userAgent)) {
    return 'macOS';
  }

  if (/Win/i.test(platform) || /Windows/i.test(userAgent)) {
    return 'Windows';
  }

  if (/iPhone|iPad|iPod/i.test(userAgent)) {
    return 'iOS';
  }

  if (/Android/i.test(userAgent)) {
    return 'Android';
  }

  if (/Linux/i.test(platform) || /Linux/i.test(userAgent)) {
    return 'Linux';
  }

  return 'Other';
};

const getBrowserDetails = (): BrowserDetails => {
  const userAgent = navigator.userAgent;
  const platform = navigator.platform;

  return {
    browser: getBrowserName(userAgent),
    os: getOperatingSystem(userAgent, platform),
  };
};

const formatDebugLines = (details?: object): string | undefined => {
  if (!details) {
    return undefined;
  }

  const lines = Object.entries(details)
    .filter(([, value]) => value !== undefined && value !== '')
    .map(([key, value]) => `${key}: ${String(value)}`);

  if (!lines.length) {
    return undefined;
  }

  return lines.join('\n');
};

const formatDebugObject = (
  title: string,
  details?: object,
): string | undefined => {
  const lines = formatDebugLines(details);

  return lines ? `${title}:\n${lines}` : undefined;
};

const getErrorMessage = (error: AppError): string => {
  if (typeof error.message === 'string' && error.message.trim()) {
    return error.message;
  }

  return '';
};

const stringifyCause = (cause: unknown): string | undefined => {
  if (!cause) {
    return undefined;
  }

  if (cause instanceof Error) {
    return cause.message || cause.name;
  }

  if (typeof cause === 'string') {
    return cause;
  }

  try {
    return JSON.stringify(cause);
  } catch {
    return String(cause);
  }
};

const getTrimmedStack = (stack?: string): string | undefined => {
  if (!stack) {
    return undefined;
  }

  return stack.split('\n').slice(0, STACK_LINE_LIMIT).join('\n');
};

const getErrorDetails = (error: AppError): ErrorDetails => ({
  cause: stringifyCause(error.cause),
  digest: error.digest,
  message: getErrorMessage(error),
  name: error.name,
  stack: getTrimmedStack(error.stack),
});

const isRecoverableChunkLoadError = (details: ErrorDetails): boolean => {
  const errorText = [
    details.name,
    details.message,
    details.cause,
    details.stack,
  ]
    .filter(Boolean)
    .join('\n');

  return (
    /ChunkLoadError/i.test(errorText) ||
    /Loading (CSS )?chunk \d+ failed/i.test(errorText) ||
    /failed to fetch dynamically imported module/i.test(errorText) ||
    /Importing a module script failed/i.test(errorText)
  );
};

const shouldReloadForChunkLoadError = (now: number): boolean => {
  try {
    const lastReloadAt = Number(
      window.sessionStorage.getItem(CHUNK_LOAD_RELOAD_KEY) || 0,
    );
    if (lastReloadAt && now - lastReloadAt < CHUNK_LOAD_RELOAD_TTL_MS) {
      return false;
    }
    window.sessionStorage.setItem(CHUNK_LOAD_RELOAD_KEY, String(now));
    return true;
  } catch {
    return false;
  }
};

const getClipboardText = (
  title: string,
  details: ErrorDetails,
  pageUrl?: string,
  browserDetails?: BrowserDetails,
): string =>
  [
    `Title: ${title}`,
    details.name ? `Name: ${details.name}` : undefined,
    `Message: ${details.message}`,
    details.digest ? `Digest: ${details.digest}` : undefined,
    details.cause ? `Cause: ${details.cause}` : undefined,
    pageUrl ? `Current URL: ${pageUrl}` : undefined,
    typeof document !== 'undefined' && document.referrer
      ? `Referrer: ${document.referrer}`
      : undefined,
    formatDebugObject('Browser Info', browserDetails),
    details.stack ? `Stack:\n${details.stack}` : undefined,
  ]
    .filter(Boolean)
    .join('\n');

const reloadPage = () => {
  window.location.reload();
};

export default function AppErrorFallback({ error }: AppErrorFallbackProps) {
  const { t, i18n } = useTranslation(undefined, { useSuspense: false });
  const language = normalizeLanguage(i18n?.language || initialLanguage);
  const fallback = getAppErrorCatalog(language);
  const translationOptions = { fallbackLng: false as const };
  const title = t('common.errors.appError.title', {
    ...translationOptions,
    defaultValue: fallback.title,
  });
  const fallbackMessage = t('common.errors.appError.unknownClientError', {
    ...translationOptions,
    defaultValue: fallback.unknownClientError,
  });
  const [canCopy, setCanCopy] = useState(false);
  const [isRecoveringChunkLoad, setIsRecoveringChunkLoad] = useState(false);
  const [browserDetails, setBrowserDetails] = useState<BrowserDetails>();
  const [copied, setCopied] = useState(false);
  const [pageUrl, setPageUrl] = useState('');
  const details = useMemo(() => getErrorDetails(error), [error]);
  const message = details.message || fallbackMessage;
  const browserInfoText = useMemo(
    () => formatDebugLines(browserDetails),
    [browserDetails],
  );

  useEffect(() => {
    setBrowserDetails(getBrowserDetails());
    setCanCopy(Boolean(navigator.clipboard));
    setPageUrl(window.location.href);
  }, []);

  useEffect(() => {
    if (!isRecoverableChunkLoadError(details)) {
      try {
        window.sessionStorage.removeItem(CHUNK_LOAD_RELOAD_KEY);
      } catch {
        // Ignore storage errors; the visible fallback still works.
      }
      return;
    }

    if (!shouldReloadForChunkLoadError(Date.now())) {
      return;
    }

    setIsRecoveringChunkLoad(true);
    window.location.reload();
  }, [details]);

  const handleCopy = async () => {
    if (!navigator.clipboard) {
      return;
    }

    await navigator.clipboard.writeText(
      getClipboardText(title, { ...details, message }, pageUrl, browserDetails),
    );
    setCopied(true);
    window.setTimeout(() => setCopied(false), 1600);
  };

  if (isRecoveringChunkLoad) {
    return (
      <main className='flex min-h-dvh items-center justify-center bg-background px-4 py-10 text-foreground sm:px-6'>
        <section className='w-full max-w-md rounded-2xl border border-border bg-card p-6 text-center shadow-lg sm:p-8'>
          <p className='text-sm leading-6 text-muted-foreground'>
            {t(
              [
                'common.errors.appError.pageResourcesUpdatedRefreshing',
                'common.core.pageResourcesUpdatedRefreshing',
              ],
              {
                ...translationOptions,
                defaultValue: fallback.pageResourcesUpdatedRefreshing,
              },
            )}
          </p>
        </section>
      </main>
    );
  }

  return (
    <main className='flex min-h-dvh items-center justify-center bg-background px-4 py-10 text-foreground sm:px-6'>
      <section className='w-full max-w-3xl rounded-2xl border border-border bg-card p-6 shadow-lg sm:p-8'>
        <div className='space-y-2'>
          <p className='text-sm font-medium text-destructive'>
            {t('common.errors.appError.badge', {
              ...translationOptions,
              defaultValue: fallback.badge,
            })}
          </p>
          <h1 className='text-2xl font-semibold tracking-tight text-card-foreground'>
            {title}
          </h1>
          <p className='text-sm leading-6 text-muted-foreground'>
            {t('common.errors.appError.description', {
              ...translationOptions,
              defaultValue: fallback.description,
            })}
          </p>
        </div>

        <dl className='mt-6 space-y-3 rounded-xl border border-border bg-muted p-4'>
          {details.name ? (
            <div className='grid gap-1 sm:grid-cols-[120px_1fr]'>
              <dt className='text-sm font-medium text-muted-foreground'>
                {t('common.errors.appError.errorName', {
                  ...translationOptions,
                  defaultValue: fallback.errorName,
                })}
              </dt>
              <dd className='break-words text-sm text-foreground'>
                {details.name}
              </dd>
            </div>
          ) : null}
          <div className='grid gap-1 sm:grid-cols-[120px_1fr]'>
            <dt className='text-sm font-medium text-muted-foreground'>
              {t('common.errors.appError.message', {
                ...translationOptions,
                defaultValue: fallback.message,
              })}
            </dt>
            <dd className='break-words text-sm text-foreground'>{message}</dd>
          </div>
          {details.digest ? (
            <div className='grid gap-1 sm:grid-cols-[120px_1fr]'>
              <dt className='text-sm font-medium text-muted-foreground'>
                {t('common.errors.appError.digest', {
                  ...translationOptions,
                  defaultValue: fallback.digest,
                })}
              </dt>
              <dd className='break-words font-mono text-xs text-foreground'>
                {details.digest}
              </dd>
            </div>
          ) : null}
          {details.cause ? (
            <div className='grid gap-1 sm:grid-cols-[120px_1fr]'>
              <dt className='text-sm font-medium text-muted-foreground'>
                {t('common.errors.appError.cause', {
                  ...translationOptions,
                  defaultValue: fallback.cause,
                })}
              </dt>
              <dd className='break-words text-sm text-foreground'>
                {details.cause}
              </dd>
            </div>
          ) : null}
          {pageUrl ? (
            <div className='grid gap-1 sm:grid-cols-[120px_1fr]'>
              <dt className='text-sm font-medium text-muted-foreground'>
                {t('common.errors.appError.url', {
                  ...translationOptions,
                  defaultValue: fallback.url,
                })}
              </dt>
              <dd className='break-words font-mono text-xs text-foreground'>
                {pageUrl}
              </dd>
            </div>
          ) : null}
          {browserInfoText ? (
            <div className='grid gap-1 sm:grid-cols-[120px_1fr]'>
              <dt className='text-sm font-medium text-muted-foreground'>
                {t('common.errors.appError.browserInfo', {
                  ...translationOptions,
                  defaultValue: fallback.browserInfo,
                })}
              </dt>
              <dd className='whitespace-pre-wrap break-words font-mono text-xs leading-relaxed text-foreground'>
                {browserInfoText}
              </dd>
            </div>
          ) : null}
        </dl>

        {details.stack ? (
          <pre className='mt-4 max-h-[420px] overflow-auto whitespace-pre-wrap break-words rounded-xl border border-border bg-background p-4 font-mono text-xs leading-relaxed text-foreground'>
            {details.stack}
          </pre>
        ) : null}

        <div className='mt-6 flex flex-col gap-3 sm:flex-row sm:items-center'>
          <button
            className='inline-flex h-10 items-center justify-center rounded-lg bg-primary px-4 text-sm font-medium text-primary-foreground transition hover:opacity-90'
            type='button'
            onClick={reloadPage}
          >
            {t('common.errors.appError.retryAfterRefresh', {
              ...translationOptions,
              defaultValue: fallback.retryAfterRefresh,
            })}
          </button>
          {canCopy ? (
            <button
              className='inline-flex h-10 items-center justify-center rounded-lg border border-border bg-card px-4 text-sm font-medium text-card-foreground transition hover:bg-muted'
              type='button'
              onClick={() => {
                void handleCopy();
              }}
            >
              {copied
                ? t('common.errors.appError.copied', {
                    ...translationOptions,
                    defaultValue: fallback.copied,
                  })
                : t('common.errors.appError.copyDetails', {
                    ...translationOptions,
                    defaultValue: fallback.copyDetails,
                  })}
            </button>
          ) : null}
        </div>
      </section>
    </main>
  );
}
