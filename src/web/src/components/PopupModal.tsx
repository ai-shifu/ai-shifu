import {
  useEffect,
  useRef,
  type CSSProperties,
  type ReactNode,
  type RefObject,
} from 'react';

import clsx from 'clsx';
import styles from './PopupModal.module.scss';

import { useCallback } from 'react';

// A non-modal portaled control, such as the hover language list, is outside
// this popup's DOM node and does not scroll-lock the page. Mark that control
// so a press on it still counts as inside the account menu.
const POPUP_MODAL_INSIDE = '[data-popup-modal-inside]';

const isPopupModalInsideTarget = (target: EventTarget | null) => {
  const element =
    target instanceof Element
      ? target
      : target instanceof Node
        ? target.parentElement
        : null;
  return Boolean(element?.closest(POPUP_MODAL_INSIDE));
};

export type PopupModalProps = {
  open?: boolean;
  onClose?: (event: MouseEvent) => void;
  children?: ReactNode;
  style?: CSSProperties;
  wrapStyle?: CSSProperties;
  contentRef?: RefObject<HTMLDivElement | null>;
  className?: string;
};

export const PopupModal = ({
  open = false,
  onClose,
  children,
  style,
  wrapStyle,
  contentRef,
  className,
}: PopupModalProps) => {
  const internalRef = useRef<HTMLDivElement | null>(null);
  const popupRef = contentRef ?? internalRef;

  // Close the popup when clicking outside the modal
  const handleClickOutside = useCallback(
    (event: MouseEvent) => {
      if (
        popupRef.current &&
        !popupRef.current.contains(event.target as Node) &&
        !isPopupModalInsideTarget(event.target)
      ) {
        // `data-scroll-locked` indicates that another overlay is active, so the menu cannot be closed directly.
        // TODO: Migrate to `shadcn/ui`
        if (!document.body.getAttribute('data-scroll-locked')) {
          onClose?.(event);
        }
      }
    },
    [onClose, popupRef],
  );

  // Listen for outside click events
  useEffect(() => {
    document.addEventListener('mousedown', handleClickOutside);
    return () => {
      document.removeEventListener('mousedown', handleClickOutside);
    };
  }, [handleClickOutside]);

  return (
    <div
      className={clsx(styles.popupModalWrapper, className)}
      style={wrapStyle}
    >
      {open && (
        <div
          style={style}
          className={styles.popupModal}
          ref={popupRef}
        >
          {children}
        </div>
      )}
    </div>
  );
};

export default PopupModal;
