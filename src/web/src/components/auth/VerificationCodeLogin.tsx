'use client';

import type { I18nKey } from '@/types/i18n-keys';
import type React from 'react';

import {
  useCallback,
  useEffect,
  useLayoutEffect,
  useRef,
  useState,
} from 'react';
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
import { useTracking } from '@/hooks/use-tracking';
import i18n from '@/i18n';
import type { LoginIdentifierType } from '@/lib/login-identifiers';
import { cn } from '@/lib/utils';
import { isValidEmail, isValidPhoneNumber } from '@/lib/validators';
import type { ReferralLoginMetadata } from '@/types/referral';

import styles from './SignInError.module.css';

const VERIFICATION_CODE_LENGTH = 4;
const VERIFICATION_CODE_COOLDOWN_SECONDS = 60;
const CHINA_CALLING_CODE = '+86';

type VerificationCodeLoginProps = {
  mode: LoginIdentifierType;
  isActive?: boolean;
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
  isActive = true,
  onLoginSuccess,
  loginContext,
  courseId,
  referralMetadata,
}: VerificationCodeLoginProps) {
  const isPhone = mode === 'phone';
  const showCallingCode =
    isPhone && (i18n.resolvedLanguage ?? i18n.language) !== 'zh-CN';
  const { toast } = useToast();
  const { trackEvent } = useTracking();
  const { t } = useTranslation();
  const [isLoading, setIsLoading] = useState(false);
  const [identifier, setIdentifier] = useState('');
  const [verificationCode, setVerificationCode] = useState('');
  const [showCodeInput, setShowCodeInput] = useState(false);
  const [termsAccepted, setTermsAccepted] = useState(false);
  const [countdown, setCountdown] = useState(0);
  const [identifierErrorKey, setIdentifierErrorKey] = useState<I18nKey | null>(
    null,
  );
  const identifierError = identifierErrorKey && t(identifierErrorKey);
  const [captchaErrorKey, setCaptchaErrorKey] = useState<I18nKey | null>(null);
  const captchaError = captchaErrorKey ? t(captchaErrorKey) : undefined;
  const [codeErrorKey, setCodeErrorKey] = useState<
    'module.auth.otpExpired' | 'module.auth.otpInvalid' | null
  >(null);
  const codeError = codeErrorKey ? t(codeErrorKey) : '';
  const [pendingTermsAction, setPendingTermsAction] = useState<
    'sendCode' | 'signIn' | null
  >(null);
  const previousCountdownRef = useRef(0);
  const captchaRetryState = useRef({ pending: false });

  useLayoutEffect(() => {
    return () => {
      // Pending requests keep the object from the visit that started them.
      captchaRetryState.current = { pending: false };
    };
  }, [isPhone, isActive]);

  const { loginWithSmsCode, loginWithEmailCode, sendSmsCode, sendEmailCode } =
    useAuth({
      onSuccess: onLoginSuccess,
      onVerificationCodeError: setCodeErrorKey,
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
        emptyErrorKey: 'module.auth.phoneEmpty' as const,
        invalidErrorKey: 'module.auth.phoneError' as const,
        isValid: isValidPhoneNumber,
      }
    : {
        id: 'email-login',
        inputType: 'email',
        autoComplete: 'email',
        label: t('module.auth.email'),
        placeholder: t('module.auth.emailPlaceholder'),
        emptyErrorKey: 'module.auth.emailEmpty' as const,
        invalidErrorKey: 'module.auth.emailError' as const,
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
      captchaRetryState.current.pending = false;
      setCaptchaCode('');
      if (options?.clearError) {
        setCaptchaErrorKey(null);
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
      setIdentifierErrorKey(identifierConfig.emptyErrorKey);
      return false;
    }
    if (!identifierConfig.isValid(normalizedValue)) {
      setIdentifierErrorKey(identifierConfig.invalidErrorKey);
      return false;
    }
    setIdentifierErrorKey(null);
    return true;
  };

  const handleIdentifierChange = (
    event: React.ChangeEvent<HTMLInputElement>,
  ) => {
    const value = event.target.value;
    if (normalizeIdentifier(value) !== normalizeIdentifier(identifier)) {
      setCodeErrorKey(null);
    }
    setIdentifier(value);
    if (!isPhone && showCodeInput && countdown === 0) {
      setShowCodeInput(false);
      setVerificationCode('');
    }
    if (value) {
      validateIdentifier(value);
    } else {
      setIdentifierErrorKey(null);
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
        const formVisit = captchaRetryState.current;
        const isNetworkRetry = formVisit.pending;
        formVisit.pending = false;
        const captchaTicket = await verifyCaptcha(
          key => {
            setCaptchaErrorKey(key);
            resetCaptchaChallenge();
          },
          () => {
            formVisit.pending = true;
          },
        );
        if (isNetworkRetry && captchaRetryState.current === formVisit) {
          void trackEvent('learner_sms_captcha_retry_result', {
            outcome: captchaTicket ? 'success' : 'failed',
          });
        }
        if (!captchaTicket) {
          return;
        }
        result = await sendSmsCode(normalizedIdentifier, captchaTicket);
      } else {
        result = await sendEmailCode(normalizedIdentifier);
      }

      startCountdown();
      setCodeErrorKey(null);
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
        'data-failure-category': 'verification',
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
      setCodeErrorKey(null);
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
    } else if (pendingTermsAction === 'sendCode') {
      if (showCodeInput) {
        void trackEvent('learner_login_code_resend_resumed', {
          login_method: isPhone ? 'sms' : 'email',
        });
      }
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
        <div className='space-y-2'>
          <div className={isPhone ? 'flex' : undefined}>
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
            {phoneErrorId && (
              <span
                id={phoneErrorId}
                hidden
              >
                {identifierError}
              </span>
            )}
          </div>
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
              captchaRetryState.current.pending = false;
              setCaptchaCode(value);
              if (captchaError) {
                setCaptchaErrorKey(null);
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
                    setCodeErrorKey(null);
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
