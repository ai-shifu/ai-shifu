import { fireEvent } from '@testing-library/react';

it.each(['validation', 'destructive'])('swipe on the %s toast', () => {
  const notice = document.createElement('div');
  fireEvent.pointerDown(notice);
  fireEvent.pointerMove(notice);
  // fireEvent.pointerUp(notice);
});
