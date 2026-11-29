'use client';

import {
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
  useSyncExternalStore,
  type MouseEvent,
} from 'react';
import { useRouter, useSearchParams } from 'next/navigation';
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/Tabs';
import {
  Card,
  CardContent,
  CardDescription,
  CardFooter,
  CardHeader,
  CardTitle,
} from '@/components/ui/Card';
import { PhoneLogin } from '@/components/auth/PhoneLogin';
import { EmailLogin } from '@/components/auth/EmailLogin';
import { FeedbackForm } from '@/components/auth/FeedbackForm';
import Image, { type StaticImageData } from 'next/image';
import logoHorizontal from '@/assets/logos/ai-shifu-logo-horizontal.png';
import LanguageSelect from '@/components/language-select';
import { useTranslation } from 'react-i18next';
import i18n, { browserLanguage, normalizeLanguage } from '@/i18n';
import { environment } from '@/config/environment';
import { GoogleLoginButton } from '@/components/auth/GoogleLoginButton';
import { PasswordLogin } from '@/components/auth/PasswordLogin';
import { TermsCheckbox } from '@/components/TermsCheckbox';
import { TermsConfirmDialog } from '@/components/auth/TermsConfirmDialog';
import { useGoogleAuth } from '@/hooks/use-google-auth';
import { useTracking } from '@/hooks/use-tracking';
import { useUserStore } from '@/store';
import { useEnvStore } from '@/store';
import { EnvStoreState } from '@/types/store';
import {
  readReferralContext,
  saveReferralContext,
} from '@/lib/referral-context';
import type { ReferralLoginMetadata } from '@/types/referral';

type LoginMethod = 'phone' | 'email' | 'google' | 'password';

function subscribeToHashChange(onChange: () => void) {
  window.addEventListener('hashchange', onChange);
  return () => window.removeEventListener('hashchange', onChange);
}

function openFeedback(event: MouseEvent<HTMLAnchorElement>) {
  if (
    event.defaultPrevented ||
    event.button !== 0 ||
    event.metaKey ||
    event.ctrlKey ||
    event.shiftKey ||
    event.altKey
  ) {
    return;
  }

  event.preventDefault();
  const oldURL = window.location.href;
  const newURL = event.currentTarget.href;
  window.history.pushState({ loginHelpFromLogin: true }, '', newURL);
  window.dispatchEvent(new HashChangeEvent('hashchange', { oldURL, newURL }));
}

