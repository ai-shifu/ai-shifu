'use client';

import type { I18nKey } from '@/types/i18n-keys';
import {
  requestFailureCategory,
  type FailureCategory,
} from '@/lib/toast-variant';
import type React from 'react';

import { useMemo, useState } from 'react';
import { Button } from '@/components/ui/Button';
import { Input } from '@/components/ui/Input';
import { Label } from '@/components/ui/Label';
import { Loader2, Eye, EyeOff } from 'lucide-react';
import { useToast } from '@/hooks/use-toast';
import { TermsCheckbox } from '@/components/TermsCheckbox';
import { TermsConfirmDialog } from '@/components/auth/TermsConfirmDialog';
import { useTranslation } from 'react-i18next';
import { useUserStore } from '@/store';
import apiService from '@/api';
import { cn } from '@/lib/utils';
import i18n from '@/i18n';
import { useTracking } from '@/hooks/use-tracking';
import {
  buildLoginAttemptAnalytics,
  buildLoginResultAnalytics,
} from '@/lib/login-analytics';

import styles from './SignInError.module.css';

const EMAIL_PATTERN = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;
// Mirrors the backend username format: a leading letter keeps usernames
// distinct from phone numbers, and the missing "@" from email addresses.
const USERNAME_PATTERN = /^[a-z][a-z0-9_.-]{2,31}$/;
const INVALID_CREDENTIALS_CODE = 1016;

interface PasswordLoginProps {
  onLoginSuccess: () => void;
  supportEmailIdentifier?: boolean;
  forceEmailIdentifier?: boolean;
}

