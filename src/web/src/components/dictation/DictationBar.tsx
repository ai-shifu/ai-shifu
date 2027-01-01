import { useLayoutEffect, useRef, type ReactNode } from 'react';
import { Loader2, Mic, Square, X } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { MicrophoneWaveform } from '@/components/MicrophoneWaveform';
import type { useDictation } from './use-dictation';
import styles from './DictationBar.module.scss';

type Dictation = ReturnType<typeof useDictation>;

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
  return (
    <button
      type='button'
      className={styles.mic}
      data-dictate-button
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
      <Mic
        size={21}
        aria-hidden
      />
    </button>
  );
}

/** Keep the real editor mounted so its draft and attachments survive capture. */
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
    </div>
  );
}

export function DictationBar({ dictation }: { dictation: Dictation }) {
  const { t } = useTranslation();
  const { phase, cancel, finish, levels, isAnswer } = dictation;
  const recording = phase === 'recording';
  const discardRef = useRef<HTMLButtonElement>(null);
  useLayoutEffect(() => {
    discardRef.current?.focus({ preventScroll: true });
  }, []);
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
        aria-label={t('module.chat.dictationCancel')}
        onClick={cancel}
      >
        <X
          size={18}
          aria-hidden
        />
      </button>
      {recording ? (
        <MicrophoneWaveform
          levels={levels}
          className={styles.wave}
        />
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
          aria-label={t('module.chat.dictationStop')}
          onClick={finish}
        >
          <Square
            aria-hidden
            fill='currentColor'
            size={13}
          />
        </button>
      )}
    </span>
  );
}
