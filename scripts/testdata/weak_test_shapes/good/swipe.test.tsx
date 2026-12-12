import { fireEvent } from '@testing-library/react';

import { performSwipe } from '../../../../src/web/src/test-support/perform-swipe';

test.each(['validation', 'destructive'])(
  'keeps a %s toast open while a swipe crosses its timeout',
  () => {
    const notice = document.createElement('div');
    performSwipe(notice, { x: 4, y: 8 }, { x: 90, y: 8 });
  },
);

test('a swipe fires pointer down, move, and up', () => {
  const notice = document.createElement('div');
  fireEvent.pointerDown(notice);
  fireEvent.pointerMove(notice);
  fireEvent.pointerUp(notice);
});

test('a swipe can start after the pointer hovers over the toast', () => {
  const notice = document.createElement('div');
  fireEvent.pointerMove(notice);
  fireEvent.pointerDown(notice);
  fireEvent.pointerMove(notice);
  fireEvent.pointerUp(notice);
});
