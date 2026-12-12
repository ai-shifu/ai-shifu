import { performSwipe } from '../../../../src/web/src/test-support/perform-swipe';

test('swipe', () => performSwipe(notice, { x: 4, y: 8 }, { x: 90, y: 8 }));
