'use client';

import { useEnvStore } from '@/store/env-store';
import { EnvStoreState } from '@/types/store';
import { getBoolEnv } from '@/lib/env-utils';
import {
  environment,
  getDynamicApiBaseUrl,
  resolveOfficialSiteUrl,
} from '@/config/environment';

const normalizeStringArray = (value: unknown, fallback: string[]): string[] => {
  if (Array.isArray(value)) {
    return value.filter(item => typeof item === 'string' && item.trim() !== '');
  }
  if (typeof value === 'string') {
    return value
      .split(',')
      .map(item => item.trim())
      .filter(Boolean);
  }
  return fallback;
};

let initPromise: Promise<void> | null = null;
let inFlightScopeKey: string | null = null;
let loadedScopeKey: string | null = null;
let activeLoadId = 0;

export const extractCourseShifuBid = (pathname?: string | null): string => {
  const rawPathname =
    typeof pathname === 'string'
      ? pathname
      : typeof window !== 'undefined'
        ? window.location.pathname || ''
        : '';
  try {
    const segments = rawPathname.split('/').filter(Boolean);
    return segments[0] === 'c' && segments[1] ? segments[1] : '';
  } catch {
    return '';
  }
};

const resolveRuntimeBase = async (): Promise<string> => {
  const apiBaseUrl = (await getDynamicApiBaseUrl()) || '';
  // An empty dynamic base intentionally selects the current site's /api.
  // Falling back to the build-time origin would lose a custom domain's host.
  return apiBaseUrl.replace(/\/+$/, '');
};

const buildRuntimeConfigUrl = (resolvedBase: string): string => {
  // Absolute URL: respect whether path already includes /api
  if (resolvedBase.startsWith('http')) {
    try {
      const parsed = new URL(resolvedBase);
      const path = parsed.pathname.replace(/\/+$/, '');
      const endsWithApi = path.endsWith('/api');
      return `${resolvedBase}${
        endsWithApi ? '/runtime-config' : '/api/runtime-config'
      }`;
    } catch {
      // fall through to relative handling
    }
  }

  // Handle empty base - use simple relative path
  if (!resolvedBase) {
    return '/api/runtime-config';
  }

  // Relative URL (e.g. "/api" or "/backend")
  const cleanBase = resolvedBase;
  const endsWithApi =
    cleanBase === '/api' ||
    cleanBase.endsWith('/api') ||
    cleanBase === 'api' ||
    cleanBase.endsWith('api');
  const baseWithLeading = cleanBase.startsWith('/')
    ? cleanBase
    : `/${cleanBase}`;
  return endsWithApi
    ? `${baseWithLeading}/runtime-config`
    : `${baseWithLeading}/api/runtime-config`;
};

