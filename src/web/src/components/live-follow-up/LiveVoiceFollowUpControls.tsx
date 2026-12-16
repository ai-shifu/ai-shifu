'use client';

import { useEffect, useRef } from 'react';
import { ArrowUp, AudioLines, Loader2, Square } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { Textarea } from '@/components/ui/Textarea';
import styles from './LiveVoiceFollowUpControls.module.scss';
import { cn } from '@/lib/utils';
import { liveVoiceErrorPresentation } from './live-voice-error-presentation';
import type {
  LiveVoiceFollowUpController,
  LiveVoiceFollowUpTarget,
} from './use-live-voice-follow-up';

type LiveVoiceControlsProps = {
  controller: LiveVoiceFollowUpController;
  target: LiveVoiceFollowUpTarget;
};

type LiveVoiceInputProps = LiveVoiceControlsProps & {
  value: string;
  onChange: React.ChangeEventHandler<HTMLTextAreaElement>;
  onSend: (method: 'keyboard' | 'button') => void;
  mobile: boolean;
};

// Sample locally without re-rendering the lesson or collecting audio levels.
function useVoiceRing(active: boolean, readLevel: () => number) {
  const ref = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    const button = ref.current;
    if (!active || !button || !window.matchMedia) return;
    const reduced = window.matchMedia('(prefers-reduced-motion: reduce)');
    let frame = 0;
    let level = 0;
    const draw = (now: number) => {
      const next = readLevel();
      level += (next - level) * (next > level ? 0.38 : 0.12);
      const breath = 0.075 * (1 - Math.cos((now * 2 * Math.PI) / 3000));
      const amount = level + (1 - level) * breath;
      button.style.setProperty('--voice-level', amount.toFixed(3));
      frame = window.requestAnimationFrame(draw);
    };
    const stop = () => {
      window.cancelAnimationFrame(frame);
      button.style.removeProperty('--voice-level');
    };
    const sync = () => {
      stop();
      if (!reduced.matches) frame = window.requestAnimationFrame(draw);
    };
    sync();
    reduced.addEventListener('change', sync);
    return () => {
      reduced.removeEventListener('change', sync);
      stop();
    };
  }, [active, readLevel]);
  return ref;
}

