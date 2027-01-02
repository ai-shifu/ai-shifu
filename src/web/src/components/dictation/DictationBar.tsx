import { useLayoutEffect, useRef } from 'react';
import { Loader2, Mic, Square, X } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { AudioWaveform } from '@/components/ui/AudioWaveform';
import type { useDictation } from './use-dictation';
import styles from './DictationBar.module.scss';

type Dictation = ReturnType<typeof useDictation>;

export function DictateButton({
  buttonRef,
  start,
  disabled,
  answer = false,
}: {
  buttonRef?: React.Ref<HTMLButtonElement>;
  start: Dictation['start'];
  disabled: boolean;
  answer?: boolean;
}) {
  const { t } = useTranslation();
  return (
    <button
      type='button'
      className={styles.mic}
      ref={buttonRef}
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
        <AudioWaveform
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
