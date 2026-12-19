'use client';

import { Suspense, useEffect, useRef, useState } from 'react';
import { useRouter, useSearchParams } from 'next/navigation';
import { useTranslation } from 'react-i18next';
import { useUserStore } from '@/store';
import request from '@/lib/request';
import { EVENT_NAMES, useTracking } from '@/hooks/use-tracking';

const scopeLabels = {
  'courses:read': 'module.auth.mcpRead',
  'courses:write': 'module.auth.mcpWrite',
  'courses:publish': 'module.auth.mcpPublish',
  'analytics:read': 'module.auth.mcpAnalytics',
} as const;

function trackConsent(
  trackEvent: ReturnType<typeof useTracking>['trackEvent'] | undefined,
  phase: 'shown' | 'approved' | 'denied',
) {
  void Promise.resolve()
    .then(() => trackEvent?.(EVENT_NAMES.MCP_CONSENT, { phase }))
    .catch(() => {});
}

function Consent() {
  const { t } = useTranslation();
  const router = useRouter();
  const ticket = useSearchParams().get('request') ?? '';
  const ready = useUserStore(s => s.isInitialized);
  const loggedIn = useUserStore(s => s.isLoggedIn);
  const { trackEvent } = useTracking();
  const shown = useRef('');
  const submitted = useRef(false);
  const [pending, setPending] = useState<{ client: string; scope: string }>();
  const [error, setError] = useState(false);
  const [busy, setBusy] = useState(false);
  const url = '/api/mcp/oauth/consent?request=' + encodeURIComponent(ticket);

  useEffect(() => {
    if (!ready) return;
    if (!loggedIn) {
      router.replace(
        '/login?redirect=' +
          encodeURIComponent(
            '/login/mcp?request=' + encodeURIComponent(ticket),
          ),
      );
      return;
    }
    const controller = new AbortController();
    setPending(undefined);
    setError(false);
    submitted.current = false;
    setBusy(false);
    const load = async () => {
      try {
        const data = await request.get(
          new URL(url, window.location.origin).href,
          {
            cache: 'no-store',
            signal: controller.signal,
            skipErrorToast: true,
          },
        );
        if (typeof data.client !== 'string' || typeof data.scope !== 'string')
          throw Error();
        if (controller.signal.aborted) return;
        setPending(data);
        if (shown.current !== ticket) {
          shown.current = ticket;
          trackConsent(trackEvent, 'shown');
        }
      } catch {
        if (!controller.signal.aborted) setError(true);
      }
    };
    void load();
    return () => controller.abort();
  }, [ready, loggedIn, router, ticket, url, trackEvent]);

  const decide = async (approve: boolean) => {
    if (submitted.current || !pending) return;
    submitted.current = true;
    setBusy(true);
    try {
      const data = await request.post(
        new URL(url, window.location.origin).href,
        { approve },
        { skipErrorToast: true },
      );
      if (typeof data.redirect_uri !== 'string') throw Error();
      const target = new URL(data.redirect_uri);
      trackConsent(
        trackEvent,
        target.searchParams.has('error') ? 'denied' : 'approved',
      );
      window.location.assign(target.href);
    } catch {
      setBusy(false);
      setError(true);
    }
  };
  return (
    <main
      className='mx-auto max-w-md space-y-5 p-6'
      aria-busy={busy}
    >
      <h1 className='text-2xl font-semibold'>
        {t('module.auth.deviceAuthTitle')}
      </h1>
      {error ? (
        <div role='alert'>
          <p>{t('module.auth.deviceAuthFailedTitle')}</p>
          <p>{t('module.auth.mcpRestartAuthorization')}</p>
        </div>
      ) : (
        pending && (
          <>
            <p>{t('module.auth.mcpRequester', { client: pending.client })}</p>
            <ul className='list-disc pl-6'>
              {pending.scope.split(' ').map(scope => (
                <li key={scope}>
                  {t(scopeLabels[scope as keyof typeof scopeLabels])}
                </li>
              ))}
            </ul>
            <div className='flex gap-4'>
              <button
                className='rounded bg-primary px-4 py-2 text-primary-foreground'
                disabled={busy}
                onClick={() => void decide(true)}
              >
                {t('module.auth.deviceAuthApprove')}
              </button>
              <button
                className='rounded border px-4 py-2'
                disabled={busy}
                onClick={() => void decide(false)}
              >
                {t('module.auth.deviceAuthDeny')}
              </button>
            </div>
          </>
        )
      )}
    </main>
  );
}

export default function McpAuthorizationPage() {
  return (
    <Suspense>
      <Consent />
    </Suspense>
  );
}
