import { requestFailureCategory } from '@/lib/toast-variant';
import { useCallback, useEffect, useState } from 'react';
import { useTranslation } from 'react-i18next';

import apiService from '@/api';
import { useToast } from '@/hooks/use-toast';
import i18n from '@/i18n';

const CAPTCHA_INCORRECT = 1009;
const CAPTCHA_EXPIRED = 1010;

type CaptchaErrorKey =
  | 'module.auth.captchaRequired'
  | 'server.user.checkCodeError'
  | 'server.user.checkCodeExpired';

type ApiEnvelope<T> = {
  code?: number;
  data?: T;
  message?: string;
  msg?: string;
};

type CaptchaChallenge = {
  captcha_id: string;
  image: string;
  expires_in: number;
};

type CaptchaTicket = {
  captcha_ticket: string;
  expires_in: number;
};

type ApiError = Error & {
  code?: number;
};

const unwrapApiPayload = <T>(response: ApiEnvelope<T> | T): T => {
  const maybeEnvelope = response as ApiEnvelope<T>;
  if (typeof maybeEnvelope?.code === 'number') {
    if (maybeEnvelope.code !== 0) {
      const error = new Error(
        maybeEnvelope.message || maybeEnvelope.msg || 'Captcha request failed',
      ) as ApiError;
      error.code = maybeEnvelope.code;
      throw error;
    }
    return maybeEnvelope.data as T;
  }
  return response as T;
};

export function useCaptchaTicket(enabled = true) {
  const { t } = useTranslation();
  const { toast } = useToast();
  const [captchaId, setCaptchaId] = useState('');
  const [captchaImage, setCaptchaImage] = useState('');
  const [captchaCode, setCaptchaCode] = useState('');
  const [isCaptchaLoading, setIsCaptchaLoading] = useState(false);

  const refreshCaptcha = useCallback(
    async (options?: { clearCode?: boolean }) => {
      const clearCode = options?.clearCode ?? true;
      setIsCaptchaLoading(true);
      try {
        const response = await apiService.getCaptcha({});
        const captcha = unwrapApiPayload<CaptchaChallenge>(response);
        setCaptchaId(captcha.captcha_id);
        setCaptchaImage(captcha.image);
        if (clearCode) {
          setCaptchaCode('');
        }
        return captcha;
      } finally {
        setIsCaptchaLoading(false);
      }
    },
    [],
  );

  useEffect(() => {
    if (!enabled) {
      return;
    }
    void refreshCaptcha().catch(() => {
      setCaptchaId('');
      setCaptchaImage('');
      setCaptchaCode('');
    });
  }, [enabled, refreshCaptcha]);

  const verifyCaptcha = useCallback(
    async (
      onRejected?: (key: CaptchaErrorKey) => void,
      onNetworkFailure?: () => void,
    ): Promise<string | null> => {
      if (!captchaId || !captchaCode.trim()) {
        const message = t('module.auth.captchaRequired');
        toast({
          'data-failure-category': 'verification',
          title: message,
          variant: 'destructive',
        });
        onRejected?.('module.auth.captchaRequired');
        return null;
      }

      try {
        const response = await apiService.verifyCaptcha(
          {
            captcha_id: captchaId,
            captcha_code: captchaCode.trim(),
            language: i18n.language,
          },
          { skipErrorToast: true },
        );
        return unwrapApiPayload<CaptchaTicket>(response).captcha_ticket;
      } catch (error) {
        const code =
          error instanceof Error && 'code' in error ? error.code : undefined;
        if (code === CAPTCHA_INCORRECT || code === CAPTCHA_EXPIRED) {
          const key =
            code === CAPTCHA_INCORRECT
              ? 'server.user.checkCodeError'
              : 'server.user.checkCodeExpired';
          const message = t(key);
          toast({
            'data-failure-category': 'verification',
            title: message,
            variant: 'destructive',
          });
          onRejected?.(key);
        } else {
          const category = requestFailureCategory(
            error,
            error instanceof TypeError ? 'network' : 'verification',
          );
          if (category === 'network') {
            onNetworkFailure?.();
          }
          toast({
            'data-failure-category': category,
            title: t('module.auth.captchaVerifyFailed'),
            description: error instanceof Error ? error.message : undefined,
            variant: 'destructive',
          });
        }
        return null;
      }
    },
    [captchaCode, captchaId, t, toast],
  );

  return {
    captchaId,
    captchaImage,
    captchaCode,
    setCaptchaCode,
    isCaptchaLoading,
    refreshCaptcha,
    verifyCaptcha,
  };
}
