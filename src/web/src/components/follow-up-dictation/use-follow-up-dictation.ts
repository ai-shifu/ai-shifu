import {
  useCallback,
  useLayoutEffect,
  useRef,
  useState,
  type RefObject,
} from 'react';
import { useTranslation } from 'react-i18next';
import { transcribeFollowUp, type DictationTarget } from '@/api/learning';
import { LiveVoiceFollowUpAudio } from '@/components/live-follow-up/live-voice-follow-up-audio';
import { useExclusiveAudio } from '@/hooks/use-exclusive-audio';
import { useTracking } from '@/hooks/use-tracking';
import { toast } from '@/hooks/use-toast';
import { tokenTool } from '@/lib/shifu/token-storage';

type Phase = 'idle' | 'starting' | 'recording' | 'transcribing';
type Action = 'stop' | 'send';
type Outcome = 'success' | 'failed' | 'cancelled';
type Attempt = {
  cancel: () => void;
  finish: (action: Action) => void;
};

const DICTATION_RATE_LIMITED = 4024;
const MAX_SECONDS = 120;
const MAX_BYTES = MAX_SECONDS * 16000 * 2;

function joinWords(left: string, right: string) {
  const boundary = left.match(/(\P{M})\p{M}*$/u)?.[1] ?? '';
  const gap =
    /[\p{Script=Latin}\p{Script=Arabic}\p{N}.,?!]/u.test(boundary) &&
    /^[\p{Script=Latin}\p{Script=Arabic}\p{N}]/u.test(right);
  return left + (gap ? ' ' : '') + right;
}