export function PasswordLogin({
  onLoginSuccess,
  supportEmailIdentifier = true,
  forceEmailIdentifier = false,
}: PasswordLoginProps) {
  const { toast } = useToast();
  const { login } = useUserStore();
  const { t } = useTranslation();
  const { trackEvent } = useTracking();

  const [identifier, setIdentifier] = useState('');
  const [password, setPassword] = useState('');
  const [isLoading, setIsLoading] = useState(false);
  const [termsAccepted, setTermsAccepted] = useState(false);
  const [showTermsDialog, setShowTermsDialog] = useState(false);
  const [showPassword, setShowPassword] = useState(false);
  const [identifierErrorKey, setIdentifierErrorKey] = useState<I18nKey | null>(
    null,
  );
  const identifierError = identifierErrorKey && t(identifierErrorKey);
  const [passwordErrorKey, setPasswordErrorKey] = useState<I18nKey | null>(
    null,
  );
  const passwordError = passwordErrorKey && t(passwordErrorKey);
  const [credentialsRejected, setCredentialsRejected] = useState(false);
  const credentialsErrorId = credentialsRejected
    ? 'password-login-error'
    : undefined;
  const isEmailOnlyIdentifier = forceEmailIdentifier;
  const identifierTexts = useMemo(() => {
    if (isEmailOnlyIdentifier) {
      return {
        label: t('module.auth.identifierEmailOrUsername'),
        placeholder: t('module.auth.identifierEmailOrUsernamePlaceholder'),
        emptyErrorKey: 'module.auth.identifierEmailOrUsernameEmpty' as const,
      };
    }
    return supportEmailIdentifier
      ? {
          label: t('module.auth.identifier'),
          placeholder: t('module.auth.identifierPlaceholder'),
          emptyErrorKey: 'module.auth.identifierEmpty' as const,
        }
      : {
          label: t('module.auth.identifierPhoneOrUsername'),
          placeholder: t('module.auth.identifierPhoneOrUsernamePlaceholder'),
          emptyErrorKey: 'module.auth.identifierPhoneOrUsernameEmpty' as const,
        };
  }, [isEmailOnlyIdentifier, supportEmailIdentifier, t]);

  const validateIdentifier = (value: string) => {
    const normalizedValue = value.trim();
    if (!normalizedValue) {
      setIdentifierErrorKey(identifierTexts.emptyErrorKey);
      return false;
    }
    if (
      isEmailOnlyIdentifier &&
      !EMAIL_PATTERN.test(normalizedValue) &&
      !USERNAME_PATTERN.test(normalizedValue.toLowerCase())
    ) {
      setIdentifierErrorKey('module.auth.identifierEmailOrUsernameError');
      return false;
    }
    setIdentifierErrorKey(null);
    return true;
  };

  const validatePassword = (value: string) => {
    if (!value) {
      setPasswordErrorKey('module.auth.passwordEmpty');
      return false;
    }
    // Login form only checks non-empty; password strength is enforced
    // by set_password / change_password / reset_password endpoints.
    setPasswordErrorKey(null);
    return true;
  };

  const handleIdentifierChange = (e: React.ChangeEvent<HTMLInputElement>) => {
    const value = e.target.value;
    setCredentialsRejected(false);
    setIdentifier(value);
    if (value) validateIdentifier(value);
    else setIdentifierErrorKey(null);
  };

  const handlePasswordChange = (e: React.ChangeEvent<HTMLInputElement>) => {
    const value = e.target.value;
    setCredentialsRejected(false);
    setPassword(value);
    if (value) validatePassword(value);
    else setPasswordErrorKey(null);
  };

  const showLoginFailure = (
    message: string,
    code: number | undefined,
    failureCategory: FailureCategory,
  ) => {
    const rejected = code === INVALID_CREDENTIALS_CODE;
    setCredentialsRejected(rejected);
    toast({
      'data-failure-category': failureCategory,
      title: t('module.auth.failed'),
      description: rejected
        ? t('module.auth.wrongUsernameOrPassword')
        : message,
      variant: 'destructive',
    });
  };

  const doLogin = async (skipTermsCheck?: boolean) => {
    if (!validateIdentifier(identifier) || !validatePassword(password)) {
      return;
    }

    if (!skipTermsCheck && !termsAccepted) {
      setShowTermsDialog(true);
      return;
    }

    trackEvent('learner_login_attempt', buildLoginAttemptAnalytics('password'));

    let loginCommitted = false;
    try {
      setIsLoading(true);
      setCredentialsRejected(false);
      const response = await apiService.loginPassword(
        {
          identifier: identifier.trim(),
          password,
          language: i18n.language,
        },
        { skipErrorToast: true },
      );

      if (response.code === 0 && response.data) {
        toast({ title: t('module.auth.success') });
        await login(response.data.userInfo, response.data.token);
        loginCommitted = true;
        trackEvent(
          'learner_login_result',
          buildLoginResultAnalytics('password', 'success'),
        );
        onLoginSuccess();
      } else {
        const failureCategory =
          response.code === 1039 ? 'rate_limited' : 'credentials_rejected';
        trackEvent(
          'learner_login_result',
          buildLoginResultAnalytics('password', 'failed', failureCategory),
        );
        showLoginFailure(
          response.message || response.msg || t('common.core.networkError'),
          response.code,
          requestFailureCategory(response, 'verification'),
        );
      }
    } catch (error: unknown) {
      if (!loginCommitted) {
        trackEvent(
          'learner_login_result',
          buildLoginResultAnalytics('password', 'failed', 'request_failed'),
        );
      }
      const code =
        !loginCommitted &&
        error instanceof Error &&
        'code' in error &&
        typeof error.code === 'number'
          ? error.code
          : undefined;
      showLoginFailure(
        (error instanceof Error && error.message) ||
          t('common.core.networkError'),
        code,
        loginCommitted
          ? 'operation'
          : requestFailureCategory(
              error,
              error instanceof Error && error.message
                ? 'unavailable'
                : 'network',
            ),
      );
    } finally {
      setIsLoading(false);
    }
  };

  const handleKeyDown = (e: React.KeyboardEvent<HTMLInputElement>) => {
    if (e.key === 'Enter' && !isLoading) {
      e.preventDefault();
      doLogin();
    }
  };

  const handleTermsConfirm = async () => {
    setTermsAccepted(true);
    setShowTermsDialog(false);
    await doLogin(true);
  };

  const handleTermsCancel = () => {
    setShowTermsDialog(false);
  };

  return (
    <>
      <TermsConfirmDialog
        open={showTermsDialog}
        onOpenChange={setShowTermsDialog}
        onConfirm={handleTermsConfirm}
        onCancel={handleTermsCancel}
      />
      <div className='space-y-4'>
        <div className='space-y-4'>
          <div className='space-y-2'>
            <Label
              htmlFor='identifier'
              className={
                identifierError || credentialsRejected ? 'text-red-500' : ''
              }
            >
              {identifierTexts.label}
            </Label>
            <Input
              id='identifier'
              data-bidi='ltr'
              type='text'
              autoComplete='username'
              autoCapitalize='none'
              placeholder={identifierTexts.placeholder}
              value={identifier}
              onChange={handleIdentifierChange}
              onKeyDown={handleKeyDown}
              disabled={isLoading}
              aria-invalid={credentialsRejected || undefined}
              aria-describedby={credentialsErrorId}
              className={cn(
                'text-base max-[374px]:px-2 sm:text-sm',
                (identifierError || credentialsRejected) &&
                  'border-red-500 focus-visible:ring-red-500 placeholder:text-muted-foreground',
                credentialsRejected && styles.glow,
                credentialsRejected && styles.shake,
              )}
            />
            {identifierError && (
              <p className='text-xs text-red-500'>{identifierError}</p>
            )}
          </div>

          <div className='space-y-2'>
            <Label
              htmlFor='password'
              className={
                passwordError || credentialsRejected ? 'text-red-500' : ''
              }
            >
              {t('module.auth.password')}
            </Label>
            <div
              className={cn('relative', credentialsRejected && styles.shake)}
            >
              <Input
                id='password'
                data-bidi='ltr'
                type={showPassword ? 'text' : 'password'}
                placeholder={t('module.auth.passwordPlaceholder')}
                value={password}
                onChange={handlePasswordChange}
                onKeyDown={handleKeyDown}
                disabled={isLoading}
                aria-invalid={credentialsRejected || undefined}
                aria-describedby={credentialsErrorId}
                className={cn(
                  'text-base sm:text-sm pr-10',
                  (passwordError || credentialsRejected) &&
                    'border-red-500 focus-visible:ring-red-500 placeholder:text-muted-foreground',
                  credentialsRejected && styles.glow,
                )}
              />
              <button
                type='button'
                className='absolute right-3 top-1/2 -translate-y-1/2 text-muted-foreground hover:text-foreground'
                onClick={() => setShowPassword(!showPassword)}
                tabIndex={-1}
                aria-label={
                  showPassword
                    ? t('module.auth.hidePassword')
                    : t('module.auth.showPassword')
                }
              >
                {showPassword ? (
                  <EyeOff className='h-4 w-4' />
                ) : (
                  <Eye className='h-4 w-4' />
                )}
              </button>
            </div>
            {passwordError && (
              <p className='text-xs text-red-500'>{passwordError}</p>
            )}
          </div>
          {credentialsErrorId && (
            <p
              id={credentialsErrorId}
              className='sr-only'
            >
              {t('module.auth.wrongUsernameOrPassword')}
            </p>
          )}
        </div>

        <div className='mt-2'>
          <TermsCheckbox
            checked={termsAccepted}
            onCheckedChange={setTermsAccepted}
            disabled={isLoading}
          />
        </div>

        <Button
          className='w-full h-8'
          onClick={() => doLogin()}
          disabled={isLoading || !identifier || !password}
        >
          {isLoading ? <Loader2 className='h-4 w-4 animate-spin mr-2' /> : null}
          {t('module.auth.login')}
        </Button>
      </div>
    </>
  );
}
