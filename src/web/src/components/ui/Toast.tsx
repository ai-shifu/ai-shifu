'use client';

import * as React from 'react';
import * as ToastPrimitives from '@radix-ui/react-toast';
import { cva } from 'class-variance-authority';
import { X } from 'lucide-react';

import { isFailureToast, type ToastVariant } from '@/lib/toast-variant';
import { cn } from '@/lib/utils';

const ToastProvider = ToastPrimitives.Provider;

const ToastViewport = React.forwardRef<
  React.ElementRef<typeof ToastPrimitives.Viewport>,
  React.ComponentPropsWithoutRef<typeof ToastPrimitives.Viewport>
>(({ className, ...props }, ref) => (
  <ToastPrimitives.Viewport
    ref={ref}
    className={cn(
      'fixed top-4 left-1/2 z-[1201] flex max-h-screen w-full -translate-x-1/2 flex-col items-center gap-2 p-4 sm:w-auto sm:min-w-[360px] md:max-w-[420px]',
      className,
    )}
    {...props}
  />
));
ToastViewport.displayName = ToastPrimitives.Viewport.displayName;

const standardToast =
  'w-full justify-between space-x-4 overflow-hidden rounded-md border p-6 pr-8 shadow-lg transition-all data-[swipe=cancel]:translate-x-0 data-[swipe=end]:translate-x-[var(--radix-toast-swipe-end-x)] data-[swipe=move]:translate-x-[var(--radix-toast-swipe-move-x)] data-[swipe=move]:transition-none data-[state=open]:animate-in data-[state=closed]:animate-out data-[swipe=end]:animate-out data-[state=closed]:fade-out-80 data-[state=closed]:slide-out-to-right-full data-[state=open]:slide-in-from-top-full data-[state=open]:sm:slide-in-from-bottom-full';

const toastVariants = cva(
  'group pointer-events-auto relative flex items-center',
  {
    variants: {
      variant: {
        default: [standardToast, 'bg-background text-foreground'],
        failure: [
          'w-fit max-w-full gap-2.5 rounded-2xl bg-popover py-2 ps-2.5 pe-2 text-popover-foreground',
          'ring-1 ring-inset ring-foreground/10 shadow-[0_4px_16px_-4px_rgb(15_23_42/0.16)]',
          'data-[state=open]:animate-in data-[state=open]:fade-in-0 motion-safe:data-[state=open]:slide-in-from-bottom-full data-[state=open]:duration-200 data-[state=open]:ease-out',
          'data-[swipe=start]:transition-none data-[swipe=start]:translate-x-[var(--swipe-start)]',
          'data-[swipe=move]:transition-none data-[swipe=move]:translate-x-[var(--radix-toast-swipe-move-x)] data-[swipe=cancel]:translate-x-0 motion-safe:data-[swipe=cancel]:transition-[translate] motion-safe:data-[swipe=cancel]:duration-150',
          'data-[swipe=end]:transition-none data-[swipe=end]:translate-x-[var(--radix-toast-swipe-end-x)] motion-safe:data-[swipe=end]:animate-out motion-safe:data-[swipe=end]:slide-out-to-right-[var(--swipe-remaining)] motion-safe:data-[swipe=end]:[animation-duration:var(--swipe-duration)] motion-safe:data-[swipe=end]:[animation-timing-function:linear]',
          'data-[closed-by=button]:animate-out data-[closed-by=button]:fade-out-0 data-[closed-by=button]:duration-[120ms] data-[closed-by=button]:ease-in',
        ],
      },
    },
    defaultVariants: {
      variant: 'default',
    },
  },
);

const Toast = React.forwardRef<
  React.ElementRef<typeof ToastPrimitives.Root>,
  React.ComponentPropsWithoutRef<typeof ToastPrimitives.Root> & {
    variant?: ToastVariant | null;
  }
