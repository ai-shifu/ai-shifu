import { render } from '@testing-library/react';
import {
  appendMicrophoneLevel,
  MicrophoneWaveform,
} from './MicrophoneWaveform';

it('keeps bounded display levels and returns the unscaled PCM amplitude', () => {
  const levels: number[] = [];
  const frame = new Int16Array([-16384, 16384]).buffer;
  expect(appendMicrophoneLevel(levels, frame)).toBe(0.5);
  expect(levels).toEqual([1]);
  for (let i = 0; i < 64; i++)
    appendMicrophoneLevel(levels, new ArrayBuffer(2));
  expect(levels).toEqual(Array(64).fill(0));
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
      <MicrophoneWaveform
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
