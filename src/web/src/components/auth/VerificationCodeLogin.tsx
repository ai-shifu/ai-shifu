'use client';

import type React from 'react';

import { forwardRef, useCallback, useEffect, useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { Loader2 } from 'lucide-react';

import type { UserInfo } from '@/types';
import { SmsCaptchaDialog } from '@/components/auth/SmsCaptchaDialog';
import { TermsConfirmDialog } from '@/components/auth/TermsConfirmDialog';
import { TermsCheckbox } from '@/components/TermsCheckbox';
import { Button } from '@/components/ui/Button';
import { Input } from '@/components/ui/Input';
import { Label } from '@/components/ui/Label';
import { useAuth } from '@/hooks/use-auth';
import { useToast } from '@/hooks/use-toast';
import { useTracking } from '@/hooks/use-tracking';
import i18n from '@/i18n';
import type { LoginIdentifierType } from '@/lib/login-identifiers';
import { cn } from '@/lib/utils';
import { isValidEmail, isValidPhoneNumber } from '@/lib/validators';
import type { ReferralLoginMetadata } from '@/types/referral';

const VERIFICATION_CODE_LENGTH = 4;
const VERIFICATION_CODE_COOLDOWN_SECONDS = 60;
const CHINA_CALLING_CODE = '+86';

const WrappingPlaceholderInput = forwardRef<
  HTMLInputElement,
  React.ComponentPropsWithoutRef<typeof Input>
>(function WrappingPlaceholderInput({ placeholder, className, ...props }, ref) {
  return (
    <div className='grid min-w-0 grow shrink basis-40 grid-cols-1'>
      <Input
        {...props}
        ref={ref}
        placeholder={placeholder}
        className={cn(
          'peer col-start-1 row-start-1 h-full min-h-8 min-w-0 py-0 text-base placeholder:opacity-0 sm:text-sm',
          className,
        )}
      />
      <span
        aria-hidden='true'
        dir={props.dir}
        className='pointer-events-none invisible col-start-1 row-start-1 self-center border border-transparent px-3 py-1 text-start text-base leading-5 text-muted-foreground wrap-anywhere peer-placeholder-shown:visible peer-disabled:opacity-50 sm:text-sm'
      >
        {placeholder}
      </span>
    </div>
  );
});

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
  const { trackEvent } = useTracking();
  const [isLoading, setIsLoading] = useState(false);
  const [identifier, setIdentifier] = useState('');
  const [verificationCode, setVerificationCode] = useState('');
  const [showCodeInput, setShowCodeInput] = useState(false);
  const [termsAccepted, setTermsAccepted] = useState(false);
  const [countdown, setCountdown] = useState(0);
  const [identifierError, setIdentifierError] = useState('');
  const [showCaptchaDialog, setShowCaptchaDialog] = useState(false);
  const [termsAction, setTermsAction] = useState<'send' | 'login' | null>(null);
  const sendButtonRef = useRef<HTMLButtonElement>(null);
  const codeInputRef = useRef<HTMLInputElement>(null);
  const codeLabelRef = useRef<HTMLLabelElement>(null);
  const focusCodeAfterCaptcha = useRef(false);
  const { loginWithSmsCode, loginWithEmailCode, sendSmsCode, sendEmailCode } =
    useAuth({
      onSuccess: onLoginSuccess,
      loginContext,
      courseId,
    });
  const identifierConfig = isPhone
    ? {
        id: 'phone',
        inputType: 'tel',
        autoComplete: 'tel-national',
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

  const doSendCode = async (captchaTicket?: string): Promise<boolean> => {
    try {
      setIsLoading(true);
      const normalizedIdentifier = normalizeIdentifier(identifier);
      if (!isPhone && normalizedIdentifier !== identifier) {
        setIdentifier(normalizedIdentifier);
      }
      let result: { rateLimited: boolean };
      if (isPhone) {
        if (!captchaTicket) {
          return false;
        }
        result = await sendSmsCode(normalizedIdentifier, captchaTicket);
      } else {
        result = await sendEmailCode(normalizedIdentifier);
      }

      startCountdown();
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
      return true;
    } catch {
      // useAuth already reports non-rate-limit failures.
      return false;
    } finally {
      setIsLoading(false);
    }
  };

  const requestCode = async () => {
    if (!isPhone) {
      await doSendCode();
      return;
    }
    if (showCaptchaDialog) {
      return;
    }
    setShowCaptchaDialog(true);
    void trackEvent('learner_sms_captcha_open', {});
  };

  const handleSendCode = async () => {
    if (isLoading || countdown > 0 || !validateIdentifier(identifier)) {
      return;
    }
    if (!termsAccepted) {
      setTermsAction('send');
      return;
    }
    await requestCode();
  };

  const canSubmit =
    showCodeInput &&
    identifierConfig.isValid(normalizeIdentifier(identifier)) &&
    verificationCode.length === VERIFICATION_CODE_LENGTH &&
    !isLoading;

  const handleVerifyCode = async () => {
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
    if (!termsAccepted) {
      setTermsAction('login');
      return;
    }

    try {
      setIsLoading(true);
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
      void handleVerifyCode();
    }
  };

  const handleTermsConfirm = async () => {
    setTermsAccepted(true);
    setTermsAction(null);
    if (termsAction === 'send') {
      await requestCode();
    }
  };

  return (
    <>
      <TermsConfirmDialog
        open={termsAction !== null}
        onOpenChange={open => {
          if (!open) {
            setTermsAction(null);
          }
        }}
        onConfirm={handleTermsConfirm}
        onCancel={() => setTermsAction(null)}
      />
      {showCaptchaDialog && (
        <SmsCaptchaDialog
          onSendCode={doSendCode}
          onClose={codeSent => {
            focusCodeAfterCaptcha.current = codeSent;
            setShowCaptchaDialog(false);
          }}
          onCloseAutoFocus={event => {
            event.preventDefault();
            const target = focusCodeAfterCaptcha.current
              ? codeInputRef.current
              : sendButtonRef.current;
            (target?.disabled ? codeLabelRef.current : target)?.focus();
          }}
        />
      )}
      <div className='space-y-4'>
        <div className='space-y-2'>
          <Label
            htmlFor={identifierConfig.id}
            className={identifierError ? 'text-red-500' : ''}
          >
            {identifierConfig.label}
          </Label>
          <div
            dir={showCallingCode ? 'ltr' : undefined}
            className={cn(
              showCallingCode &&
                'flex min-h-8 rounded-md border border-input bg-background focus-within:outline focus-within:outline-1 focus-within:outline-ring',
              showCallingCode && identifierError && 'border-red-500',
            )}
          >
            {showCallingCode && (
              <span
                id='phone-country-code'
                className='flex shrink-0 items-center border-r border-inherit px-3 text-sm'
              >
                {CHINA_CALLING_CODE}
              </span>
            )}
            <WrappingPlaceholderInput
              id={identifierConfig.id}
              type={identifierConfig.inputType}
              dir={isPhone ? 'auto' : undefined}
              aria-describedby={
                showCallingCode ? 'phone-country-code' : undefined
              }
              placeholder={identifierConfig.placeholder}
              value={identifier}
              onChange={handleIdentifierChange}
              disabled={
                isLoading || (!isPhone && showCodeInput && countdown > 0)
              }
              autoComplete={identifierConfig.autoComplete}
              className={cn(
                showCallingCode && 'rounded-l-none border-0',
                !showCallingCode &&
                  identifierError &&
                  'border-red-500 focus-visible:ring-red-500',
              )}
            />
          </div>
          {identifierError && (
            <p className='text-xs text-red-500'>{identifierError}</p>
          )}
        </div>

        <div className='space-y-2'>
          <Label
            ref={codeLabelRef}
            tabIndex={-1}
            htmlFor={codeInputId}
          >
            {isPhone
              ? t('module.auth.smsVerificationCode')
              : t('module.auth.verificationCode')}
          </Label>
          <div className='flex flex-wrap items-center gap-2'>
            <WrappingPlaceholderInput
              ref={codeInputRef}
              id={codeInputId}
              type='text'
              placeholder={t('module.auth.verificationCodePlaceholder')}
              value={verificationCode}
              onChange={event =>
                setVerificationCode(
                  normalizeVerificationCode(event.target.value),
                )
              }
              onKeyDown={handleCodeKeyDown}
              disabled={isLoading || !showCodeInput}
              inputMode='numeric'
              autoComplete='one-time-code'
              name='one-time-code'
              pattern='[0-9]*'
              enterKeyHint='done'
            />
            <Button
              ref={sendButtonRef}
              aria-haspopup={isPhone ? 'dialog' : undefined}
              onClick={handleSendCode}
              disabled={
                isLoading ||
                showCaptchaDialog ||
                countdown > 0 ||
                !identifier ||
                !!identifierError
              }
              className='h-8 min-w-[100px] px-2 whitespace-nowrap'
            >
              {isLoading && !showCodeInput && !showCaptchaDialog ? (
                <Loader2 className='h-4 w-4 animate-spin mr-2' />
              ) : countdown > 0 ? (
                t('module.auth.secondsLater', { count: countdown })
              ) : (
                t('module.auth.sendVerificationCode')
              )}
            </Button>
          </div>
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
          onClick={handleVerifyCode}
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