const loadRuntimeConfig = async (pathShifuBid: string, loadId: number) => {
  const {
    updateAppId,
    updateAlwaysShowLessonTree,
    updateUmamiWebsiteId,
    updateUmamiScriptSrc,
    updateEruda,
    updateBaseURL,
    updateLogoWideUrl,
    updateLogoSquareUrl,
    updateFaviconUrl,
    updateEnableWxcode,
    updateHomeUrl,
    updateContactUsUrl,
    updateOfficialSiteUrl,
    updateCurrencySymbol,
    updateDefaultCoursePrice,
    updateMinimumPaidCoursePrice,
    updateBillingEnabled,
    updateStripePublishableKey,
    updateStripeEnabled,
    updatePayOrderExpireSeconds,
    updatePaymentChannels,
    updateLoginMethodsEnabled,
    updateDefaultLoginMethod,
    updateLegalUrls,
  } = useEnvStore.getState() as EnvStoreState;

  const resolvedBase = await resolveRuntimeBase();
  if (loadId !== activeLoadId) {
    return;
  }

  await updateBaseURL(resolvedBase);

  const runtimeUrl = buildRuntimeConfigUrl(resolvedBase);

  const runtimeUrlWithShifu = pathShifuBid
    ? `${runtimeUrl}?shifu_bid=${encodeURIComponent(pathShifuBid)}`
    : runtimeUrl;

  const fetchRuntimeConfig = async () => {
    // Always try to fetch backend runtime-config (using absolute or relative URL)
    try {
      const res = await fetch(runtimeUrlWithShifu, { cache: 'no-store' });
      if (res.ok) {
        return { payload: await res.json(), authoritative: true };
      }
      console.warn('Backend runtime config fetch failed, status:', res.status);
    } catch (error) {
      console.warn('Backend runtime config fetch error:', error);
    }
    // Fallback to local Next route (discovery-only; returns apiBaseUrl without
    // course payment or WeChat runtime policies)
    const fallbackRes = await fetch('/api/config', { cache: 'no-store' });
    if (!fallbackRes.ok) {
      throw new Error(
        `Failed to load runtime config (fallback): ${fallbackRes.status}`,
      );
    }
    return { payload: await fallbackRes.json(), authoritative: false };
  };

  const { payload, authoritative } = await fetchRuntimeConfig();
  if (loadId !== activeLoadId) {
    return;
  }
  if (!authoritative) {
    // Do not overwrite previously loaded runtime payment/WeChat settings or
    // mark this course scope as loaded when only discovery data succeeded.
    return;
  }
  const runtimeConfig = payload?.data ?? payload;
  useEnvStore.setState({
    billingCreditPrecision:
      Number.isInteger(runtimeConfig?.billingCreditPrecision) &&
      runtimeConfig.billingCreditPrecision >= 0 &&
      runtimeConfig.billingCreditPrecision <= 10
        ? runtimeConfig.billingCreditPrecision
        : null,
    courseUploadMaxBytes:
      Number.isSafeInteger(runtimeConfig?.courseUploadMaxBytes) &&
      runtimeConfig.courseUploadMaxBytes > 0
        ? runtimeConfig.courseUploadMaxBytes
        : null,
    learnerImageStoragePrefixes: normalizeStringArray(
      runtimeConfig?.learnerImageStoragePrefixes,
      useEnvStore.getState().learnerImageStoragePrefixes,
    ),
  });

  const paymentChannels = normalizeStringArray(
    runtimeConfig?.paymentChannels,
    (useEnvStore.getState() as EnvStoreState).paymentChannels,
  );
  const loginMethods = normalizeStringArray(
    runtimeConfig?.loginMethodsEnabled,
    (useEnvStore.getState() as EnvStoreState).loginMethodsEnabled,
  );

  await updateAppId(runtimeConfig?.wechatAppId || '');
  await updateAlwaysShowLessonTree(
    runtimeConfig?.alwaysShowLessonTree?.toString() || 'false',
  );
  await updateUmamiWebsiteId(runtimeConfig?.umamiWebsiteId || '');
  await updateUmamiScriptSrc(runtimeConfig?.umamiScriptSrc || '');
  await updateEruda(runtimeConfig?.enableEruda?.toString() || 'false');
  await updateLogoWideUrl(runtimeConfig?.logoWideUrl || '');
  await updateLogoSquareUrl(runtimeConfig?.logoSquareUrl || '');
  await updateFaviconUrl(runtimeConfig?.faviconUrl || '');
  await updateEnableWxcode(
    runtimeConfig?.enableWechatCode?.toString() || 'true',
  );
  await updateHomeUrl(runtimeConfig?.homeUrl || environment.homeUrl);
  await updateContactUsUrl(runtimeConfig?.contactUsUrl || '');
  await updateOfficialSiteUrl(
    resolveOfficialSiteUrl(runtimeConfig?.officialSiteUrl),
  );
  await updateCurrencySymbol(runtimeConfig?.currencySymbol || '¥');
  await updateDefaultCoursePrice(
    typeof runtimeConfig?.defaultCoursePrice === 'number'
      ? runtimeConfig.defaultCoursePrice
      : 0.5,
  );
  await updateMinimumPaidCoursePrice(
    typeof runtimeConfig?.minimumPaidCoursePrice === 'number'
      ? runtimeConfig.minimumPaidCoursePrice
      : 0.5,
  );
  await updateBillingEnabled(
    runtimeConfig?.billingEnabled !== undefined
      ? runtimeConfig.billingEnabled.toString()
      : 'false',
  );
  await updateStripePublishableKey(runtimeConfig?.stripePublishableKey || '');
  await updateStripeEnabled(
    runtimeConfig?.stripeEnabled !== undefined
      ? runtimeConfig.stripeEnabled.toString()
      : 'false',
  );
  if (
    typeof runtimeConfig?.payOrderExpireSeconds === 'number' &&
    Number.isFinite(runtimeConfig.payOrderExpireSeconds) &&
    runtimeConfig.payOrderExpireSeconds > 0
  ) {
    await updatePayOrderExpireSeconds(runtimeConfig.payOrderExpireSeconds);
  }
  await updatePaymentChannels(paymentChannels);
  await updateLoginMethodsEnabled(loginMethods);
  await updateDefaultLoginMethod(
    typeof runtimeConfig?.defaultLoginMethod === 'string'
      ? runtimeConfig.defaultLoginMethod
      : (useEnvStore.getState() as EnvStoreState).defaultLoginMethod,
  );
  await updateLegalUrls(
    runtimeConfig?.legalUrls ??
      (useEnvStore.getState() as EnvStoreState).legalUrls,
  );
  if (loadId === activeLoadId) {
    loadedScopeKey = pathShifuBid;
  }
};

export const ensureCourseRuntimeConfigLoaded = async (
  shifuBid?: string | null,
): Promise<void> => {
  const normalizedBid = String(shifuBid || '').trim();
  if (
    !normalizedBid ||
    loadedScopeKey === null ||
    loadedScopeKey === normalizedBid
  ) {
    return;
  }
  await initializeEnvData(`/c/${normalizedBid}`);
};

export const initializeEnvData = async (
  pathnameOverride?: string,
): Promise<void> => {
  const scopeKey = extractCourseShifuBid(pathnameOverride);
  const { runtimeConfigLoaded } = useEnvStore.getState() as EnvStoreState;
  if (runtimeConfigLoaded && loadedScopeKey === scopeKey && !initPromise) {
    return;
  }

  if (initPromise && inFlightScopeKey === scopeKey) {
    await initPromise;
    return;
  }

  const loadId = ++activeLoadId;
  inFlightScopeKey = scopeKey;
  const currentPromise = (async () => {
    try {
      await loadRuntimeConfig(scopeKey, loadId);
    } catch (error) {
      console.error('Failed to initialize runtime environment', error);
    } finally {
      if (activeLoadId === loadId) {
        const { setRuntimeConfigLoaded } =
          useEnvStore.getState() as EnvStoreState;
        setRuntimeConfigLoaded(true);
        if (getBoolEnv('eruda')) {
          import('eruda')
            .then(eruda => eruda.default.init())
            .catch(err =>
              console.error('Failed to initialize eruda debugger', err),
            );
        }
      }
    }
  })().finally(() => {
    if (initPromise === currentPromise) {
      initPromise = null;
      inFlightScopeKey = null;
    }
  });
  initPromise = currentPromise;

  await currentPromise;
};