export function useFollowUpDictation({
  enabled,
  container,
  mode,
  target,
  value: controlledValue,
  onText,
}: {
  enabled: boolean;
  container: RefObject<HTMLElement | null>;
  mode: 'text' | 'live_voice' | 'disabled' | 'read' | 'listen';
  target: DictationTarget;
  value?: string;
  onText: (text: string, send: boolean) => void;
}) {
  const { t } = useTranslation();
  const isAnswer = target.inputKind === 'interaction';
  const { trackEvent } = useTracking();
  const { requestExclusive, releaseExclusive } = useExclusiveAudio();
  const [phase, setPhase] = useState<Phase>('idle');
  const current = useRef<Attempt | null>(null);
  const levels = useRef<number[]>([]);
  const deliver = useRef(onText);
  useLayoutEffect(() => {
    deliver.current = onText;
  });
  const cancel = useCallback(() => current.current?.cancel(), []);
  const active = phase !== 'idle';
  useLayoutEffect(() => {
    if (!active) return;
    const hide = () => {
      if (document.hidden) cancel();
    };
    document.addEventListener('visibilitychange', hide);
    window.addEventListener('pagehide', cancel);
    return () => {
      document.removeEventListener('visibilitychange', hide);
      window.removeEventListener('pagehide', cancel);
      cancel();
    };
  }, [
    active,
    cancel,
    enabled,
    mode,
    target.elementBid,
    target.outlineBid,
    target.shifuBid,
    target.preview,
    controlledValue,
  ]);

  // Restore the selection without focusing the field or opening a mobile keyboard.
  const selection = useRef<{ value: string; from: number; to: number } | null>(
    null,
  );
  useLayoutEffect(() => {
    if (active || !selection.current) return;
    const range = selection.current;
    selection.current = null;
    const field = container.current?.querySelector('textarea');
    if (enabled && field && field.value === range.value) {
      field.setSelectionRange(range.from, range.to);
    }
  }, [active, container, enabled, controlledValue]);

  const start = async () => {
    if (!enabled || current.current || document.hidden) return;
    const field = container.current?.querySelector('textarea');
    // MarkdownFlow owns the answer value. Snapshot it at the mic gesture.
    const value = controlledValue ?? field?.value ?? '';
    const from = field?.selectionStart ?? value.length;
    const to = field?.selectionEnd ?? from;
    selection.current = { value, from, to };
    const identity = tokenTool.get().token;
    const controller = new AbortController();
    const { signal } = controller;
    let audio: LiveVoiceFollowUpAudio | undefined;
    let stream: MediaStream | undefined;
    let timer: number | undefined;
    let action: Action | 'none' = 'none';
    const parts: ArrayBuffer[] = [];
    let bytes = 0;
    let voiced = false;
    levels.current = [];
    const track = (outcome?: Outcome) => {
      if (target.preview) return;
      try {
        void trackEvent(
          isAnswer
            ? outcome
              ? 'learner_answer_dictation_result'
              : 'learner_answer_dictation_attempt'
            : outcome
              ? 'learner_follow_up_dictation_result'
              : 'learner_follow_up_dictation_attempt',
          outcome ? { mode, action, outcome } : { mode },
        )?.catch(() => {});
      } catch {}
    };
    const release = () => {
      window.clearTimeout(timer);
      stream?.getTracks().forEach(track => track.stop());
      stream = undefined;
      void audio?.stop().catch(() => {});
      audio = undefined;
      releaseExclusive();
    };
    const end = (outcome: Outcome, error?: unknown) => {
      if (signal.aborted) return;
      current.current = null;
      controller.abort();
      release();
      parts.length = 0;
      setPhase('idle');
      track(outcome);
      if (outcome === 'failed') {
        toast({
          variant: 'destructive',
          title:
            error instanceof DOMException && error.name === 'NotAllowedError'
              ? t('module.chat.liveVoiceErrors.microphone_denied')
              : error instanceof Error &&
                  'code' in error &&
                  error.code === DICTATION_RATE_LIMITED
                ? t('server.learn.dictationRateLimited')
                : isAnswer
                  ? t('module.chat.dictationAnswerFailed')
                  : t('module.chat.dictationFailed'),
        });
      }
    };
    const stale = () => {
      if (
        identity !== tokenTool.get().token ||
        (isAnswer &&
          (!field?.isConnected || field.disabled || field.value !== value))
      ) {
        end('cancelled');
      }
      return signal.aborted;
    };
    const finish = async (intent: Action) => {
      if (action !== 'none' || !audio || !stream || stale()) return;
      action = intent;
      setPhase('transcribing');
      try {
        await audio.finishCapture();
        if (stale()) return;
        release();
        if (!voiced || bytes < 8000) return end('cancelled');
        const pcm = new Blob(parts, { type: 'audio/pcm' });
        parts.length = 0;
        timer = window.setTimeout(() => end('failed'), 45000);
        const result = await transcribeFollowUp(target, pcm, signal);
        if (stale()) return;
        const text = result.text.trim();
        if (!text) return end('cancelled');
        const prefix = joinWords(value.slice(0, from), text);
        const draft = joinWords(prefix, value.slice(to));
        selection.current = {
          value: draft,
          from: prefix.length,
          to: prefix.length,
        };
        end('success');
        deliver.current(draft, intent === 'send');
      } catch (error) {
        end('failed', error);
      }
    };
    const onInputFrame = (frame: ArrayBuffer) => {
      if (signal.aborted || bytes >= MAX_BYTES) return;
      parts.push(frame);
      bytes += frame.byteLength;
      const samples = new Int16Array(frame);
      let energy = 0;
      for (const sample of samples) energy += sample * sample;
      const rms = Math.sqrt(energy / samples.length) / 32768;
      if (rms > 0.003) voiced = true;
      levels.current.push(Math.min(1, Math.sqrt(rms * 6)));
      if (levels.current.length > 64) levels.current.shift();
      if (bytes >= MAX_BYTES) void finish('stop');
    };
    const abort = () => end('cancelled');
    current.current = { cancel: abort, finish };
    setPhase('starting');
    track();
    requestExclusive(abort);
    try {
      // Both calls require the original user gesture on mobile browsers.
      await Promise.all([
        LiveVoiceFollowUpAudio.requestMicrophone(signal).then(granted => {
          if (signal.aborted)
            granted.getTracks().forEach(track => track.stop());
          else stream = granted;
        }),
        LiveVoiceFollowUpAudio.activate(
          {
            onInputFrame,
            onPlaybackProgress: () => {},
            onPlaybackComplete: () => {},
          },
          signal,
        ).then(graph => {
          if (signal.aborted) void graph.stop().catch(() => {});
          else audio = graph;
        }),
      ]);
      if (stale() || !audio || !stream) return;
      audio.attachMicrophone(stream);
      stream
        .getAudioTracks()[0]
        ?.addEventListener('ended', abort, { once: true, signal });
      audio.setAuthorizationDeadline(performance.now() + MAX_SECONDS * 1000);
      timer = window.setTimeout(() => void finish('stop'), MAX_SECONDS * 1000);
      setPhase('recording');
    } catch (error) {
      end('failed', error);
    }
  };

  return {
    isAnswer,
    phase,
    levels,
    start,
    cancel,
    finish: (intent: Action) => current.current?.finish(intent),
  };
}
