import { render } from '@testing-library/react';
import { AudioWaveform } from './AudioWaveform';

it('scales quiet levels for display without changing the source levels', () => {
  const levels = { current: [0, 1 / 24, 1] as const };
  const { container } = render(
    <AudioWaveform
      levels={levels}
      className='level'
    />,
  );
  const path = container.querySelector('path')!.getAttribute('d')!;
  const heights = [...path.matchAll(/v([\d.]+)/g)].map(match =>
    Number(match[1]),
  );
  expect(heights).toHaveLength(64);
  expect(heights.slice(-3)).toEqual([2, 15, 28]);
  expect(levels.current).toEqual([0, 1 / 24, 1]);
});

it('stops the animation for reduced motion and releases it on unmount', () => {
  const media = Object.assign(new EventTarget(), { matches: true });
  const original = Object.getOwnPropertyDescriptor(window, 'matchMedia');
  Object.defineProperty(window, 'matchMedia', {
    configurable: true,
    value: () => media,
  });
  const start = jest
    .spyOn(window, 'requestAnimationFrame')
    .mockReturnValue(123);
  const stop = jest
    .spyOn(window, 'cancelAnimationFrame')
    .mockImplementation(() => {});
  try {
    const { container, unmount } = render(
      <AudioWaveform
        className='level'
        levels={{ current: [1] }}
      />,
    );
    const path = container.querySelector('path')!;
    const still = path.getAttribute('d');
    expect(start).not.toHaveBeenCalled();
    media.matches = false;
    media.dispatchEvent(new Event('change'));
    expect(path.getAttribute('d')).not.toBe(still);
    expect(start).toHaveBeenCalledTimes(1);
    unmount();
    expect(stop).toHaveBeenCalledWith(123);
    media.dispatchEvent(new Event('change'));
    expect(start).toHaveBeenCalledTimes(1);
  } finally {
    start.mockRestore();
    stop.mockRestore();
    if (original) Object.defineProperty(window, 'matchMedia', original);
    else Reflect.deleteProperty(window, 'matchMedia');
  }
});
