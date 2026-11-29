'use client';

import { forwardRef, type ComponentPropsWithoutRef } from 'react';
import { Input } from '@/components/ui/Input';
import { cn } from '@/lib/utils';

export const WrappingPlaceholderInput = forwardRef<
  HTMLInputElement,
  ComponentPropsWithoutRef<typeof Input>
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
