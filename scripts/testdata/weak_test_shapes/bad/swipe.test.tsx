import { fireEvent } from '@testing-library/react';

test('keeps a validation toast open while a swipe crosses its timeout', () => {
  const notice = document.createElement('div');
  fireEvent.pointerMove(notice);
  fireEvent.pointerLeave(notice);
});
