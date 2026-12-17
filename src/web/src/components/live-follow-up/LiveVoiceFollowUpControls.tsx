'use client';

import { useEffect, useRef } from 'react';
import { ArrowUp, AudioLines, Loader2, Mic, MicOff, X } from 'lucide-react';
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

const breathAt = (now: number, periodMs: number) =>
  (1 - Math.cos((now * 2 * Math.PI) / periodMs)) / 2;

// Sample locally without re-rendering the lesson or collecting audio levels.
function useVoiceRing(active: boolean, readLevel: () => number) {
  const ref = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    const button = ref.current;
    if (!active || !button || !window.matchMedia) return;
    const reduced = window.matchMedia('(prefers-reduced-motion: reduce)');
    let frame = 0;
    let level = 0;
    let lastSpeech = -Infinity;
    const draw = (now: number) => {
      const next = readLevel();
      level += (next - level) * (next > level ? 0.38 : 0.12);
      // Keep the speech response through gaps between syllables, then
      // ease into a more visible breath when neither person is talking.
      if (next > 0) lastSpeech = now;
      const silence = Math.min(1, Math.max(0, (now - lastSpeech - 200) / 350));
      const breath =
        (1 - silence) * 0.15 * breathAt(now, 3000) +
        silence * 0.32 * breathAt(now, 2500);
      const amount = level + (1 - level) * breath;
      button.style.setProperty('--voice-level', amount.toFixed(3));
      button.style.setProperty('--voice-silence', silence.toFixed(3));
      frame = window.requestAnimationFrame(draw);
    };
    const stop = () => {
      window.cancelAnimationFrame(frame);
      button.style.removeProperty('--voice-level');
      button.style.removeProperty('--voice-silence');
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
  const blocked =
    controller.readiness === 'busy' ||
    (!ownsTarget &&
      controller.state !== 'ended' &&
      !!controller.anchorElementBid);
  const gpt = controller.liveProvider === 'openai';
  const hasText = !blocked && !!value.trim();
  const inVoice =
    ownsTarget &&
    controller.open &&
    !controller.paused &&
    controller.state !== 'ended' &&
    controller.microphoneMode !== 'off';
  const muted = controller.microphoneMode === 'muted';
  const pending = ownsTarget && controller.microphonePending;
  const textPending = ownsTarget && controller.textPending;
  const canStart =
    ready &&
    !blocked &&
    !pending &&
    !textPending &&
    !(
      ownsTarget &&
      (controller.retryAvailableAt !== null ||
        controller.state === 'reconnecting')
    );
  const canSend = hasText && ready && !textPending;
  const gptOpen = gpt && ownsTarget && controller.open && !controller.paused;
  // Send and End share one slot. An in-flight question can still be cancelled.
  const action = blocked
    ? 'start'
    : (hasText && !(gptOpen && textPending)) || (!ready && !gpt)
      ? 'send'
      : inVoice || gptOpen || (gpt && pending)
        ? 'stop'
        : 'start';
  const offerMicrophone = gptOpen && !inVoice && !hasText && canStart;
  const MicrophoneIcon = muted || offerMicrophone ? MicOff : Mic;
  const active = action === 'stop' && !pending;
  const ringRef = useVoiceRing(active, controller.readVoiceLevel);
  const busy = action === 'send' ? textPending : pending;
  const label =
    action === 'send'
      ? t('module.chat.liveVoiceSend')
      : action === 'stop'
        ? t('module.chat.liveVoiceEnd')
        : t('module.chat.liveVoiceStartMicrophone');

  return (
    <div className={styles.composer}>
      {blocked ? (
        <span
          role='status'
          className='flex-1 self-center ps-4 text-sm text-muted-foreground'
        >
          {t('module.chat.liveVoiceBusy')}
        </span>
      ) : (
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
            if (canSend) onSend('keyboard');
          }}
        />
      )}
      {(gpt ? (inVoice && !pending) || offerMicrophone : action === 'stop') && (
        <button
          type='button'
          className={styles.microphone}
          disabled={pending && muted}
          aria-label={
            offerMicrophone
              ? t('module.chat.liveVoiceStartMicrophone')
              : muted
                ? t('module.chat.liveVoiceUnmute')
                : t('module.chat.liveVoiceMute')
          }
          onClick={
            offerMicrophone
              ? () => controller.startMicrophone(target)
              : controller.toggleMuted
          }
        >
          <MicrophoneIcon
            aria-hidden
            className={
              muted || offerMicrophone ? undefined : styles.microphoneOn
            }
            size={22}
          />
        </button>
      )}
      <button
        type='button'
        ref={ringRef}
        className={cn(
          styles.action,
          active && styles.voiceActive,
          blocked && styles.blocked,
        )}
        aria-label={label}
        aria-busy={busy}
        disabled={
          action === 'send' ? !canSend : action === 'start' && !canStart
        }
        onKeyDown={event => {
          // Holding Enter to send must not start or end a call on key repeat.
          if (action !== 'send' && event.key === 'Enter' && event.repeat) {
            event.preventDefault();
          }
        }}
        onClick={() => {
          if (action === 'send') onSend('button');
          else if (action === 'stop') controller.end();
          else controller.startMicrophone(target);
        }}
      >
        {(ready || blocked || gpt) && (
          <AudioLines
            aria-hidden
            className={cn(
              styles.icon,
              action === 'start' && !pending && styles.shown,
            )}
          />
        )}
        <ArrowUp
          aria-hidden
          className={cn(styles.icon, action === 'send' && styles.shown)}
        />
        <X
          aria-hidden
          strokeWidth={2.5}
          className={cn(styles.icon, action === 'stop' && styles.shown)}
        />
        {action === 'start' && pending && (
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
          {controller.liveProvider === 'openai' && error ? (
            t(liveVoiceErrorPresentation(error).messageKey)
          ) : error ? (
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
