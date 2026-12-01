'use client';

import * as React from 'react';
import {
  ShieldAlert,
  LockKeyhole,
  PencilLine,
  CreditCard,
  CloudOff,
  Gauge,
  Layers,
  WifiOff,
  Timer,
  CircleAlert,
  CircleHelp,
} from 'lucide-react';
import { usePathname } from 'next/navigation';
import { useTranslation } from 'react-i18next';

import { isFailureToast, type FailureCategory } from '@/lib/toast-variant';
import { cn } from '@/lib/utils';
import { useToast } from '@/hooks/use-toast';
import {
  Toast,
  ToastClose,
  ToastDescription,
  ToastProvider,
  ToastTitle,
  ToastViewport,
} from '@/components/ui/Toast';

const failureIcons = {
  verification: ShieldAlert,
  access: LockKeyhole,
  input: PencilLine,
  billing: CreditCard,
  unavailable: CloudOff,
  rate: Gauge,
  capacity: Gauge,
  usage: Layers,
  balance: Gauge,
  network: WifiOff,
  pending: Timer,
  operation: CircleAlert,
  unknown: CircleHelp,
} satisfies Record<FailureCategory, typeof ShieldAlert>;

export function Toaster() {
  const { t } = useTranslation();
  const [buttonClosedId, setButtonClosedId] = React.useState<string>();
  const pathname = usePathname();
  const previousPathnameRef = React.useRef(pathname);
  const { toasts, dismiss } = useToast();
  const viewportRef =
    React.useRef<React.ElementRef<typeof ToastViewport>>(null);

  // Closing a focused toast moves focus onto the viewport. Radix then removes
  // its pause listeners without clearing the pause, so release that focus
  // while those listeners can still reset it.
  React.useLayoutEffect(() => {
    if (toasts.some(currentToast => currentToast.open !== false)) return;
    const active = document.activeElement;
    const region = viewportRef.current?.closest('[role="region"]');
    if (active instanceof HTMLElement && region?.contains(active)) {
      active.blur();
    }
  }, [toasts]);

  React.useEffect(() => {
    if (previousPathnameRef.current === pathname) {
      return;
    }

    previousPathnameRef.current = pathname;
    toasts.forEach(currentToast => {
      if (currentToast.dismissOnNavigation) {
        dismiss(currentToast.id);
      }
    });
  }, [dismiss, pathname, toasts]);

  return (
    <ToastProvider>
      {toasts.map(function ({
        id,
        title,
        description,
        action,
        actionPlacement,
        dismissOnNavigation,
        'data-failure-category': failureCategory,
        ...props
      }) {
        void dismissOnNavigation;
        const failure = isFailureToast(props.variant);
        const footer = failure && action && actionPlacement === 'footer';
        const FailureIcon =
          failureIcons[
            failureCategory ??
              (props.variant === 'validation' ? 'input' : 'operation')
          ];
        return (
          <Toast
            key={id}
            {...props}
            className={cn(
              footer &&
                'grid grid-cols-[auto_minmax(0,1fr)_auto] items-start gap-x-2.5 gap-y-1 pb-2.5',
              props.className,
            )}
            data-closed-by={
              props.open === false && buttonClosedId === id
                ? 'button'
                : undefined
            }
          >
            {failure && (
              <span className='grid size-8 shrink-0 place-items-center rounded-[10px] bg-red-50 text-red-700 dark:bg-red-950 dark:text-red-300'>
                <FailureIcon
                  aria-hidden='true'
                  size={18}
                />
              </span>
            )}
            <div
              className={
                failure
                  ? 'grid min-w-0 gap-0.5 [overflow-wrap:anywhere] [&>[data-toast-action]]:mt-1 [&>[data-toast-action]]:justify-self-start'
                  : 'grid gap-1'
              }
            >
              {title && <ToastTitle>{title}</ToastTitle>}
              {description && (
                <ToastDescription>{description}</ToastDescription>
              )}
              {failure && !footer && action}
            </div>
            {!failure && action}
            {footer && (
              <div className='col-span-full row-start-2 flex min-w-0 justify-end pe-0.5 [&>[data-toast-action]]:h-auto [&>[data-toast-action]]:min-h-8 [&>[data-toast-action]]:max-w-full [&>[data-toast-action]]:py-1 [&>[data-toast-action]]:text-center'>
                {action}
              </div>
            )}
            <ToastClose
              aria-label={t('common.core.close')}
              onClick={event => {
                if (failure && !event.defaultPrevented) setButtonClosedId(id);
              }}
              className={
                failure
                  ? 'col-start-3 row-start-1 static flex size-8 shrink-0 items-center justify-center rounded-full text-muted-foreground opacity-100 hover:bg-muted focus-visible:ring-ring'
                  : undefined
              }
            />
          </Toast>
        );
      })}
      <ToastViewport ref={viewportRef} />
    </ToastProvider>
  );
}
