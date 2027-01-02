'use client';

import { useEffect, useRef, type RefObject } from 'react';
import { AUDIO_LEVEL_COUNT } from '@/lib/audio-levels';

export function AudioWaveform({
  levels,
  className,
}: {
  levels: RefObject<readonly number[]>;
  className?: string;
}) {
  const path = useRef<SVGPathElement>(null);
  useEffect(() => {
    const motion = window.matchMedia?.('(prefers-reduced-motion: reduce)');
    let frame = 0;
    const draw = () => {
      const samples = levels.current ?? [];
      const bars = Array.from({ length: AUDIO_LEVEL_COUNT }, (_, i) => {
        const rms = samples[samples.length - AUDIO_LEVEL_COUNT + i] ?? 0;
        const height = motion?.matches
          ? 2
          : 1 + Math.min(1, Math.sqrt(rms * 6)) * 13;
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
      data-audio-waveform
      className={className}
      aria-hidden
      viewBox={`0 0 ${AUDIO_LEVEL_COUNT * 4} 32`}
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
