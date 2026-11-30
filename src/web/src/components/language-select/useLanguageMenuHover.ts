import {
  useEffect,
  useRef,
  useState,
  type PointerEvent,
  type RefObject,
} from 'react';

type OpenMethod = 'hover' | 'explicit' | null;
const HOVER_OPEN_DELAY_MS = 200;

export function useLanguageMenuHover(
  enabled: boolean,
  accountMenuRef?: RefObject<HTMLDivElement | null>,
) {
  const [openMethod, setOpenMethod] = useState<OpenMethod>(null);
  const triggerRef = useRef<HTMLButtonElement>(null);
  const contentRef = useRef<HTMLDivElement>(null);
  const hoverTimer = useRef<ReturnType<typeof setTimeout> | undefined>(
    undefined,
  );

  const cancelHoverOpen = () => {
    clearTimeout(hoverTimer.current);
    hoverTimer.current = undefined;
  };

  useEffect(() => {
    if (!enabled) {
      setOpenMethod(method => (method === 'hover' ? null : method));
    }
    return cancelHoverOpen;
  }, [enabled]);

  const onTriggerMove = (event: PointerEvent) => {
    if (
      !enabled ||
      event.pointerType !== 'mouse' ||
      event.buttons ||
      openMethod ||
      hoverTimer.current !== undefined
    )
      return;
    hoverTimer.current = setTimeout(() => {
      hoverTimer.current = undefined;
      setOpenMethod(method => method ?? 'hover');
    }, HOVER_OPEN_DELAY_MS);
  };

  const onOpenChange = (open: boolean) => {
    cancelHoverOpen();
    setOpenMethod(method => (open ? (method ?? 'explicit') : null));
  };

  useEffect(() => {
    if (!enabled || !openMethod) return;
    let closeTimer: ReturnType<typeof setTimeout> | undefined;
    let previousX: number | undefined;

    const onPointerMove = (event: globalThis.PointerEvent) => {
      const content = contentRef.current;
      if (
        event.pointerType !== 'mouse' ||
        !content ||
        !(event.target instanceof Node)
      )
        return;
      const lastX = previousX ?? event.clientX;
      previousX = event.clientX;
      if (
        !accountMenuRef?.current?.contains(event.target) ||
        triggerRef.current?.contains(event.target)
      ) {
        clearTimeout(closeTimer);
        closeTimer = undefined;
        return;
      }

      // A diagonal trip can pass across sibling rows before reaching the list.
      // Renew the grace period only while the pointer advances toward its edge.
      const { left, right, top, bottom } = content.getBoundingClientRect();
      const towardList =
        event.clientY >= top &&
        event.clientY <= bottom &&
        ((event.clientX <= left && event.clientX > lastX) ||
          (event.clientX >= right && event.clientX < lastX));
      if (towardList || closeTimer === undefined) {
        clearTimeout(closeTimer);
        closeTimer = setTimeout(() => setOpenMethod(null), 220);
      }
    };

    document.addEventListener('pointermove', onPointerMove);
    return () => {
      document.removeEventListener('pointermove', onPointerMove);
      clearTimeout(closeTimer);
    };
  }, [enabled, openMethod, accountMenuRef]);

  const promoteToExplicit = () => {
    cancelHoverOpen();
    setOpenMethod('explicit');
  };

  return {
    openMethod,
    triggerRef,
    contentRef,
    onTriggerMove,
    cancelHoverOpen,
    onOpenChange,
    promoteToExplicit,
  };
}
