import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';

import type { I18nKey } from '@/types/i18n-keys';

import SettingBaseModal from './SettingBaseModal';
import { Button } from '@/components/ui/Button';
import { Input } from '@/components/ui/Input';
import { Label } from '@/components/ui/Label';
import { ImageCaptchaInput } from '@/components/auth/ImageCaptchaInput';
import { useToast } from '@/hooks/use-toast';
import { useCaptchaTicket } from '@/hooks/use-captcha-ticket';
import apiService from '@/api';
import i18n from '@/i18n';
import { useUserStore } from '@/store';
import { cn } from '@/lib/utils';

type VerificationMethod = 'phone' | 'email';

export const SetPasswordModal = ({
  open,
  onClose,
  onSuccess,
}: {
  open: boolean;
  onClose: () => void;
  onSuccess?: () => void;
}) => {
  const { t } = useTranslation();
  const { toast } = useToast();
  const userInfo = useUserStore(state => state.userInfo);

  const availableMethods = useMemo<VerificationMethod[]>(() => {
    const methods: VerificationMethod[] = [];
    if (userInfo?.mobile) methods.push('phone');
    if (userInfo?.email) methods.push('email');
    return methods;
  }, [userInfo?.email, userInfo?.mobile]);

  const [method, setMethod] = useState<VerificationMethod>(
    availableMethods[0] ?? 'phone',
  );
  const activeMethod = availableMethods.includes(method)
    ? method
    : (availableMethods[0] ?? 'phone');

  useEffect(() => {
    if (!open) {
      return;
    }
    if (availableMethods.length === 0) {
      return;
    }
    if (method !== activeMethod) {
      setMethod(activeMethod);
    }
  }, [activeMethod, availableMethods.length, method, open]);

  const identifier =
    activeMethod === 'phone' ? userInfo?.mobile || '' : userInfo?.email || '';

  const [code, setCode] = useState('');
  const [newPassword, setNewPassword] = useState('');
  const [confirmPassword, setConfirmPassword] = useState('');
  const [countdown, setCountdown] = useState(0);
  const [isSending, setIsSending] = useState(false);
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [passwordError, setPasswordError] = useState('');
  const [confirmError, setConfirmError] = useState('');
  const [captchaErrorKey, setCaptchaErrorKey] = useState<I18nKey | null>(null);
  const captchaError = captchaErrorKey ? t(captchaErrorKey) : undefined;
  const previousCountdownRef = useRef(0);
  const {
    captchaImage,
    captchaCode,
    setCaptchaCode,
    isCaptchaLoading,
    refreshCaptcha,
    verifyCaptcha,
  } = useCaptchaTicket(open && activeMethod === 'phone' && Boolean(identifier));

  useEffect(() => {
    if (!open) {
      return;
    }
    setCode('');
    setNewPassword('');
    setConfirmPassword('');
    setCountdown(0);
    setIsSending(false);
    setIsSubmitting(false);
    setPasswordError('');
    setConfirmError('');
    setCaptchaErrorKey(null);
  }, [open]);

  useEffect(() => {
    if (!open) {
      return;
    }
    if (countdown <= 0) {
      return;
    }

    const timer = setInterval(() => {
      setCountdown(prev => {
        if (prev <= 1) {
          clearInterval(timer);
          return 0;
        }
        return prev - 1;
      });
    }, 1000);

    return () => clearInterval(timer);
  }, [countdown, open]);

  useEffect(() => {
    if (!open || activeMethod !== 'phone') {
      previousCountdownRef.current = countdown;
      return;
    }
    if (previousCountdownRef.current > 0 && countdown === 0) {
      setCaptchaErrorKey(prev => (prev ? null : prev));
      void refreshCaptcha().catch(() => {});
    }
    previousCountdownRef.current = countdown;
  }, [activeMethod, countdown, open, refreshCaptcha]);

  const validatePassword = useCallback(
    (value: string) => {
      if (!value) {
        setPasswordError(t('module.auth.passwordEmpty'));
        return false;
      }
      if (value.length < 8) {
        setPasswordError(t('module.auth.passwordTooShort'));
        return false;
      }
      if (!/[a-zA-Z]/.test(value)) {
        setPasswordError(t('module.auth.passwordNeedsLetter'));
        return false;
      }
      if (!/[0-9]/.test(value)) {
        setPasswordError(t('module.auth.passwordNeedsDigit'));
        return false;
      }
      setPasswordError('');
      return true;
    },
    [t],
  );

  const validateConfirmPassword = useCallback(
    (password: string, value: string) => {
      if (!value) {
        setConfirmError(t('module.settings.confirmPasswordEmpty'));
        return false;
      }
      if (password !== value) {
        setConfirmError(t('module.settings.passwordMismatch'));
        return false;
      }
      setConfirmError('');
      return true;
    },
    [t],
  );

  const handleSendCode = useCallback(async () => {
    if (!identifier) {
      toast({
        'data-failure-category': 'verification',
        title: t('module.settings.noContactMethod'),
        variant: 'destructive',
      });
      return;
    }

    try {
      setIsSending(true);
      if (activeMethod === 'phone') {
        if (!captchaCode.trim()) {
          setCaptchaErrorKey('module.auth.captchaRequired');
          toast({
            'data-failure-category': 'verification',
            title: t('module.auth.captchaRequired'),
            variant: 'destructive',
          });
          return;
        }
        const captchaTicket = await verifyCaptcha(key => {
          if (
            key !== 'server.user.checkCodeError' &&
            key !== 'server.user.checkCodeExpired'
          ) {
            return;
          }
          setCaptchaErrorKey(key);
          setCaptchaCode('');
          void refreshCaptcha({ clearCode: false }).catch(() => {
            // The request layer reports failures; keep the current form usable.
          });
        });
        if (!captchaTicket) {
          return;
        }
        await apiService.sendSmsCode({
          mobile: identifier,
          captcha_ticket: captchaTicket,
          language: i18n.language,
        });
      } else {
        await apiService.sendEmailCode({
          email: identifier,
          language: i18n.language,
        });
      }

      toast({
        title: t('module.auth.sendSuccess'),
        description: t('module.settings.codeSent'),
      });
      setCountdown(60);
    } catch {
      // Errors are handled by request wrapper
    } finally {
      setIsSending(false);
    }
  }, [
    activeMethod,
    captchaCode,
    identifier,
    refreshCaptcha,
    setCaptchaCode,
    t,
    toast,
    verifyCaptcha,
  ]);

  const handleSubmit = useCallback(async () => {
    if (!identifier) {
      toast({
        'data-failure-category': 'verification',
        title: t('module.settings.noContactMethod'),
        variant: 'destructive',
      });
      return;
    }

    if (!code) {
      toast({
        'data-failure-category': 'verification',
        title: t('module.settings.verificationCodeRequired'),
        variant: 'destructive',
      });
      return;
    }

    const okPassword = validatePassword(newPassword);
    const okConfirm = validateConfirmPassword(newPassword, confirmPassword);
    if (!okPassword || !okConfirm) {
      return;
    }

    try {
      setIsSubmitting(true);
      await apiService.setPassword({
        identifier,
        code,
        new_password: newPassword,
      });

      toast({ title: t('module.settings.passwordSetSuccess') });
      onSuccess?.();
      onClose();
    } catch {
      // Errors are handled by request wrapper
    } finally {
      setIsSubmitting(false);
    }
  }, [
    code,
    confirmPassword,
    identifier,
    newPassword,
    onClose,
    onSuccess,
    t,
    toast,
    validateConfirmPassword,
    validatePassword,
  ]);

  const hasMultipleMethods = availableMethods.length > 1;
  const okDisabled =
    !identifier ||
    !code ||
    !newPassword ||
    !confirmPassword ||
    isSubmitting ||
    availableMethods.length === 0;

  return (
    <SettingBaseModal
      open={open}
      onClose={onClose}
      onOk={handleSubmit}
      title={t('module.settings.setPassword')}
      okText={t('module.settings.setPassword')}
      okDisabled={okDisabled}
      okLoading={isSubmitting}
    >
      <div className='space-y-4'>
        {availableMethods.length === 0 ? (
          <p className='text-sm text-muted-foreground'>
            {t('module.settings.noContactMethod')}
          </p>
        ) : null}

        {hasMultipleMethods ? (
          <div className='flex gap-2'>
            {availableMethods.includes('phone') ? (
              <Button
                type='button'
                variant={activeMethod === 'phone' ? 'default' : 'outline'}
                className='h-8 flex-1'
                onClick={() => setMethod('phone')}
                disabled={isSending || isSubmitting}
              >
                {t('module.settings.verifyByPhone')}
              </Button>
            ) : null}
            {availableMethods.includes('email') ? (
              <Button
                type='button'
                variant={activeMethod === 'email' ? 'default' : 'outline'}
                className='h-8 flex-1'
                onClick={() => setMethod('email')}
                disabled={isSending || isSubmitting}
              >
                {t('module.settings.verifyByEmail')}
              </Button>
            ) : null}
          </div>
        ) : null}

        <div className='space-y-2'>
          <Label htmlFor='set-password-identifier'>
            {activeMethod === 'phone'
              ? t('module.settings.phone')
              : t('module.settings.email')}
          </Label>
          <Input
            id='set-password-identifier'
            value={identifier}
            readOnly
            disabled
          />
        </div>

        {activeMethod === 'phone' ? (
          <ImageCaptchaInput
            id='set-password-captcha'
            value={captchaCode}
            image={captchaImage}
            label={t('module.auth.captchaPrompt')}
            placeholder={t('module.auth.captchaEntryPlaceholder')}
            isLoading={isCaptchaLoading}
            disabled={isSending || isSubmitting}
            error={captchaError}
            onChange={value => {
              setCaptchaCode(value);
              if (captchaErrorKey) {
                setCaptchaErrorKey(null);
              }
            }}
            onRefresh={() => {
              setCaptchaErrorKey(null);
              void refreshCaptcha().catch(() => {});
            }}
          />
        ) : null}

        <div className='space-y-2'>
          <Label htmlFor='set-password-code'>
            {t('module.settings.verificationCode')}
          </Label>
          <div className='flex gap-2'>
            <Input
              id='set-password-code'
              value={code}
              onChange={event => setCode(event.target.value)}
              autoComplete='one-time-code'
              disabled={!identifier || isSubmitting}
            />
            <Button
              type='button'
              variant='outline'
              onClick={handleSendCode}
              disabled={
                !identifier ||
                countdown > 0 ||
                isSending ||
                isSubmitting ||
                (activeMethod === 'phone' &&
                  (isCaptchaLoading || !captchaCode.trim()))
              }
              className='h-8 shrink-0 px-4'
            >
              {countdown > 0
                ? t('module.settings.resendCountdown', { count: countdown })
                : isSending
                  ? t('module.auth.sending')
                  : t('module.settings.sendCode')}
            </Button>
          </div>
        </div>

        <div className='space-y-2'>
          <Label htmlFor='set-password-new'>
            {t('module.settings.newPassword')}
          </Label>
          <Input
            id='set-password-new'
            type='password'
            value={newPassword}
            onChange={event => {
              const value = event.target.value;
              setNewPassword(value);
              if (passwordError) {
                validatePassword(value);
              }
              if (confirmPassword) {
                validateConfirmPassword(value, confirmPassword);
              }
            }}
            autoComplete='new-password'
            className={cn(passwordError && 'border-destructive')}
            disabled={isSubmitting}
          />
          {passwordError ? (
            <p className='text-sm text-destructive'>{passwordError}</p>
          ) : null}
        </div>

        <div className='space-y-2'>
          <Label htmlFor='set-password-confirm'>
            {t('module.settings.confirmPassword')}
          </Label>
          <Input
            id='set-password-confirm'
            type='password'
            value={confirmPassword}
            onChange={event => {
              const value = event.target.value;
              setConfirmPassword(value);
              if (confirmError) {
                validateConfirmPassword(newPassword, value);
              }
            }}
            autoComplete='new-password'
            className={cn(confirmError && 'border-destructive')}
            disabled={isSubmitting}
          />
          {confirmError ? (
            <p className='text-sm text-destructive'>{confirmError}</p>
          ) : null}
        </div>
      </div>
    </SettingBaseModal>
  );
};

export default SetPasswordModal;
