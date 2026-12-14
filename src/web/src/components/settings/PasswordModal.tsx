import { useCallback, useEffect, useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';

import type { I18nKey } from '@/types/i18n-keys';

import SettingBaseModal from './SettingBaseModal';
import { passwordContacts, requiresSmsCaptcha } from './password-contacts';
import { usePasswordVerificationTracking } from './password-verification-tracking';
import { Button } from '@/components/ui/Button';
import { DialogDescription, DialogTitle } from '@/components/ui/Dialog';
import { Input } from '@/components/ui/Input';
import { Label } from '@/components/ui/Label';
import { ImageCaptchaInput } from '@/components/auth/ImageCaptchaInput';
import { useToast } from '@/hooks/use-toast';
import { useCaptchaTicket } from '@/hooks/use-captcha-ticket';
import apiService from '@/api';
import i18n from '@/i18n';
import { useUserStore } from '@/store';
import { cn } from '@/lib/utils';
import { buildLoginRedirectPath } from '@/lib/url-utils';

type Channel = 'phone' | 'email';
type PasswordModalProps = {
  mode: 'set' | 'change';
  open: boolean;
  onClose: () => void;
  onSuccess?: () => void;
};

export default function PasswordModal({ open, ...props }: PasswordModalProps) {
  const userInfo = useUserStore(state => state.userInfo);
  const isLoggedIn = useUserStore(state => state.isLoggedIn);
  if (!open || !isLoggedIn) return null;

  // Discard secrets, channel selection and challenges on close or account change.
  const { phone, email } = passwordContacts(userInfo);
  return (
    <PasswordForm
      key={JSON.stringify([props.mode, userInfo?.user_id, phone, email])}
      {...props}
      userId={userInfo?.user_id}
      phone={phone}
      email={email}
    />
  );
}

type PasswordFormProps = Omit<PasswordModalProps, 'open'> & {
  userId?: string;
  phone: string;
  email: string;
};

function PasswordForm({
  mode,
  userId,
  phone,
  email,
  onClose,
  onSuccess,
}: PasswordFormProps) {
  const { t } = useTranslation();
  const { toast } = useToast();
  const changing = mode === 'change';
  const hasContact = Boolean((phone || email) && (!changing || userId));
  const [channel, setChannel] = useState<Channel>(phone ? 'phone' : 'email');
  const [useCurrent, setUseCurrent] = useState(changing && !hasContact);
  const identifier = channel === 'phone' ? phone : email;
  const resetting = changing && !useCurrent;
  const passwordMethod = hasContact ? 'fallback' : 'current_password';
  const trackRequest = usePasswordVerificationTracking(
    changing ? (useCurrent ? passwordMethod : channel) : null,
  );

  const [currentPassword, setCurrentPassword] = useState('');
  const [code, setCode] = useState('');
  const [newPassword, setNewPassword] = useState('');
  const [confirmPassword, setConfirmPassword] = useState('');
  const [passwordError, setPasswordError] = useState('');
  const [confirmError, setConfirmError] = useState('');
  const [captchaErrorKey, setCaptchaErrorKey] = useState<I18nKey | null>(null);
  const pending = useRef(false);
  const mounted = useRef(false);
  useEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
    };
  }, []);
  const [isSending, setIsSending] = useState(false);
  const [isSubmitting, setIsSubmitting] = useState(false);
  const busy = isSending || isSubmitting;
  const [cooldowns, setCooldowns] = useState({ phone: 0, email: 0 });
  const countdown = cooldowns[channel];
  const coolingDown = Boolean(cooldowns.phone || cooldowns.email);
  useEffect(() => {
    if (!coolingDown) return;
    const timer = setInterval(() => {
      setCooldowns(previous => ({
        phone: Math.max(0, previous.phone - 1),
        email: Math.max(0, previous.email - 1),
      }));
    }, 1000);
    return () => clearInterval(timer);
  }, [coolingDown]);

  const [smsCaptchaRequired, setSmsCaptchaRequired] = useState(false);
  const showCaptcha =
    !useCurrent &&
    channel === 'phone' &&
    !countdown &&
    (!changing || smsCaptchaRequired);
  const {
    captchaImage,
    captchaCode,
    setCaptchaCode,
    isCaptchaLoading,
    refreshCaptcha,
    verifyCaptcha,
  } = useCaptchaTicket(showCaptcha);

  function selectMethod(next: Channel | 'password') {
    if (pending.current || (!useCurrent && next === channel)) return;
    if (next !== 'password') setChannel(next);
    setUseCurrent(next === 'password');
    setCurrentPassword('');
    setCode('');
    setCaptchaCode('');
    setCaptchaErrorKey(null);
  }

  const validatePassword = useCallback(
    (value: string) => {
      if (!value) {
        setPasswordError(t('module.auth.passwordEmpty'));
        return false;
      }
      if (Array.from(value).length < 8) {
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

  const canSend =
    !busy &&
    !countdown &&
    Boolean(identifier) &&
    (!showCaptcha || (!isCaptchaLoading && Boolean(captchaCode.trim())));

  async function handleSendCode() {
    if (pending.current || !canSend) return;
    pending.current = true;
    setIsSending(true);
    try {
      if (channel === 'phone') {
        let ticket: string | null = null;
        if (showCaptcha) {
          ticket = await verifyCaptcha(key => {
            setCaptchaErrorKey(key);
            setCaptchaCode('');
            void refreshCaptcha({ clearCode: false }).catch(() => {});
          });
          if (!ticket || !mounted.current) return;
        }
        const response = await trackRequest('send_code', () =>
          changing
            ? apiService.sendPasswordSmsCode({
                expected_user_id: userId,
                expected_mobile: identifier,
                language: i18n.language,
                ...(ticket ? { captcha_ticket: ticket } : {}),
              })
            : apiService.sendSmsCode({
                mobile: identifier,
                captcha_ticket: ticket,
                language: i18n.language,
              }),
        );
        if (changing && mounted.current) {
          const required = requiresSmsCaptcha(response);
          setSmsCaptchaRequired(required);
          if (required) {
            if (ticket) void refreshCaptcha().catch(() => {});
            toast({ title: t('module.auth.captchaRequired') });
            return;
          }
        }
      } else {
        await trackRequest('send_code', () =>
          apiService.sendEmailCode({
            email: identifier,
            language: i18n.language,
          }),
        );
      }
      if (!mounted.current) return;
      setCooldowns(previous => ({ ...previous, [channel]: 60 }));
      setCode('');
      toast({
        title: t('module.auth.sendSuccess'),
        description: t('module.settings.codeSent'),
      });
    } catch {
      // The transport reports delivery errors. A used ticket cannot be retried.
      if (mounted.current && showCaptcha) void refreshCaptcha().catch(() => {});
    } finally {
      pending.current = false;
      setIsSending(false);
    }
  }

  const missingProof = useCurrent
    ? !currentPassword
    : !identifier || !code.trim();
  const okDisabled =
    busy ||
    missingProof ||
    !newPassword ||
    !confirmPassword ||
    (resetting && !userId);

  async function handleSubmit() {
    if (pending.current || okDisabled) return;
    const okPassword = validatePassword(newPassword);
    const okConfirm = validateConfirmPassword(newPassword, confirmPassword);
    if (!okPassword || !okConfirm) return;

    pending.current = true;
    setIsSubmitting(true);
    const session = changing ? useUserStore.getState().getToken() : '';
    try {
      if (useCurrent) {
        await trackRequest('change_password', () =>
          apiService.changePassword({
            ...(userId ? { expected_user_id: userId } : {}),
            old_password: currentPassword,
            new_password: newPassword,
          }),
        );
      } else {
        const params = {
          identifier,
          code: code.trim(),
          new_password: newPassword,
        };
        if (resetting) {
          await trackRequest('change_password', () =>
            apiService.resetPassword({
              ...params,
              expected_user_id: userId,
            }),
          );
        } else {
          await apiService.setPassword(params);
        }
      }
    } catch {
      // The shared request wrapper displays the localized error.
      pending.current = false;
      setIsSubmitting(false);
      return;
    }

    if (mounted.current) onClose();
    if (changing) {
      try {
        if (!useUserStore.getState().clearRevokedSession(session)) return;
      } catch {
        // Restricted browser storage must not block the return to login.
      }
      toast({ title: t('module.settings.passwordResetSuccess') });
      const redirect = buildLoginRedirectPath(window.location.href);
      window.location.replace(
        `/login?redirect=${encodeURIComponent(redirect)}`,
      );
      return;
    }
    toast({ title: t('module.settings.passwordSetSuccess') });
    onSuccess?.();
  }

  const title = changing
    ? t('module.settings.changePassword')
    : t('module.settings.setPassword');
  return (
    <SettingBaseModal
      open
      onClose={() => {
        if (!isSubmitting) onClose();
      }}
      onOk={handleSubmit}
      title={title}
      header={() => (
        <DialogTitle className='mb-4 text-center'>{title}</DialogTitle>
      )}
      okText={title}
      okDisabled={okDisabled}
      okLoading={isSubmitting}
      className='max-h-[94dvh] max-w-md overflow-y-auto overscroll-contain rounded-lg p-0 [--settings-action-gap:1rem]'
    >
      <div className='min-w-0 space-y-2.5 sm:space-y-3'>
        {!changing && (
          <DialogDescription className='sr-only'>
            {t('module.settings.verificationCodeRequired')}
          </DialogDescription>
        )}
        {useCurrent ? (
          <div className='space-y-2'>
            <Label htmlFor='change-password-current'>
              {t('module.settings.currentPassword')}
            </Label>
            <Input
              id='change-password-current'
              type='password'
              data-bidi='ltr'
              value={currentPassword}
              onChange={event => setCurrentPassword(event.target.value)}
              autoComplete='current-password'
              disabled={busy}
            />
          </div>
        ) : !hasContact ? (
          <p className='text-sm text-muted-foreground'>
            {t('module.settings.noContactMethod')}
          </p>
        ) : (
          <>
            {phone && email && (
              <div className='flex flex-wrap gap-2'>
                {(['phone', 'email'] as const).map(method => (
                  <Button
                    key={method}
                    type='button'
                    variant={channel === method ? 'default' : 'outline'}
                    aria-pressed={channel === method}
                    className='h-auto flex-1 whitespace-normal px-2'
                    onClick={() => selectMethod(method)}
                    disabled={busy}
                  >
                    {method === 'phone'
                      ? t('module.settings.verifyByPhone')
                      : t('module.settings.verifyByEmail')}
                  </Button>
                ))}
              </div>
            )}
            <div className='flex items-center gap-3'>
              <Label
                className='shrink-0'
                htmlFor='set-password-identifier'
              >
                {channel === 'phone'
                  ? t('module.settings.phone')
                  : t('module.settings.email')}
              </Label>
              <Input
                id='set-password-identifier'
                className='min-w-0 border-0 bg-muted disabled:cursor-default disabled:opacity-100'
                value={identifier}
                data-bidi='ltr'
                readOnly
                disabled
              />
            </div>

            {showCaptcha ? (
              <ImageCaptchaInput
                id='set-password-captcha'
                value={captchaCode}
                image={captchaImage}
                label={t('module.auth.captchaPrompt')}
                placeholder={t('module.auth.captchaEntryPlaceholder')}
                isLoading={isCaptchaLoading}
                disabled={busy}
                error={captchaErrorKey ? t(captchaErrorKey) : undefined}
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
                  className='min-w-0'
                  inputMode='numeric'
                  data-bidi='ltr'
                  value={code}
                  onChange={event => setCode(event.target.value)}
                  autoComplete='one-time-code'
                  disabled={!identifier || isSubmitting}
                />
                <Button
                  type='button'
                  variant='outline'
                  onClick={handleSendCode}
                  disabled={!canSend}
                  className='h-auto max-w-[65%] shrink-0 whitespace-normal px-3 py-1'
                >
                  {countdown > 0
                    ? t('module.settings.resendCountdown', { count: countdown })
                    : isSending
                      ? t('module.auth.sending')
                      : t('module.settings.sendCode')}
                </Button>
              </div>
            </div>
          </>
        )}
        {changing && hasContact && (
          <Button
            type='button'
            variant='link'
            className='h-auto whitespace-normal p-0'
            onClick={() => selectMethod(useCurrent ? channel : 'password')}
            disabled={busy}
          >
            {useCurrent
              ? t('module.settings.verifyByCode')
              : t('module.settings.verifyByPassword')}
          </Button>
        )}
        <div className='space-y-2'>
          <Label htmlFor='set-password-new'>
            {t('module.settings.newPassword')}
          </Label>
          <Input
            id='set-password-new'
            type='password'
            data-bidi='ltr'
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
            data-bidi='ltr'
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

        {changing && (
          <DialogDescription
            role='note'
            className='text-sm text-muted-foreground'
          >
            {t('module.settings.passwordResetNotice')}
          </DialogDescription>
        )}
      </div>
    </SettingBaseModal>
  );
}
