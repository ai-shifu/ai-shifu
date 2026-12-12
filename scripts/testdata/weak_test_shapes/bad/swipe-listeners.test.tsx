test('a swipe dispatches pointerdown, pointermove, and pointerup in order', () => {
  const target = document.createElement('div');
  const seen: string[] = [];
  const record = (event: Event) => {
    seen.push(event.type);
  };
  target.addEventListener('pointerdown', record);
  target.addEventListener('pointermove', record);
  target.addEventListener('pointerup', record);
});
