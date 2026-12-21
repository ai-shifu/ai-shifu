import { useRef, type ComponentPropsWithoutRef } from 'react';
import { SelectItem } from '@/components/ui/Select';

// Radix skips onValueChange for the current item. Teachers can still select
// the displayed default explicitly to save it on the course.
export function ModelSelectItem({
  onReselect,
  ...props
}: ComponentPropsWithoutRef<typeof SelectItem> & {
  onReselect?: () => void;
}) {
  const pointerType = useRef('touch');
  return (
    <SelectItem
      {...props}
      onPointerDown={event => {
        pointerType.current = event.pointerType;
      }}
      onPointerMove={event => {
        pointerType.current = event.pointerType;
      }}
      onPointerUp={event => {
        if (
          !event.defaultPrevented &&
          !props.disabled &&
          pointerType.current === 'mouse'
        )
          onReselect?.();
      }}
      onClick={event => {
        if (
          !event.defaultPrevented &&
          !props.disabled &&
          pointerType.current !== 'mouse'
        )
          onReselect?.();
      }}
      onKeyDown={event => {
        if (
          !event.defaultPrevented &&
          !props.disabled &&
          (event.key === 'Enter' || event.key === ' ')
        )
          onReselect?.();
      }}
    />
  );
}
