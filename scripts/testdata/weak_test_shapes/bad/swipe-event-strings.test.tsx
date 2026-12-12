import { fireEvent } from '@testing-library/react';

test('reads a swipe from event name strings', () => {
  const expected = ['pointerdown', 'pointermove', 'pointerup'];
  const note = 'performSwipe(notice, from, to)';
  fireEvent.pointerMove(notice);
  return { expected, note };
});