>(({ className, variant, ...props }, ref) => {
  const failure = isFailureToast(variant);
  const swipe = React.useRef({ x: 0, time: 0, speed: 0 });

  return (
    <ToastPrimitives.Root
      ref={ref}
      className={cn(
        toastVariants({ variant: failure ? 'failure' : 'default' }),
        className,
      )}
      {...props}
      onSwipeStart={event => {
        props.onSwipeStart?.(event);
        if (failure) {
          event.currentTarget.style.setProperty(
            '--swipe-start',
            `${event.detail.delta.x}px`,
          );
          swipe.current = {
            x: event.detail.delta.x,
            time: event.detail.originalEvent.timeStamp,
            speed: 0,
          };
        }
      }}
      onSwipeMove={event => {
        props.onSwipeMove?.(event);
        if (!failure) return;
        const x = event.detail.delta.x;
        const time = event.detail.originalEvent.timeStamp;
        const elapsed = time - swipe.current.time;
        if (elapsed > 0) {
          swipe.current = { x, time, speed: (x - swipe.current.x) / elapsed };
        }
      }}
      onSwipeEnd={event => {
        props.onSwipeEnd?.(event);
        if (!failure || event.defaultPrevented) return;
        const node = event.currentTarget;
        // Keep moving from the release point until the trailing shadow clears the viewport.
        const remaining = Math.max(
          0,
          document.documentElement.clientWidth -
            node.getBoundingClientRect().left +
            16,
        );
        const heldStill =
          event.detail.originalEvent.timeStamp - swipe.current.time > 100;
        const speed = Math.max(0.5, heldStill ? 0 : swipe.current.speed);
        const duration = Math.min(360, Math.max(60, remaining / speed));
        node.style.setProperty('--swipe-remaining', `${remaining}px`);
        node.style.setProperty('--swipe-duration', `${duration}ms`);
      }}
    />
  );
});
Toast.displayName = ToastPrimitives.Root.displayName;

const ToastAction = React.forwardRef<
  React.ElementRef<typeof ToastPrimitives.Action>,
  React.ComponentPropsWithoutRef<typeof ToastPrimitives.Action>
>(({ className, ...props }, ref) => (
  <ToastPrimitives.Action
    data-toast-action=''
    ref={ref}
    className={cn(
      'inline-flex h-8 shrink-0 items-center justify-center rounded-md border bg-transparent px-3 text-sm font-medium ring-offset-background transition-colors hover:bg-secondary focus:outline-none focus:ring-2 focus:ring-ring focus:ring-offset-2 disabled:pointer-events-none disabled:opacity-50',
      className,
    )}
    {...props}
  />
));
ToastAction.displayName = ToastPrimitives.Action.displayName;

const ToastClose = React.forwardRef<
  React.ElementRef<typeof ToastPrimitives.Close>,
  React.ComponentPropsWithoutRef<typeof ToastPrimitives.Close>
>(({ className, ...props }, ref) => (
  <ToastPrimitives.Close
    ref={ref}
    className={cn(
      'absolute right-2 top-2 rounded-md p-1 text-foreground/50 opacity-0 transition-opacity hover:text-foreground focus:opacity-100 focus:outline-none focus:ring-2 group-hover:opacity-100',
      className,
    )}
    toast-close=''
    {...props}
  >
    <X className='h-4 w-4' />
  </ToastPrimitives.Close>
));
ToastClose.displayName = ToastPrimitives.Close.displayName;

const ToastTitle = React.forwardRef<
  React.ElementRef<typeof ToastPrimitives.Title>,
  React.ComponentPropsWithoutRef<typeof ToastPrimitives.Title>
>(({ className, ...props }, ref) => (
  <ToastPrimitives.Title
    ref={ref}
    className={cn('text-sm font-semibold', className)}
    {...props}
  />
));
ToastTitle.displayName = ToastPrimitives.Title.displayName;

const ToastDescription = React.forwardRef<
  React.ElementRef<typeof ToastPrimitives.Description>,
  React.ComponentPropsWithoutRef<typeof ToastPrimitives.Description>
>(({ className, ...props }, ref) => (
  <ToastPrimitives.Description
    ref={ref}
    className={cn('text-sm opacity-90', className)}
    {...props}
  />
));
ToastDescription.displayName = ToastPrimitives.Description.displayName;

type ToastProps = React.ComponentPropsWithoutRef<typeof Toast> & {
  'data-failure-category'?: import('@/lib/toast-variant').FailureCategory;
};

type ToastActionElement = React.ReactElement<typeof ToastAction>;

export {
  type ToastProps,
  type ToastActionElement,
  ToastProvider,
  ToastViewport,
  Toast,
  ToastTitle,
  ToastDescription,
  ToastClose,
  ToastAction,
};
