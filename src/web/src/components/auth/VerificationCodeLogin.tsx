'use client';

import type React from 'react';

import { useCallback, useEffect, useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { Loader2 } from 'lucide-react';

import type { UserInfo } from '@/types';
import { ImageCaptchaInput } from '@/components/auth/ImageCaptchaInput';
import { TermsConfirmDialog } from '@/components/auth/TermsConfirmDialog';
import { TermsCheckbox } from '@/components/TermsCheckbox';
import { Button } from '@/components/ui/Button';
import { Input } from '@/components/ui/Input';
import { Label } from '@/components/ui/Label';
import { useAuth } from '@/hooks/use-auth';
import { useCaptchaTicket } from '@/hooks/use-captcha-ticket';
import { useToast } from '@/hooks/use-toast';
import i18n from '@/i18n';
import type { LoginIdentifierType } from '@/lib/login-identifiers';
import { cn } from '@/lib/utils';
import { isValidEmail, isValidPhoneNumber } from '@/lib/validators';
import type { ReferralLoginMetadata } from '@/types/referral';

import styles from './SignInError.module.css';

const VERIFICATION_CODE_LENGTH = 4;
const VERIFICATION_CODE_COOLDOWN_SECONDS = 60;
const CAPTCHA_INCORRECT = 1009;
const CAPTCHA_EXPIRED = 1010;
const CHINA_CALLING_CODE = '+86';

type VerificationCodeLoginProps = {
  mode: LoginIdentifierType;
  onLoginSuccess: (userInfo: UserInfo) => void;
  loginContext?: string;
  courseId?: string;
  referralMetadata?: ReferralLoginMetadata;
};

const normalizeVerificationCode = (rawValue: string): string => {
  const digits = rawValue.replace(/\D/g, '');
  if (!digits) {
    return '';
  }

  const capped = digits.slice(0, VERIFICATION_CODE_LENGTH * 2);
  const primary = capped.slice(0, VERIFICATION_CODE_LENGTH);
  if (capped.length > VERIFICATION_CODE_LENGTH) {
    const duplicateCandidate = capped.slice(
      VERIFICATION_CODE_LENGTH,
      VERIFICATION_CODE_LENGTH * 2,
    );
    if (duplicateCandidate === primary) {
      return primary;
    }
  }
  return primary;
};

export function VerificationCodeLogin({
  mode,
  onLoginSuccess,
  loginContext,
  courseId,
  referralMetadata,
}: VerificationCodeLoginProps) {
  const isPhone = mode === 'phone';
  const showCallingCode =
    isPhone && (i18n.resolvedLanguage ?? i18n.language) !== 'zh-CN';
  const { toast } = useToast();
  const { t } = useTranslation();
  const [isLoading, setIsLoading] = useState(false);
  const [identifier, setIdentifier] = useState('');
  const [verificationCode, setVerificationCode] = useState('');
  const [showCodeInput, setShowCodeInput] = useState(false);
  const [termsAccepted, setTermsAccepted] = useState(false);
  const [countdown, setCountdown] = useState(0);
  const [identifierError, setIdentifierError] = useState('');
  const [captchaError, setCaptchaError] = useState('');
  const [codeError, setCodeError] = useState('');
  const [pendingTermsAction, setPendingTermsAction] = useState<
    'sendCode' | 'signIn' | null
  >(null);
  const previousCountdownRef = useRef(0);
  const { loginWithSmsCode, loginWithEmailCode, sendSmsCode, sendEmailCode } =
    useAuth({
      onSuccess: onLoginSuccess,
      onVerificationCodeError: setCodeError,
      loginContext,
      courseId,
    });
  const {
    captchaImage,
    captchaCode,
    setCaptchaCode,
    isCaptchaLoading,
    refreshCaptcha,
    verifyCaptcha,
  } = useCaptchaTicket(isPhone);

  const identifierConfig = isPhone
    ? {
        id: 'phone',
        inputType: 'text',
        autoComplete: undefined,
        label: t('module.auth.phone'),
        placeholder: t('module.auth.phonePlaceholder'),
        emptyError: t('module.auth.phoneEmpty'),
        invalidError: t('module.auth.phoneError'),
        isValid: isValidPhoneNumber,
      }
    : {
        id: 'email-login',
        inputType: 'email',
        autoComplete: 'email',
        label: t('module.auth.email'),
        placeholder: t('module.auth.emailPlaceholder'),
        emptyError: t('module.auth.emailEmpty'),
        invalidError: t('module.auth.emailError'),
        isValid: isValidEmail,
      };
  const codeInputId = isPhone ? 'otp' : 'email-code';
  const codeErrorId = `${codeInputId}-error`;
  const phoneErrorId = isPhone && identifierError ? 'phone-error' : undefined;

  const startCountdown = useCallback(() => {
    setShowCodeInput(true);
    setCountdown(VERIFICATION_CODE_COOLDOWN_SECONDS);
  }, []);

  useEffect(() => {
    if (countdown <= 0) {
      return;
    }

    const timer = window.setTimeout(() => {
      setCountdown(current => Math.max(0, current - 1));
    }, 1000);

    return () => window.clearTimeout(timer);
  }, [countdown]);

  const resetCaptchaChallenge = useCallback(
    (options?: { clearError?: boolean }) => {
      if (!isPhone) {
        return;
      }
      setCaptchaCode('');
      if (options?.clearError) {
        setCaptchaError('');
      }
      void refreshCaptcha({ clearCode: false }).catch(() => {
        // The request layer reports failures; keep the current form usable.
      });
    },
    [isPhone, refreshCaptcha, setCaptchaCode],
  );

  useEffect(() => {
    if (isPhone && previousCountdownRef.current > 0 && countdown === 0) {
      resetCaptchaChallenge({ clearError: true });
    }
    previousCountdownRef.current = countdown;
  }, [countdown, isPhone, resetCaptchaChallenge]);

  const normalizeIdentifier = (value: string) =>
    isPhone ? value : value.trim();

  const validateIdentifier = (value: string): boolean => {
    const normalizedValue = normalizeIdentifier(value);
    if (!normalizedValue) {
      setIdentifierError(identifierConfig.emptyError);
      return false;
    }
    if (!identifierConfig.isValid(normalizedValue)) {
      setIdentifierError(identifierConfig.invalidError);
      return false;
    }
    setIdentifierError('');
    return true;
  };

  const handleIdentifierChange = (
    event: React.ChangeEvent<HTMLInputElement>,
  ) => {
    const value = event.target.value;
    if (normalizeIdentifier(value) !== normalizeIdentifier(identifier)) {
      setCodeError('');
    }
    setIdentifier(value);
    if (!isPhone && showCodeInput && countdown === 0) {
      setShowCodeInput(false);
      setVerificationCode('');
    }
    if (value) {
      validateIdentifier(value);
    } else {
      setIdentifierError('');
    }
  };

  const getCaptchaTicket = async (): Promise<string> => {
    if (!captchaCode.trim()) {
      setCaptchaError(t('module.auth.captchaRequired'));
      toast({
        title: t('module.auth.captchaRequired'),
        variant: 'destructive',
      });
      return '';
    }

    try {
      setCaptchaError('');
      return await verifyCaptcha();
    } catch (error: unknown) {
      const message =
        error instanceof Error
          ? error.message
          : t('module.auth.captchaVerifyFailed');
      const code =
        error instanceof Error && 'code' in error ? error.code : undefined;
      if (code === CAPTCHA_INCORRECT || code === CAPTCHA_EXPIRED) {
        setCaptchaError(message);
        resetCaptchaChallenge();
      }
      toast({
        title: t('module.auth.captchaVerifyFailed'),
        description: message,
        variant: 'destructive',
      });
      return '';
    }
  };

  const doSendCode = async () => {
    try {
      setIsLoading(true);
      const normalizedIdentifier = normalizeIdentifier(identifier);
      if (!isPhone && normalizedIdentifier !== identifier) {
        setIdentifier(normalizedIdentifier);
      }
      let result: { rateLimited: boolean };
      if (isPhone) {
        const captchaTicket = await getCaptchaTicket();
        if (!captchaTicket) {
          return;
        }
        result = await sendSmsCode(normalizedIdentifier, captchaTicket);
      } else {
        result = await sendEmailCode(normalizedIdentifier);
      }

      startCountdown();
      setCodeError('');
      const channelPrompt = isPhone
        ? t('module.auth.checkYourSms')
        : t('module.auth.checkYourEmail');
      const rateLimitMessage = isPhone
        ? t('server.user.smsSendTooFrequent')
        : t('server.user.emailSendTooFrequent');
      toast({
        title: result.rateLimited
          ? channelPrompt
          : t('module.auth.sendSuccess'),
        description: result.rateLimited ? rateLimitMessage : channelPrompt,
      });
    } catch {
      // useAuth already reports non-rate-limit failures.
    } finally {
      setIsLoading(false);
    }
  };

  const handleSendCode = async () => {
    if (!validateIdentifier(identifier)) {
      return;
    }
    if (!termsAccepted) {
      setPendingTermsAction('sendCode');
      return;
    }
    await doSendCode();
  };

  const canEnterCode = showCodeInput && !isLoading;
  const canSubmit =
    canEnterCode &&
    identifierConfig.isValid(normalizeIdentifier(identifier)) &&
    verificationCode.length === VERIFICATION_CODE_LENGTH;

  const handleVerifyCode = async (hasAcceptedTerms: boolean) => {
    const code = verificationCode.trim();
    const normalizedIdentifier = normalizeIdentifier(identifier);
    if (!code) {
      toast({
        title: t('module.auth.verificationCodeRequired'),
        variant: 'destructive',
      });
      return;
    }
    if (!canSubmit) {
      return;
    }
    if (!hasAcceptedTerms) {
      setPendingTermsAction('signIn');
      return;
    }

    try {
      setIsLoading(true);
      setCodeError('');
      if (isPhone) {
        await loginWithSmsCode(
          normalizedIdentifier,
          code,
          i18n.language,
          referralMetadata,
        );
      } else {
        await loginWithEmailCode(
          normalizedIdentifier,
          code,
          i18n.language,
          referralMetadata,
        );
      }
    } catch {
      // useAuth already reports login failures.
    } finally {
      setIsLoading(false);
    }
  };

  const handleCodeKeyDown = (event: React.KeyboardEvent<HTMLInputElement>) => {
    if (event.key === 'Enter' && canSubmit) {
      event.preventDefault();
      void handleVerifyCode(termsAccepted);
    }
  };

  const handleTermsConfirm = async () => {
    if (!pendingTermsAction) {
      return;
    }
    setTermsAccepted(true);
    setPendingTermsAction(null);
    if (pendingTermsAction === 'signIn') {
      await handleVerifyCode(true);
    } else if (!showCodeInput) {
      await doSendCode();
    }
  };

  return (
    <>
      <TermsConfirmDialog
        open={pendingTermsAction !== null}
        onOpenChange={open => {
          if (!open) {
            setPendingTermsAction(null);
          }
        }}
        onConfirm={handleTermsConfirm}
        onCancel={() => setPendingTermsAction(null)}
      />
      <div className='space-y-4'>
        <div className={isPhone ? 'mb-1' : 'space-y-2'}>
          <div className={isPhone ? 'mb-2 flex' : undefined}>
            <Label
              htmlFor={identifierConfig.id}
              className={identifierError ? 'text-red-500' : ''}
            >
              {identifierConfig.label}
            </Label>
          </div>
          <div className='relative'>
            {showCallingCode && (
              <span
                id='phone-country-code'
                dir='ltr'
                className='pointer-events-none absolute inset-y-px left-px flex w-11 items-center justify-center border-r border-input text-sm text-muted-foreground'
              >
                {CHINA_CALLING_CODE}
              </span>
            )}
            <Input
              id={identifierConfig.id}
              type={identifierConfig.inputType}
              aria-invalid={phoneErrorId ? true : undefined}
              aria-describedby={
                [showCallingCode && 'phone-country-code', phoneErrorId]
                  .filter(Boolean)
                  .join(' ') || undefined
              }
              placeholder={identifierConfig.placeholder}
              value={identifier}
              onChange={handleIdentifierChange}
              disabled={
                isLoading || (!isPhone && showCodeInput && countdown > 0)
              }
              autoComplete={identifierConfig.autoComplete}
              className={cn(
                'text-base sm:text-sm',
                showCallingCode && 'pl-14',
                identifierError &&
                  'border-red-500 focus-visible:ring-red-500 placeholder:text-muted-foreground',
                phoneErrorId && styles.glow,
              )}
            />
          </div>
          {isPhone && (
            <p
              id={phoneErrorId}
              aria-hidden={phoneErrorId ? undefined : true}
              className={cn(
                'mt-0.5 text-xs text-red-500',
                !phoneErrorId && 'invisible',
              )}
            >
              {identifierError || identifierConfig.invalidError}
            </p>
          )}
          {!isPhone && identifierError && (
            <p className='text-xs text-red-500'>{identifierError}</p>
          )}
        </div>

        {isPhone && (
          <ImageCaptchaInput
            value={captchaCode}
            image={captchaImage}
            label={t('module.auth.captchaPrompt')}
            placeholder={t('module.auth.captchaEntryPlaceholder')}
            isLoading={isCaptchaLoading}
            disabled={isLoading}
            error={captchaError}
            highlightError
            onChange={value => {
              setCaptchaCode(value);
              if (captchaError) {
                setCaptchaError('');
              }
            }}
            onRefresh={() => {
              resetCaptchaChallenge({ clearError: true });
            }}
          />
        )}

        <div className='space-y-2'>
          <Label
            htmlFor={codeInputId}
            className={codeError ? 'text-red-500' : undefined}
          >
            {isPhone
              ? t('module.auth.smsVerificationCode')
              : t('module.auth.verificationCode')}
          </Label>
          <div className='flex space-x-2'>
            <div
              className='flex-1 has-disabled:cursor-not-allowed'
              onPointerDown={
                canEnterCode ? undefined : event => event.preventDefault()
              }
            >
              <Input
                id={codeInputId}
                type='text'
                placeholder={t('module.auth.verificationCodePlaceholder')}
                value={verificationCode}
                onChange={event => {
                  const code = normalizeVerificationCode(event.target.value);
                  if (code !== verificationCode) {
                    setCodeError('');
                    setVerificationCode(code);
                  }
                }}
                onKeyDown={handleCodeKeyDown}
                disabled={!canEnterCode}
                tabIndex={canEnterCode ? undefined : -1}
                inputMode='numeric'
                autoComplete='one-time-code'
                name='one-time-code'
                pattern='[0-9]*'
                enterKeyHint='done'
                aria-invalid={codeError ? true : undefined}
                aria-describedby={codeError ? codeErrorId : undefined}
                className={cn(
                  'text-base sm:text-sm disabled:pointer-events-none',
                  codeError && 'border-red-500',
                  codeError && styles.glow,
                  codeError && styles.shake,
                )}
              />
            </div>
            <Button
              onClick={handleSendCode}
              disabled={
                isLoading ||
                (isPhone && isCaptchaLoading) ||
                countdown > 0 ||
                !identifier ||
                !!identifierError ||
                (isPhone && !captchaCode.trim())
              }
              className='h-8 min-w-[100px] px-2 whitespace-nowrap'
            >
              {isLoading && !showCodeInput ? (
                <Loader2 className='h-4 w-4 animate-spin mr-2' />
              ) : countdown > 0 ? (
                t('module.auth.secondsLater', { count: countdown })
              ) : (
                t('module.auth.sendVerificationCode')
              )}
            </Button>
          </div>
          {codeError && (
            <p
              id={codeErrorId}
              className='sr-only'
            >
              {codeError}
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
          onClick={() => void handleVerifyCode(termsAccepted)}
          disabled={!canSubmit}
        >
          {isLoading && showCodeInput ? (
            <Loader2 className='h-4 w-4 animate-spin mr-2' />
          ) : null}
          {t('module.auth.submitVerificationCode')}
        </Button>
      </div>
    </>
  );
}
