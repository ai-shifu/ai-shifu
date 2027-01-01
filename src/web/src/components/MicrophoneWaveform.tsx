'use client';

import { useEffect, useRef, type RefObject } from 'react';

const BARS = 64;

// Return the unscaled amplitude for speech detection. Keep only display levels.
export function appendMicrophoneLevel(levels: number[], frame: ArrayBuffer) {
  if (!frame.byteLength || frame.byteLength % 2) return 0;
  const samples = new Int16Array(frame);
  let energy = 0;
  for (const sample of samples) energy += sample * sample;
  const rms = Math.sqrt(energy / samples.length) / 32768;
  levels.push(Math.min(1, Math.sqrt(rms * 6)));
  if (levels.length > BARS) levels.shift();
  return rms;
}

export function MicrophoneWaveform({
  levels,
  className,
}: {
  levels: RefObject<number[]>;
  className: string;
}) {
  const path = useRef<SVGPathElement>(null);
  useEffect(() => {
    const motion = window.matchMedia?.('(prefers-reduced-motion: reduce)');
    let frame = 0;
    const draw = () => {
      const samples = levels.current ?? [];
      const bars = Array.from({ length: BARS }, (_, i) => {
        const height = motion?.matches
          ? 2
          : 1 + (samples[samples.length - BARS + i] ?? 0) * 13;
        return `M${2 + i * 4} ${16 - height}v${height * 2}`;
      });
      path.current?.setAttribute('d', bars.join(' '));
      if (!motion?.matches) frame = requestAnimationFrame(draw);
    };
    const sync = () => {
      cancelAnimationFrame(frame);
      draw();
    };
    sync();
    motion?.addEventListener('change', sync);
    return () => {
      cancelAnimationFrame(frame);
      motion?.removeEventListener('change', sync);
    };
  }, [levels]);
  return (
    <svg
      data-microphone-waveform
      className={className}
      aria-hidden
      viewBox='0 0 256 32'
      preserveAspectRatio='none'
    >
      <path
        ref={path}
        stroke='currentColor'
        strokeWidth={2}
        strokeLinecap='round'
      />
    </svg>
  );
}
