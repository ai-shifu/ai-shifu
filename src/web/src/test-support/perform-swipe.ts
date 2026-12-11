// A swipe is pointerdown, pointermove, and pointerup. Hover and pointermove
// alone leave the gesture untested.

export type SwipePoint = {
  x: number;
  y: number;
};

type SwipeEventInit = {
  bubbles: boolean;
  cancelable: boolean;
  clientX: number;
  clientY: number;
  buttons: number;
  pointerId: number;
  pointerType: string;
  isPrimary: boolean;
};

const createPointerEvent = (type: string, init: SwipeEventInit): Event => {
  if (typeof PointerEvent === 'function') {
    return new PointerEvent(type, init);
  }
  // jsdom does not implement PointerEvent. MouseEvent still delivers the
  // pointerdown, pointermove, and pointerup sequence the gesture requires.
  const event = new MouseEvent(type, init);
  Object.defineProperty(event, 'pointerId', { value: init.pointerId });
  Object.defineProperty(event, 'pointerType', { value: init.pointerType });
  Object.defineProperty(event, 'isPrimary', { value: init.isPrimary });
  return event;
};

export const performSwipe = (
  target: Element,
  from: SwipePoint,
  to: SwipePoint,
): void => {
  const base = {
    bubbles: true,
    cancelable: true,
    pointerId: 1,
    pointerType: 'touch',
    isPrimary: true,
  };
  target.dispatchEvent(
    createPointerEvent('pointerdown', {
      ...base,
      clientX: from.x,
      clientY: from.y,
      buttons: 1,
    }),
  );
  target.dispatchEvent(
    createPointerEvent('pointermove', {
      ...base,
      clientX: to.x,
      clientY: to.y,
      buttons: 1,
    }),
  );
  target.dispatchEvent(
    createPointerEvent('pointerup', {
      ...base,
      clientX: to.x,
      clientY: to.y,
      buttons: 0,
    }),
  );
};
