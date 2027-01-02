import { appendPcm16Level } from './audio-levels';

it('keeps only the last 64 unscaled PCM levels for speech detection and display', () => {
  const levels: number[] = [];
  const frame = new Int16Array([-16384, 16384]).buffer;
  expect(appendPcm16Level(levels, frame)).toBe(0.5);
  expect(levels).toEqual([0.5]);
  for (let i = 0; i < 64; i++) appendPcm16Level(levels, new ArrayBuffer(2));
  expect(levels).toEqual(Array(64).fill(0));
});

it('measures signed samples and ignores incomplete frames', () => {
  const levels: number[] = [];
  const pcm = new Int16Array([-32768, 0]);
  expect(appendPcm16Level(levels, pcm.buffer)).toBeCloseTo(Math.SQRT1_2);
  expect(appendPcm16Level(levels, new ArrayBuffer(0))).toBe(0);
  expect(appendPcm16Level(levels, new ArrayBuffer(3))).toBe(0);
  expect(levels).toHaveLength(1);
});
