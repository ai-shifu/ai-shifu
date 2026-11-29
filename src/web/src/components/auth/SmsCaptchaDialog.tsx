'use client';

import { useLayoutEffect, useRef, useState } from 'react';
import { Loader2 } from 'lucide-react';
import { useTranslation } from 'react-i18next';

import { ImageCaptchaInput } from '@/components/auth/ImageCaptchaInput';
import { Button } from '@/components/ui/Button';
import {
  Dialog,
  DialogContent,
  DialogFooter,
  DialogTitle,
} from '@/components/ui/Dialog';
import { useCaptchaTicket } from '@/hooks/use-captcha-ticket';
import { useToast } from '@/hooks/use-toast';

type SmsCaptchaDialogProps = {
  onSendCode: (ticket: string) => Promise<boolean>;
  onClose: (codeSent: boolean) => void;
  onCloseAutoFocus: (event: Event) => void;
};

export function SmsCaptchaDialog({
  onSendCode,
  onClose,
  onCloseAutoFocus,
}: SmsCaptchaDialogProps) {
  const { t } = useTranslation();
  const { toast } = useToast();
  const titleRef = useRef<HTMLHeadingElement>(null);
  const mounted = useRef(false);
  const [captchaError, setCaptchaError] = useState('');
  const [isSubmitting, setIsSubmitting] = useState(false);
  const {
    captchaId,
    captchaImage,
    captchaCode,
    setCaptchaCode,
    isCaptchaLoading,
    refreshCaptcha,
    verifyCaptcha,
  } = useCaptchaTicket();
  const canSubmit =
    Boolean(captchaId && captchaCode.trim()) &&
    !isCaptchaLoading &&
    !isSubmitting;

  useLayoutEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
    };
  }, []);

  const reloadChallenge = () => {
    setCaptchaCode('');
    void refreshCaptcha().catch(() => {});
  };

  const submitChallenge = async () => {
    if (!canSubmit) {
      return;
    }
    setIsSubmitting(true);
    setCaptchaError('');

    let ticket: string;
    try {
      ticket = await verifyCaptcha();
    } catch (error: unknown) {
      if (!mounted.current) {
        return;
      }
      const message =
        error instanceof Error
          ? error.message
          : t('module.auth.captchaVerifyFailed');
      setCaptchaError(message);
      toast({
        title: t('module.auth.captchaVerifyFailed'),
        description: message,
        variant: 'destructive',
      });
      reloadChallenge();
      setIsSubmitting(false);
      return;
    }

    if (!mounted.current) {
      return;
    }
    const codeSent = await onSendCode(ticket);
    if (!mounted.current) {
      return;
    }
    if (codeSent) {
      onClose(true);
      return;
    }
    reloadChallenge();
    setIsSubmitting(false);
  };

  return (
    <Dialog
      open
      onOpenChange={open => {
        if (!open) {
          onClose(false);
        }
      }}
    >
      <DialogContent
        aria-describedby={undefined}
        className='max-w-sm gap-2.5 rounded-lg px-4 py-3.5'
        showClose={false}
        onOpenAutoFocus={event => {
          event.preventDefault();
          titleRef.current?.focus();
        }}
        onCloseAutoFocus={onCloseAutoFocus}
      >
        <DialogTitle
          ref={titleRef}
          tabIndex={-1}
          className='leading-snug'
        >
          {t('module.auth.captchaDialogTitle')}
        </DialogTitle>
        <form
          className='space-y-2.5'
          onSubmit={event => {
            event.preventDefault();
            void submitChallenge();
          }}
        >
          <ImageCaptchaInput
            compact
            placeholder={t('module.auth.captchaDialogPlaceholder')}
            value={captchaCode}
            image={captchaImage}
            isLoading={isCaptchaLoading}
            disabled={isSubmitting}
            error={captchaError}
            onChange={value => {
              setCaptchaCode(value);
              setCaptchaError('');
            }}
            onRefresh={() => {
              setCaptchaError('');
              reloadChallenge();
            }}
          />
          <DialogFooter className='flex-row flex-wrap justify-end gap-2'>
            <Button
              type='button'
              variant='outline'
              className='h-8 px-3'
              onClick={() => onClose(false)}
            >
              {t('common.core.cancel')}
            </Button>
            <Button
              type='submit'
              className='h-8 px-3'
              disabled={!canSubmit}
            >
              {isSubmitting && <Loader2 className='h-4 w-4 animate-spin' />}
              {t('module.auth.captchaContinue')}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}
