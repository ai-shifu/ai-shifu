import {
  useCallback,
  useLayoutEffect,
  useRef,
  useState,
  type RefObject,
} from 'react';
import { useTranslation } from 'react-i18next';
import { transcribeFollowUp, type DictationTarget } from '@/api/learning';
import { LiveVoiceAskAudio } from '@/components/live-ask/live-voice-ask-audio';
import { useExclusiveAudio } from '@/hooks/use-exclusive-audio';
import { useTracking } from '@/hooks/use-tracking';
import { toast } from '@/hooks/use-toast';
import { useUserStore } from '@/store/use-user-store';
import { tokenTool } from '@/lib/shifu/token-storage';
import { subscribeToTrackingIdentityReplacement } from '@/lib/tracking';
import {
  useDictationOpus,
  useDictationRejectionHandler,
} from './dictation-availability';
import { createDictationOpusEncoder } from './dictation-opus';

type Phase = 'idle' | 'starting' | 'recording' | 'transcribing';
type Action = 'stop' | 'send';
type Outcome = 'success' | 'failed' | 'cancelled';
type Attempt = {
  cancel: () => void;
  finish: (action: Action) => void;
};

const DICTATION_RATE_LIMITED = 4024;
const DICTATION_DISABLED = 4025;
const DICTATION_UNAVAILABLE = 4026;
const MAX_CAPTURE_SECONDS = 120;
const PCM_BYTES_PER_SECOND = 16000 * 2;
const PCM_CHUNK_BYTES = PCM_BYTES_PER_SECOND * 10;
const MIN_PCM_BYTES = PCM_BYTES_PER_SECOND / 4;
const MAX_PCM_BYTES = MAX_CAPTURE_SECONDS * PCM_BYTES_PER_SECOND;
const UPLOAD_TIMEOUT_MS = 45000;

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
  draftRevision,
  onText,
}: {
  enabled: boolean;
  container: RefObject<HTMLElement | null>;
  mode: 'text' | 'live_voice' | 'read' | 'listen';
  target: DictationTarget;
  value?: string;
  draftRevision?: unknown;
  onText: (text: string, send: boolean) => void;
}) {
  const { t } = useTranslation();
  const onUnavailable = useDictationRejectionHandler();
  const opusEnabled = useDictationOpus();
  const learnerId = useUserStore(state => state.userInfo?.user_id);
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
    learnerId,
    draftRevision,
    target.inputKind,
  ]);

  // Restore the selection without focusing the field or opening a mobile keyboard.
  const selection = useRef<{
    value: string;
    from: number;
    to: number;
    direction?: HTMLTextAreaElement['selectionDirection'];
  } | null>(null);
  useLayoutEffect(() => {
    if (active || !selection.current) return;
    const range = selection.current;
    selection.current = null;
    const field = container.current?.querySelector('textarea');
    if (!enabled || !field || field.value !== range.value) return;
    const restore = () =>
      field.setSelectionRange(range.from, range.to, range.direction);
    restore();
    // Chromium can reset an unfocused textarea's selection after the click
    // that restores the editor. Never override a new edit or a focused caret.
    const frame = requestAnimationFrame(() => {
      if (
        field.isConnected &&
        document.activeElement !== field &&
        field.value === range.value &&
        (field.selectionStart !== range.from || field.selectionEnd !== range.to)
      ) {
        restore();
      }
    });
    return () => cancelAnimationFrame(frame);
  }, [active, container, enabled, controlledValue]);

  const start = async () => {
    if (!enabled || current.current || document.hidden) return;
    const field = container.current?.querySelector('textarea');
    if (!field || field.disabled || field.readOnly) return;
    const value = controlledValue ?? field.value;
    const from = field.selectionStart;
    const to = field.selectionEnd;
    selection.current = {
      value,
      from,
      to,
      direction: field.selectionDirection,
    };
    const identity = tokenTool.get().token;
    const controller = new AbortController();
    const { signal } = controller;
    let audio: LiveVoiceAskAudio | undefined;
    let opus: ReturnType<typeof createDictationOpusEncoder>;
    let stream: MediaStream | undefined;
    let timer: number | undefined;
    let action: Action | 'none' = 'none';
    const chunks: Blob[] = [];
    const parts: ArrayBuffer[] = [];
    let stagedBytes = 0;
    let bytes = 0;
    let voiced = false;
    levels.current = [];
    const identityChanged = () =>
      identity !== tokenTool.get().token ||
      learnerId !== useUserStore.getState().userInfo?.user_id;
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
      unsubscribeFromIdentity();
      controller.abort();
      opus?.close();
      opus = undefined;
      release();
      parts.length = 0;
      chunks.length = 0;
      levels.current = [];
      setPhase('idle');
      track(outcome);
      if (outcome === 'failed') {
        const code =
          error instanceof Error && 'code' in error ? error.code : undefined;
        let title: string;
        if (code === DICTATION_DISABLED || code === DICTATION_UNAVAILABLE) {
          onUnavailable?.();
          title =
            code === DICTATION_DISABLED
              ? t('server.learn.dictationDisabled')
              : t('server.learn.dictationUnavailable');
        } else if (code === DICTATION_RATE_LIMITED) {
          title = t('server.learn.dictationRateLimited');
        } else if (
          error instanceof DOMException &&
          error.name === 'NotAllowedError'
        ) {
          title = t('module.chat.dictationPermissionDenied');
        } else {
          title = isAnswer
            ? t('module.chat.dictationAnswerFailed')
            : t('module.chat.dictationFailed');
        }
        toast({ variant: 'destructive', title });
      }
    };
    const stale = () => {
      if (
        identityChanged() ||
        !field.isConnected ||
        field.disabled ||
        field.readOnly ||
        field.value !== value
      ) {
        selection.current = null;
        end('cancelled');
      }
      return signal.aborted;
    };
    const finish = async (intent: Action) => {
      if (action !== 'none' || !audio || !stream || stale()) return;
      action = intent;
      setPhase('transcribing');
      try {
        if (bytes < MAX_PCM_BYTES) await audio.finishCapture(signal);
        if (stale()) return;
        release();
        if (!voiced || bytes < MIN_PCM_BYTES) return end('cancelled');
        let recording: Blob | undefined;
        if (opus) {
          recording = await opus.finish();
          opus = undefined;
          if (stale()) return;
        }
        recording ??= new Blob([...chunks, ...parts], { type: 'audio/pcm' });
        chunks.length = 0;
        parts.length = 0;
        timer = window.setTimeout(() => end('failed'), UPLOAD_TIMEOUT_MS);
        const result = await transcribeFollowUp(target, recording, signal);
        if (stale()) return;
        if (typeof result?.text !== 'string') return end('failed');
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
      if (signal.aborted || bytes >= MAX_PCM_BYTES) return;
      const remaining = MAX_PCM_BYTES - bytes;
      if (frame.byteLength > remaining) frame = frame.slice(0, remaining);
      parts.push(frame);
      opus?.push(frame);
      bytes += frame.byteLength;
      const samples = new Int16Array(frame);
      let energy = 0;
      for (const sample of samples) energy += sample * sample;
      const rms = Math.sqrt(energy / samples.length) / 32768;
      if (rms > 0.003) voiced = true;
      levels.current.push(Math.min(1, Math.sqrt(rms * 6)));
      if (levels.current.length > 64) levels.current.shift();
      if (bytes >= MAX_PCM_BYTES) {
        void finish('stop');
        return;
      }
      if (
        voiced &&
        action === 'none' &&
        bytes - stagedBytes >= PCM_CHUNK_BYTES
      ) {
        try {
          chunks.push(new Blob(parts));
          stagedBytes = bytes;
          parts.length = 0;
        } catch (error) {
          return end('failed', error);
        }
      }
    };
    const abort = () => end('cancelled');
    const unsubscribeFromIdentity =
      subscribeToTrackingIdentityReplacement(abort);
    window.addEventListener(
      'storage',
      () => {
        if (identityChanged()) abort();
      },
      { signal },
    );
    current.current = { cancel: abort, finish };
    setPhase('starting');
    track();
    requestExclusive(abort);
    try {
      // Both calls require the original user gesture on mobile browsers.
      await Promise.all([
        LiveVoiceAskAudio.requestMicrophone(signal).then(granted => {
          if (signal.aborted)
            granted.getTracks().forEach(track => track.stop());
          else stream = granted;
        }),
        LiveVoiceAskAudio.activate(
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
      if (opusEnabled) opus = createDictationOpusEncoder(MAX_PCM_BYTES / 2);
      audio.attachMicrophone(stream);
      stream
        .getAudioTracks()[0]
        ?.addEventListener('ended', abort, { once: true, signal });
      audio.setAuthorizationDeadline(
        performance.now() + MAX_CAPTURE_SECONDS * 1000,
      );
      timer = window.setTimeout(
        () => void finish('stop'),
        MAX_CAPTURE_SECONDS * 1000,
      );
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
