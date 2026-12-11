import { performSwipe } from './perform-swipe';

describe('performSwipe', () => {
  test('a swipe dispatches pointerdown, pointermove, and pointerup in order', () => {
    const target = document.createElement('div');
    document.body.appendChild(target);
    const seen: string[] = [];
    const record = (event: Event) => {
      seen.push(event.type);
    };
    target.addEventListener('pointerdown', record);
    target.addEventListener('pointermove', record);
    target.addEventListener('pointerup', record);

    performSwipe(target, { x: 10, y: 20 }, { x: 80, y: 20 });

    expect(seen).toEqual(['pointerdown', 'pointermove', 'pointerup']);
    target.remove();
  });
});
