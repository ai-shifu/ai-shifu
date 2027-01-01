import { useCallback, useLayoutEffect, useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { transcribeInput, type DictationTarget } from '@/api/learning';
import { LiveVoiceAskAudio } from '@/components/live-ask/live-voice-ask-audio';
import { useExclusiveAudio } from '@/hooks/use-exclusive-audio';
import { useTracking } from '@/hooks/use-tracking';
import { toast } from '@/hooks/use-toast';
import { useUserStore } from '@/store/use-user-store';
import { tokenTool } from '@/lib/shifu/token-storage';
import { subscribeToTrackingIdentityReplacement } from '@/lib/tracking';
import { useDictationRejectionHandler } from './dictation-availability';

type Phase = 'idle' | 'starting' | 'recording' | 'transcribing';
type Outcome = 'success' | 'failed' | 'cancelled';
type Attempt = {
  cancel: () => void;
  finish: () => void;
};

const DICTATION_RATE_LIMITED = 4024;
const DICTATION_UNAVAILABLE = 4026;
const MAX_CAPTURE_SECONDS = 120;
const PCM_BYTES_PER_SECOND = 16000 * 2;
const MIN_PCM_BYTES = PCM_BYTES_PER_SECOND / 4;
const MAX_PCM_BYTES = MAX_CAPTURE_SECONDS * PCM_BYTES_PER_SECOND;
const UPLOAD_TIMEOUT_MS = 45000;

const STARTS_WITH_UNSPACED_SCRIPT =
  /^[\p{Script=Han}\p{Script=Hiragana}\p{Script=Katakana}\p{Script=Thai}\p{Script=Lao}\p{Script=Khmer}\p{Script=Myanmar}]/u;

function joinWords(left: string, right: string) {
  const boundary = left.match(/(\P{M})\p{M}*$/u)?.[1] ?? '';
  const gap =
    /[\p{L}\p{N}.,?!]/u.test(boundary) &&
    /^[\p{L}\p{N}]/u.test(right) &&
    !STARTS_WITH_UNSPACED_SCRIPT.test(boundary) &&
    !STARTS_WITH_UNSPACED_SCRIPT.test(right);
  return left + (gap ? ' ' : '') + right;
}

export function useDictation({
  enabled,
  getField,
  mode,
  target,
  value: controlledValue,
  draftRevision,
  applyEdit,
}: {
  enabled: boolean;
  getField: () => HTMLTextAreaElement | null | undefined;
  mode: 'text' | 'live_voice' | 'read' | 'listen';
  target: DictationTarget;
  value: string;
  draftRevision?: unknown;
  applyEdit: (edit: { draft: string; replacement: string }) => boolean | void;
}) {
  const { t } = useTranslation();
  const onUnavailable = useDictationRejectionHandler();
  const learnerId = useUserStore(state => state.userInfo?.user_id);
  const isAnswer = target.inputKind === 'interaction';
  const { trackEvent } = useTracking();
  const { requestExclusive, releaseExclusive } = useExclusiveAudio();
  const [phase, setPhase] = useState<Phase>('idle');
  const current = useRef<Attempt | null>(null);
  const levels = useRef<number[]>([]);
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
    field: HTMLTextAreaElement;
    value: string;
    from: number;
    to: number;
    direction?: HTMLTextAreaElement['selectionDirection'];
  } | null>(null);
  useLayoutEffect(() => {
    if (active || !selection.current) return;
    const range = selection.current;
    selection.current = null;
    const { field } = range;
    if (!enabled || !field.isConnected || field.value !== range.value) return;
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
  }, [active, enabled, controlledValue]);

  const start = async () => {
    if (!enabled || current.current || document.hidden) return;
    const field = getField();
    if (!field || field.disabled || field.readOnly) return;
    const value = field.value;
    const from = field.selectionStart;
    const to = field.selectionEnd;
    selection.current = {
      field,
      value,
      from,
      to,
      direction: field.selectionDirection,
    };
    const identity = tokenTool.get().token;
    const controller = new AbortController();
    const { signal } = controller;
    let audio: LiveVoiceAskAudio | undefined;
    let stream: MediaStream | undefined;
    let timer: number | undefined;
    let stopped = false;
    const parts: ArrayBuffer[] = [];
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
          outcome
            ? { mode, action: stopped ? 'stop' : 'none', outcome }
            : { mode },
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
      release();
      parts.length = 0;
      levels.current = [];
      setPhase('idle');
      track(outcome);
      if (outcome === 'failed') {
        const code =
          error instanceof Error && 'code' in error ? error.code : undefined;
        let title: string;
        if (code === DICTATION_UNAVAILABLE) {
          onUnavailable?.();
          title = t('server.learn.dictationUnavailable');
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
    const finish = async () => {
      if (stopped || !audio || !stream || stale()) return;
      stopped = true;
      setPhase('transcribing');
      try {
        await audio.finishCapture(signal);
        if (stale()) return;
        release();
        if (!voiced || bytes < MIN_PCM_BYTES) return end('cancelled');
        const pcm = new Blob(parts, { type: 'audio/pcm' });
        parts.length = 0;
        timer = window.setTimeout(() => end('failed'), UPLOAD_TIMEOUT_MS);
        const result = await transcribeInput(target, pcm, signal);
        if (stale()) return;
        if (typeof result?.text !== 'string') return end('failed');
        const text = result.text.trim();
        if (!text) return end('cancelled');
        const prefix = joinWords(value.slice(0, from), text);
        const suffix = value.slice(to);
        const draft = joinWords(prefix, suffix);
        const replacement = draft.slice(from, draft.length - suffix.length);
        // Keep the action captured at Start. A newer action would accept a
        // late result against a different question, choice or attachment.
        if (
          field.selectionStart !== from ||
          field.selectionEnd !== to ||
          applyEdit({ draft, replacement }) === false
        ) {
          selection.current = null;
          return end('cancelled');
        }
        selection.current = {
          field,
          value: draft,
          from: prefix.length,
          to: prefix.length,
        };
        end('success');
      } catch (error) {
        end('failed', error);
      }
    };
    const onInputFrame = (frame: ArrayBuffer) => {
      if (signal.aborted || bytes >= MAX_PCM_BYTES) return;
      const remaining = MAX_PCM_BYTES - bytes;
      if (frame.byteLength > remaining) frame = frame.slice(0, remaining);
      parts.push(frame);
      bytes += frame.byteLength;
      const samples = new Int16Array(frame);
      let energy = 0;
      for (const sample of samples) energy += sample * sample;
      const rms = Math.sqrt(energy / samples.length) / 32768;
      if (rms > 0.003) voiced = true;
      levels.current.push(Math.min(1, Math.sqrt(rms * 6)));
      if (levels.current.length > 64) levels.current.shift();
      if (bytes >= MAX_PCM_BYTES) void finish();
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
      audio.attachMicrophone(stream);
      stream
        .getAudioTracks()[0]
        ?.addEventListener('ended', abort, { once: true, signal });
      audio.setAuthorizationDeadline(
        performance.now() + MAX_CAPTURE_SECONDS * 1000,
      );
      timer = window.setTimeout(
        () => void finish(),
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
    finish: () => current.current?.finish(),
  };
}
