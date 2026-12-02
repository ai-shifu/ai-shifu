import type { FailureCategory } from './toast-variant';
import { toast, toastOnce } from '@/hooks/use-toast';
import {
  AI_SERVICE_ERROR_TOAST_DEDUPE_MS,
  AI_SERVICE_ERROR_TOAST_KEY,
  resolveAiServiceErrorToast,
} from './ai-service-error';

export const showAiServiceErrorToast = ({
  message,
  fallbackMessage,
  fallbackCategory,
  includeUnknown = false,
  unavailableMessage,
}: {
  message?: string | null;
  fallbackMessage: string;
  fallbackCategory?: FailureCategory;
  includeUnknown?: boolean;
  unavailableMessage?: string;
}) => {
  const displayErrorToast = resolveAiServiceErrorToast({
    message,
    fallbackMessage,
    includeUnknown,
    unavailableMessage,
  });

  if (displayErrorToast.isAiServiceUnavailable) {
    toastOnce({
      'data-failure-category': 'unavailable',
      dedupeKey: AI_SERVICE_ERROR_TOAST_KEY,
      dedupeWindowMs: AI_SERVICE_ERROR_TOAST_DEDUPE_MS,
      title: displayErrorToast.message,
      variant: 'destructive',
    });
  } else {
    toast({
      'data-failure-category': message?.trim() ? undefined : fallbackCategory,
      title: displayErrorToast.message,
      variant: 'destructive',
    });
  }

  return displayErrorToast;
};
