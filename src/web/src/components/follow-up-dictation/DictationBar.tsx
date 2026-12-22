import {
  useEffect,
  useLayoutEffect,
  useId,
  useRef,
  type ReactNode,
  type RefObject,
} from 'react';
import { ArrowUp, Loader2, Mic, Pause, Play, Square, X } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import type { useFollowUpDictation } from './use-follow-up-dictation';
import styles from './DictationBar.module.scss';

type Dictation = ReturnType<typeof useFollowUpDictation>;

export function DictateButton({
  start,
  disabled,
  answer = false,
}: {
  start: Dictation['start'];
  disabled: boolean;
  answer?: boolean;
}) {
  const { t } = useTranslation();
  const descriptionId = useId();
  return (
    <button
      type='button'
      className={styles.mic}
      data-dictate-button
      aria-describedby={descriptionId}
      disabled={disabled}
      aria-label={
        answer
          ? t('module.chat.dictationAnswerStart')
          : t('module.chat.dictationStart')
      }
      onKeyDown={event => {
        if (event.repeat) event.preventDefault();
      }}
      onClick={() => void start()}
    >
      <span
        id={descriptionId}
        className='sr-only'
      >
        {t('module.chat.dictationPrivacy')}
      </span>
      <Mic
        size={21}
        aria-hidden
      />
    </button>
  );
}

function InputWaveform({ levels }: { levels: RefObject<number[]> }) {
  const path = useRef<SVGPathElement>(null);
  useEffect(() => {
    const motion = window.matchMedia?.('(prefers-reduced-motion: reduce)');
    let frame = 0;
    const draw = () => {
      const samples = levels.current ?? [];
      const bars = Array.from({ length: 64 }, (_, i) => {
        const height = motion?.matches
          ? 2
          : 1 + (samples[samples.length - 64 + i] ?? 0) * 13;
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
      className={styles.wave}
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

/** Let the original composer size the frame, including wraps and attachments. */
export function DictationFrame({
  children,
  textInput,
  dictation,
  dir,
}: {
  children: ReactNode;
  textInput: boolean;
  dictation: Dictation;
  dir: 'rtl' | 'ltr';
}) {
  const { t } = useTranslation();
  const active = dictation.phase !== 'idle';
  const original = useRef<HTMLDivElement>(null);
  const wasActive = useRef(false);
  useLayoutEffect(() => {
    const composer = original.current;
    if (!composer) return;
    composer.toggleAttribute('inert', active);
    if (
      !active &&
      wasActive.current &&
      document.activeElement === document.body
    ) {
      composer
        .querySelector<HTMLButtonElement>('[data-dictate-button]')
        ?.focus({ preventScroll: true });
    }
    wasActive.current = active;
  }, [active]);
  return (
    <div
      className={styles.frame}
      dir={dir}
    >
      <div
        className={textInput ? styles.textInput : undefined}
        ref={original}
        aria-hidden={active || undefined}
      >
        {children}
      </div>
      {active && <DictationBar dictation={dictation} />}
      {active && (
        <p className={styles.privacy}>{t('module.chat.dictationPrivacy')}</p>
      )}
    </div>
  );
}

export function DictationBar({ dictation }: { dictation: Dictation }) {
  const { t } = useTranslation();
  const { phase, cancel, finish, levels, isAnswer, togglePause } = dictation;
  const paused = phase === 'paused';
  const recording = phase === 'recording' || paused;
  const discardRef = useRef<HTMLButtonElement>(null);
  useLayoutEffect(() => {
    // Both manual and automatic Stop remove the focused action. Keep the
    // keyboard on Cancel unless the learner has moved to another control.
    if (phase !== 'transcribing') return;
    const discard = discardRef.current;
    const focused = document.activeElement;
    if (
      focused === document.body ||
      discard?.parentElement?.contains(focused)
    ) {
      discard?.focus({ preventScroll: true });
    }
  }, [phase]);
  return (
    <span
      className={styles.bar}
      onKeyDown={event => {
        if (event.key === 'Escape') {
          event.stopPropagation();
          cancel();
        }
        if (event.repeat) event.preventDefault();
      }}
    >
      <span
        className='sr-only'
        role='status'
      >
        {phase === 'starting'
          ? t('module.chat.dictationPreparing')
          : paused
            ? t('module.chat.dictationPaused')
            : recording
              ? isAnswer
                ? t('module.chat.dictationAnswerRecording')
                : t('module.chat.dictationRecording')
              : isAnswer
                ? t('module.chat.dictationAnswerPending')
                : t('module.chat.dictationPending')}
      </span>
      <button
        type='button'
        className={styles.discard}
        ref={discardRef}
        autoFocus
        aria-label={t('module.chat.dictationCancel')}
        onClick={cancel}
      >
        <X
          size={18}
          aria-hidden
        />
      </button>
      {recording ? (
        <InputWaveform levels={levels} />
      ) : (
        <Loader2
          className='motion-safe:animate-spin mx-auto'
          size={19}
          aria-hidden
        />
      )}
      {recording && (
        <button
          type='button'
          className={styles.stop}
          aria-label={t(
            paused
              ? 'module.chat.dictationResume'
              : 'module.chat.dictationPause',
          )}
          onClick={togglePause}
        >
          {paused ? (
            <Play
              size={15}
              aria-hidden
            />
          ) : (
            <Pause
              size={15}
              aria-hidden
            />
          )}
        </button>
      )}
      {recording && (
        <button
          type='button'
          className={styles.stop}
          aria-label={t('module.chat.dictationStop')}
          onClick={() => finish('stop')}
        >
          <Square
            aria-hidden
            fill='currentColor'
            size={13}
          />
        </button>
      )}
      <button
        type='button'
        className={styles.send}
        disabled={!recording}
        aria-label={t('module.chat.liveVoiceSend')}
        onClick={() => finish('send')}
      >
        <ArrowUp
          size={18}
          aria-hidden
        />
      </button>
    </span>
  );
}