export default function AuthPage() {
  const router = useRouter();
  const authMode = useSyncExternalStore(
    subscribeToHashChange,
    () => (window.location.hash === '#feedback' ? 'feedback' : 'login'),
    () => null,
  );
  const { trackEvent } = useTracking();
  const reportedHelpVisit = useRef(false);
  const [isI18nReady, setIsI18nReady] = useState(false);
  const userInfo = useUserStore(state => state.userInfo);
  const isLoggedIn = useUserStore(state => state.isLoggedIn);
  const logout = useUserStore(state => state.logout);
  const loginSessionResetCheckedRef = useRef(false);
  const [logoSrc, setLogoSrc] = useState<string | StaticImageData>(
    environment.logoWideUrl || logoHorizontal,
  );

  const logoWideUrl = useEnvStore((state: EnvStoreState) => state.logoWideUrl);
  const runtimeLoginMethods = useEnvStore(
    (state: EnvStoreState) => state.loginMethodsEnabled,
  );
  const runtimeDefaultLoginMethod = useEnvStore(
    (state: EnvStoreState) => state.defaultLoginMethod,
  );
  const runtimeConfigLoaded = useEnvStore(
    (state: EnvStoreState) => state.runtimeConfigLoaded,
  );

  useEffect(() => {
    setLogoSrc(logoWideUrl || environment.logoWideUrl || logoHorizontal);
  }, [logoWideUrl]);

  const normalizedMethods = useMemo(() => {
    const fallback = environment.loginMethodsEnabled;
    const runtimeValue = runtimeLoginMethods as string | string[] | undefined;

    if (Array.isArray(runtimeValue) && runtimeValue.length > 0) {
      return runtimeValue;
    }
    if (typeof runtimeValue === 'string') {
      const parsed = runtimeValue
        .split(',')
        .map(method => method.trim())
        .filter(Boolean);
      if (parsed.length > 0) {
        return parsed;
      }
    }
    return fallback;
  }, [runtimeLoginMethods]);

  const defaultMethod =
    typeof runtimeDefaultLoginMethod === 'string' &&
    runtimeDefaultLoginMethod.trim() !== ''
      ? runtimeDefaultLoginMethod
      : environment.defaultLoginMethod;

  const isPhoneEnabled = normalizedMethods.includes('phone');
  const isEmailEnabled = normalizedMethods.includes('email');
  const isGoogleEnabled = normalizedMethods.includes('google');
  const isPasswordEnabled = normalizedMethods.includes('password');

  const availableMethods = useMemo<LoginMethod[]>(() => {
    const methods: LoginMethod[] = [];
    if (isPhoneEnabled) methods.push('phone');
    if (isEmailEnabled) methods.push('email');
    if (isGoogleEnabled) methods.push('google');
    if (isPasswordEnabled) methods.push('password');
    return methods;
  }, [isEmailEnabled, isGoogleEnabled, isPhoneEnabled, isPasswordEnabled]);

  const initialLoginMethod = useMemo<LoginMethod>(() => {
    const normalizedDefault = defaultMethod as LoginMethod;
    if (normalizedDefault && availableMethods.includes(normalizedDefault)) {
      return normalizedDefault;
    }
    return availableMethods[0] ?? 'phone';
  }, [availableMethods, defaultMethod]);

  const [loginMethod, setLoginMethod] =
    useState<LoginMethod>(initialLoginMethod);
  const [language, setLanguage] = useState<string | null>(null);
  const manualLanguageRef = useRef(false);

  useEffect(() => {
    setLoginMethod(initialLoginMethod);
  }, [initialLoginMethod]);

  const searchParams = useSearchParams();
  const isInitialized = useUserStore(state => state.isInitialized);
  const [referralMetadata, setReferralMetadata] =
    useState<ReferralLoginMetadata>({});

  useEffect(() => {
    const inviteCode = searchParams.get('invite_code');
    if (inviteCode) {
      setReferralMetadata(
        saveReferralContext({
          invite_code: inviteCode,
          referral_session_id:
            searchParams.get('referral_session_id') || undefined,
          referral_entry_source: 'invite_link',
        }),
      );
      return;
    }

    setReferralMetadata(readReferralContext());
  }, [searchParams]);

  useEffect(() => {
    if (
      authMode !== 'login' ||
      !isInitialized ||
      loginSessionResetCheckedRef.current
    ) {
      return;
    }

    loginSessionResetCheckedRef.current = true;
    if (!isLoggedIn) {
      return;
    }

    void logout(false).catch(() => {
      loginSessionResetCheckedRef.current = false;
    });
  }, [authMode, isInitialized, isLoggedIn, logout]);

  const resolveRedirectPath = useCallback(() => {
    const fallback = '/admin';
    const redirect = searchParams.get('redirect');
    if (!redirect || redirect.charAt(0) !== '/') {
      return fallback;
    }
    // Default to course tab rather than orders when no explicit redirect
    if (redirect === '/admin/orders') {
      return fallback;
    }
    return redirect;
  }, [searchParams]);

  const loginContext = useMemo(() => {
    const redirectPath = resolveRedirectPath();
    return redirectPath.startsWith('/admin') ? 'admin' : 'default';
  }, [resolveRedirectPath]);
  const courseIdFromRedirect = useMemo(() => {
    const redirectPath = resolveRedirectPath();
    const match = redirectPath.match(/^\/c\/([^/?#]+)/);
    if (!match?.[1]) {
      return '';
    }
    try {
      return decodeURIComponent(match[1]);
    } catch {
      return match[1];
    }
  }, [resolveRedirectPath]);

  const handleAuthSuccess = useCallback(() => {
    router.replace(resolveRedirectPath());
  }, [resolveRedirectPath, router]);

  const handleBackToLogin = () => {
    if (window.history.state?.loginHelpFromLogin) {
      window.history.back();
    } else {
      window.location.replace('#login');
    }
  };

  const { t, ready } = useTranslation();

  useEffect(() => {
    if (!isInitialized) {
      return;
    }

    const preferred = userInfo?.language
      ? normalizeLanguage(userInfo.language)
      : null;
    const nextLanguage = normalizeLanguage(
      preferred ?? (i18n.language || browserLanguage),
    );

    if (!nextLanguage) {
      return;
    }

    if (language === nextLanguage) {
      manualLanguageRef.current = false;
      return;
    }

    if (manualLanguageRef.current) {
      return;
    }

    let isCancelled = false;

    setIsI18nReady(false);

    const applyLanguage = async () => {
      try {
        await i18n.changeLanguage(nextLanguage);
        if (!isCancelled) {
          setLanguage(nextLanguage);
        }
      } catch {
        // Ignore language switch failures and keep previous language.
      }
    };

    applyLanguage();

    return () => {
      isCancelled = true;
    };
  }, [isInitialized, language, userInfo]);

  const handleManualLanguageChange = useCallback(
    async (value: string) => {
      const normalized = normalizeLanguage(value);
      if (!normalized || normalized === language) {
        return;
      }

      manualLanguageRef.current = true;
      setIsI18nReady(false);

      try {
        await i18n.changeLanguage(normalized);
        setLanguage(normalized);
      } catch {
        // Ignore manual language switch failures and keep current language.
      }
    },
    [language],
  );

  // Monitor i18n ready state to prevent language flash
  useEffect(() => {
    if (!language) {
      return;
    }

    const resolvedLanguage = i18n.resolvedLanguage ?? i18n.language;
    const defaultNamespaceOption = i18n.options.defaultNS;
    const defaultNamespace = Array.isArray(defaultNamespaceOption)
      ? defaultNamespaceOption[0]
      : (defaultNamespaceOption ?? 'common');
    const hasBundle = i18n.hasResourceBundle(language, defaultNamespace);

    if (!ready || resolvedLanguage !== language) {
      return;
    }

    if (hasBundle) {
      setIsI18nReady(true);
    }
  }, [language, ready]);

  useEffect(() => {
    if (!language || !ready) {
      return;
    }

    const resolvedLanguage = i18n.resolvedLanguage ?? i18n.language;
    if (resolvedLanguage !== language) {
      return;
    }

    document.title = t('module.auth.title');
  }, [language, ready, t]);

  // Successful login handlers own navigation. An automatic redirect here
  // would race the login-page guest-session reset above.

  const [googleTermsAccepted, setGoogleTermsAccepted] = useState(false);
  const [isGoogleLoading, setIsGoogleLoading] = useState(false);
  const [showTermsDialog, setShowTermsDialog] = useState(false);

  const { startGoogleLogin } = useGoogleAuth({
    onSuccess: (_, redirectPath) => {
      router.replace(redirectPath);
    },
    onError: () => {
      setIsGoogleLoading(false);
    },
  });

  const doGoogleLogin = useCallback(async () => {
    try {
      setIsGoogleLoading(true);
      await startGoogleLogin({
        redirectPath: resolveRedirectPath(),
        language: language ?? undefined,
      });
    } catch {
      setIsGoogleLoading(false);
    }
  }, [language, resolveRedirectPath, startGoogleLogin]);

  const handleGoogleSignIn = useCallback(async () => {
    if (!isGoogleEnabled) {
      return;
    }

    if (!googleTermsAccepted) {
      setShowTermsDialog(true);
      return;
    }

    await doGoogleLogin();
  }, [doGoogleLogin, googleTermsAccepted, isGoogleEnabled]);

  const handleTermsConfirm = useCallback(async () => {
    setGoogleTermsAccepted(true);
    setShowTermsDialog(false);
    // Auto start Google login after terms accepted
    await doGoogleLogin();
  }, [doGoogleLogin]);

  const handleTermsCancel = useCallback(() => {
    setShowTermsDialog(false);
  }, []);

  const isPasswordEmailOnly =
    isPasswordEnabled && !isPhoneEnabled && (isEmailEnabled || isGoogleEnabled);

  const renderLoginContent = useCallback(
    (method: LoginMethod) => {
      switch (method) {
        case 'phone':
          return (
            <PhoneLogin
              onLoginSuccess={handleAuthSuccess}
              loginContext={loginContext}
              courseId={courseIdFromRedirect || undefined}
              referralMetadata={referralMetadata}
            />
          );
        case 'email':
          return (
            <EmailLogin
              onLoginSuccess={handleAuthSuccess}
              loginContext={loginContext}
              courseId={courseIdFromRedirect || undefined}
              referralMetadata={referralMetadata}
            />
          );
        case 'google':
          return (
            <div className='space-y-3'>
              <GoogleLoginButton
                onClick={handleGoogleSignIn}
                loading={isGoogleLoading}
                disabled={isGoogleLoading}
              />
              <TermsCheckbox
                checked={googleTermsAccepted}
                onCheckedChange={setGoogleTermsAccepted}
                disabled={isGoogleLoading}
              />
            </div>
          );
        case 'password':
          return (
            <PasswordLogin
              onLoginSuccess={handleAuthSuccess}
              supportEmailIdentifier={isEmailEnabled || isGoogleEnabled}
              forceEmailIdentifier={isPasswordEmailOnly}
            />
          );
        default:
          return null;
      }
    },
    [
      handleAuthSuccess,
      handleGoogleSignIn,
      googleTermsAccepted,
      isGoogleLoading,
      loginContext,
      courseIdFromRedirect,
      referralMetadata,
      isEmailEnabled,
      isGoogleEnabled,
      isPasswordEmailOnly,
    ],
  );

  const shouldShowTabs = availableMethods.length > 1;
  const isChinese = language === 'zh-CN';
  const hideLoginHeading = authMode === 'login';
  const resolvedLogo = logoSrc || logoHorizontal;
  const pageReady =
    runtimeConfigLoaded && isI18nReady && !!language && authMode !== null;

  useEffect(() => {
    if (authMode !== 'feedback') {
      reportedHelpVisit.current = false;
    } else if (pageReady && !reportedHelpVisit.current) {
      reportedHelpVisit.current = true;
      void trackEvent('learner_login_help_open', {});
    }
  }, [authMode, pageReady, trackEvent]);

  // Show loading state until translations are ready
  if (!pageReady) {
    return (
      <div className='min-h-screen flex items-center justify-center bg-gray-50 px-2 dark:bg-gray-900'>
        <div className='w-full max-w-xl space-y-2'>
          <div className='flex flex-col items-center'>
            <Image
              className='dark:invert'
              src={resolvedLogo}
              alt='AI-Shifu'
              width={180}
              height={40}
              priority
            />
          </div>
          <Card>
            <CardContent className='flex items-center justify-center py-8'>
              <div className='animate-spin rounded-full h-8 w-8 border-b-2 border-primary'></div>
            </CardContent>
          </Card>
        </div>
      </div>
    );
  }
  return (
    <>
      <TermsConfirmDialog
        open={showTermsDialog}
        onOpenChange={setShowTermsDialog}
        onConfirm={handleTermsConfirm}
        onCancel={handleTermsCancel}
      />
      <div className='min-h-screen flex items-center justify-center px-2 py-4'>
        <div
          className='w-full max-w-xl space-y-2'
          data-testid='login-page'
        >
          <div
            dir='ltr'
            className='grid grid-cols-[1fr_minmax(0,auto)_1fr] items-start'
          >
            <h2 className='col-start-2 flex justify-center pb-2 font-semibold'>
              <Image
                className='dark:invert'
                src={resolvedLogo}
                alt='AI-Shifu'
                width={180}
                height={40}
                priority
              />
            </h2>
            <div className='justify-self-end'>
              <LanguageSelect
                analyticsSurface='login'
                language={language}
                onSetLanguage={handleManualLanguageChange}
                variant='login'
              />
            </div>
          </div>
          <Card
            id={authMode}
            data-testid='login-card'
          >
            <CardHeader className={hideLoginHeading ? 'sr-only' : undefined}>
              {authMode === 'login' && (
                <CardTitle className='text-xl text-center'>
                  {t('module.auth.title')}
                </CardTitle>
              )}
              {authMode === 'feedback' && (
                <>
                  <CardTitle className='text-xl text-center'>
                    {t('module.auth.feedback')}
                  </CardTitle>
                  <CardDescription className='text-sm text-center'>
                    {t('module.auth.feedback')}
                  </CardDescription>
                </>
              )}
            </CardHeader>

            <CardContent className={hideLoginHeading ? 'pt-6' : undefined}>
              {authMode === 'login' && (
                <div className='space-y-6'>
                  {availableMethods.length > 0 ? (
                    shouldShowTabs ? (
                      <Tabs
                        value={loginMethod}
                        onValueChange={value =>
                          setLoginMethod(value as LoginMethod)
                        }
                        className='w-full'
                      >
                        <TabsList
                          className='grid w-full'
                          style={{
                            gridTemplateColumns: `repeat(${availableMethods.length}, minmax(0, 1fr))`,
                          }}
                        >
                          {availableMethods.map(method => (
                            <TabsTrigger
                              key={method}
                              value={method}
                            >
                              {method === 'phone'
                                ? t('module.auth.phoneTab')
                                : method === 'email'
                                  ? t('module.auth.email')
                                  : method === 'password'
                                    ? t('module.auth.passwordTab')
                                    : t('module.auth.googleTab')}
                            </TabsTrigger>
                          ))}
                        </TabsList>

                        {availableMethods.map(method => (
                          <TabsContent
                            key={method}
                            value={method}
                          >
                            {renderLoginContent(method)}
                          </TabsContent>
                        ))}
                      </Tabs>
                    ) : (
                      <div className='w-full'>
                        {availableMethods[0]
                          ? renderLoginContent(availableMethods[0])
                          : null}
                      </div>
                    )
                  ) : (
                    <p className='text-sm text-muted-foreground text-center'>
                      {t('module.auth.noLoginMethods')}
                    </p>
                  )}
                </div>
              )}

              {authMode === 'feedback' && (
                <FeedbackForm onComplete={handleBackToLogin} />
              )}
            </CardContent>
            <CardFooter className='flex flex-col items-center space-y-2'>
              {authMode === 'feedback' && (
                <button
                  onClick={handleBackToLogin}
                  className='text-primary hover:underline'
                >
                  {t('module.auth.backToLogin')}
                </button>
              )}
              {authMode !== 'feedback' && (
                <p className='text-sm text-muted-foreground'>
                  {isChinese && t('module.auth.problem')}
                  <a
                    href='#feedback'
                    onClick={openFeedback}
                    className='rounded-sm no-underline hover:text-foreground focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ring'
                  >
                    {isChinese
                      ? t('module.auth.submitFeedback')
                      : t('module.auth.problem')}
                  </a>
                </p>
              )}
            </CardFooter>
          </Card>
        </div>
      </div>
    </>
  );
}