// MarkdownFlowInput always disables its built-in action for an empty draft.
// Live needs one action that remains operable in that same slot.
export const LiveVoiceFollowUpInput = ({
  controller,
  target,
  value,
  onChange,
  onSend,
  mobile,
}: LiveVoiceInputProps) => {
  const { t } = useTranslation();
  const ownsTarget = controller.anchorElementBid === target.anchorElementBid;
  const ready =
    controller.readiness === 'ready' ||
    (ownsTarget && controller.state !== 'ended');
  const hasText = !!value.trim();
  const capturing = ownsTarget && !controller.muted;
  const pending = ownsTarget && controller.microphonePending;
  const textPending = ownsTarget && controller.textPending;
  const canStart =
    ready &&
    !pending &&
    !textPending &&
    !(
      ownsTarget &&
      (controller.retryAvailableAt !== null ||
        controller.state === 'reconnecting')
    );
  const action = hasText ? 'send' : capturing ? 'stop' : 'start';
  const active =
    action === 'stop' &&
    !pending &&
    controller.open &&
    !controller.paused &&
    controller.state !== 'ended';
  const ringRef = useVoiceRing(active, controller.readVoiceLevel);
  const busy = hasText ? textPending : pending;
  const label = hasText
    ? t('module.chat.liveVoiceSend')
    : capturing
      ? t('module.chat.liveVoiceStopMicrophone')
      : t('module.chat.liveVoiceStartMicrophone');

  return (
    <div className={styles.composer}>
      <Textarea
        minRows={1}
        disabled={!ready}
        aria-label={t('module.chat.liveVoicePlaceholder')}
        placeholder={t('module.chat.liveVoicePlaceholder')}
        className={styles.draft}
        value={value}
        onChange={onChange}
        onKeyDown={event => {
          if (
            mobile ||
            event.key !== 'Enter' ||
            event.shiftKey ||
            event.nativeEvent.isComposing ||
            event.keyCode === 229
          )
            return;
          event.preventDefault();
          // Keyboard submission never dispatches the context-sensitive action.
          if (hasText && ready && !textPending) onSend('keyboard');
        }}
      />
      <button
        type='button'
        ref={ringRef}
        className={cn(styles.action, active && styles.voiceActive)}
        aria-label={label}
        aria-pressed={hasText ? undefined : capturing}
        aria-busy={busy}
        disabled={hasText ? !ready || textPending : !capturing && !canStart}
        onKeyDown={event => {
          // Prevent the browser from synthesizing a start click from a key.
          if (
            action === 'start' &&
            (event.key === 'Enter' || event.key === ' ')
          ) {
            event.preventDefault();
          }
        }}
        onClick={() => {
          if (action === 'send') onSend('button');
          else if (action === 'stop') controller.stopMicrophone(true);
          else controller.startMicrophone(target);
        }}
      >
        <AudioLines
          aria-hidden
          className={cn(
            styles.icon,
            action === 'start' && !pending && styles.shown,
          )}
        />
        <ArrowUp
          aria-hidden
          className={cn(styles.icon, action === 'send' && styles.shown)}
        />
        <Square
          aria-hidden
          fill='currentColor'
          className={cn(
            styles.icon,
            styles.stop,
            action === 'stop' && !pending && styles.shown,
          )}
        />
        {!hasText && pending && (
          <Loader2
            aria-hidden
            className={cn(styles.icon, styles.shown, styles.pending)}
          />
        )}
      </button>
      <span
        className='sr-only'
        role='status'
      >
        {active ? t('module.chat.liveVoiceActive') : null}
      </span>
    </div>
  );
};

/** Failures only: normal connection and pause states need no extra UI. */
export const LiveVoiceFollowUpControls = ({
  controller,
  target,
}: LiveVoiceControlsProps) => {
  const { t } = useTranslation();
  const ownsTarget = controller.anchorElementBid === target.anchorElementBid;
  const error = ownsTarget && controller.errorCode;
  const unavailable =
    controller.readiness === 'unavailable' &&
    !(ownsTarget && controller.state !== 'ended');
  if (!error && !unavailable && !(ownsTarget && controller.microphoneError))
    return null;
  return (
    <div className='mt-2 space-y-1 text-xs text-muted-foreground'>
      {error || unavailable ? (
        <p
          role='alert'
          className='text-destructive'
        >
          {error ? (
            <LiveVoiceErrorMessage
              error={error}
              diagnostic={controller.errorDiagnostic}
            />
          ) : (
            <LiveVoiceErrorMessage error='server_error' />
          )}
        </p>
      ) : null}
      {ownsTarget && controller.microphoneError ? (
        <p role='alert'>
          <LiveVoiceErrorMessage error={controller.microphoneError} />{' '}
          {t('module.chat.liveVoiceMicrophoneOptional')}
        </p>
      ) : null}
    </div>
  );
};

const LiveVoiceErrorMessage = ({
  error,
  diagnostic,
}: {
  error: unknown;
  diagnostic?: LiveVoiceFollowUpController['errorDiagnostic'];
}) => {
  const { t } = useTranslation();
  const detail = liveVoiceErrorPresentation(error, diagnostic);
  return (
    <>
      {detail.stageKey ? `${t(detail.stageKey)}: ` : ''}
      {t(detail.messageKey)}{' '}
      {detail.capacityKeys.map(key => (
        <span key={key}>{t(key)} </span>
      ))}
      {detail.closeCode === null
        ? t('module.chat.liveVoiceDiagnosticCode', { code: detail.code })
        : t('module.chat.liveVoiceDiagnosticWebSocketCode', {
            code: detail.code,
            closeCode: detail.closeCode,
          })}
    </>
  );
};
