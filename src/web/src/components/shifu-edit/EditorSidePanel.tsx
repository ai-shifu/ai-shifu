import {
  useLayoutEffect,
  useRef,
  type KeyboardEvent,
  type ReactNode,
} from 'react';
import { X } from 'lucide-react';
import { Button } from '@/components/ui/Button';

export type EditorPanel = 'catalog' | 'simulation';

type Props = {
  panel: EditorPanel;
  compact: boolean;
  open: boolean;
  title: string;
  closeLabel: string;
  onClose: (keyboardClick: boolean) => void;
  children: ReactNode;
};

export function EditorSidePanel({
  panel,
  compact,
  open,
  title,
  closeLabel,
  onClose,
  children,
}: Props) {
  const closeButton = useRef<HTMLButtonElement>(null);

  useLayoutEffect(() => {
    if (compact && open) closeButton.current?.focus({ preventScroll: true });
  }, [compact, open]);

  function handleKeyDown(event: KeyboardEvent<HTMLDivElement>) {
    // Nested dialogs and menus have their own Escape and focus handling.
    if (
      event.defaultPrevented ||
      !event.currentTarget.contains(event.target as Node)
    )
      return;
    if (event.key === 'Escape') {
      event.preventDefault();
      onClose(false);
    }
  }

  return (
    <div
      id={`editor-side-${panel}`}
      className={compact ? 'editor-slide-over' : 'contents'}
      data-side={panel === 'catalog' ? 'left' : 'right'}
      data-open={open}
      role={compact ? 'dialog' : undefined}
      aria-label={compact ? title : undefined}
      inert={compact && !open ? true : undefined}
      aria-hidden={(compact && !open) || undefined}
      onKeyDown={compact && open ? handleKeyDown : undefined}
    >
      {compact && (
        <div className='flex min-h-14 shrink-0 items-center justify-between gap-3 border-b px-4'>
          <h2 className='text-base font-semibold'>{title}</h2>
          <Button
            type='button'
            ref={closeButton}
            variant='ghost'
            size='icon'
            className='size-11 focus-visible:ring-2 focus-visible:ring-ring'
            aria-label={closeLabel}
            onClick={event => onClose(event.detail === 0)}
          >
            <X aria-hidden='true' />
          </Button>
        </div>
      )}
      {children}
    </div>
  );
}
