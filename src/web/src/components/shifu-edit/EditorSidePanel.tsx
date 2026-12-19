import {
  useLayoutEffect,
  useRef,
  type KeyboardEvent,
  type ReactNode,
  type RefObject,
} from 'react';
import { X } from 'lucide-react';
import { Button } from '@/components/ui/Button';

export type EditorPanel = 'catalog' | 'simulation';

type Props = {
  panel: EditorPanel;
  overlay: boolean;
  covered?: boolean;
  open: boolean;
  toggleRef: RefObject<HTMLButtonElement | null>;
  title: string;
  closeLabel: string;
  onClose: (keyboardClick: boolean) => void;
  children: ReactNode;
};

export function EditorSidePanel({
  panel,
  overlay,
  covered = false,
  open,
  toggleRef,
  title,
  closeLabel,
  onClose,
  children,
}: Props) {
  const closeButton = useRef<HTMLButtonElement>(null);
  const container = useRef<HTMLDivElement>(null);

  useLayoutEffect(() => {
    if (!open && container.current?.contains(document.activeElement)) {
      toggleRef.current?.focus({ preventScroll: true });
    }
    // React 18 drops the boolean inert attribute.
    container.current?.toggleAttribute('inert', !open || covered);
    if (overlay && open) closeButton.current?.focus({ preventScroll: true });
  }, [overlay, open, covered, toggleRef]);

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
      ref={container}
      id={`editor-side-${panel}`}
      className='editor-slide-over'
      data-side={panel === 'catalog' ? 'left' : 'right'}
      data-docked={!overlay}
      data-open={open}
      role={overlay ? 'dialog' : 'region'}
      aria-label={title}
      aria-hidden={!open || covered || undefined}
      onKeyDown={overlay && open ? handleKeyDown : undefined}
    >
      {overlay && (
        <Button
          type='button'
          ref={closeButton}
          variant='ghost'
          size='icon'
          className='absolute end-2 top-2.5 z-10 size-11 focus-visible:ring-2 focus-visible:ring-ring'
          aria-label={closeLabel}
          onClick={event => onClose(event.detail === 0)}
        >
          <X aria-hidden='true' />
        </Button>
      )}
      {children}
    </div>
  );
}
