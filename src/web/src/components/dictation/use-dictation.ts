import type {
  InputActionProps,
  InputSelection,
} from 'markdown-flow-ui/renderer';
import { useCallback, useLayoutEffect, useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { appendPcm16Level } from '@/lib/audio-levels';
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

export type DictationInputProps = {
  target: DictationTarget & { elementBid: string };
} & (
  | (InputActionProps & { mode: 'read' | 'listen' | 'text' })
  | (Omit<InputActionProps, 'insertText'> & {
      mode: 'live_voice';
      onValueChange: (draft: string) => void;
    })
);

export function useDictation(input: DictationInputProps) {
  const { disabled, mode, target, getSelection, setSelection, draftRevision } =
    input;
  const value = input.value.replace(/\r\n?/g, '\n');
  const { t } = useTranslation();
  const onUnavailable = useDictationRejectionHandler();
  const learnerId = useUserStore(state => state.userInfo?.user_id);
  const isAnswer = mode === 'read' || mode === 'listen';
  const { trackEvent } = useTracking();
  const { requestExclusive, releaseExclusive } = useExclusiveAudio();
  const [phase, setPhase] = useState<Phase>('idle');
  const current = useRef<Attempt | null>(null);
  const selection = useRef<(InputSelection & { value: string }) | null>(null);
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
      // A changed draft or target owns its own caret.
      if (current.current) selection.current = null;
      cancel();
    };
  }, [
    active,
    cancel,
    disabled,
    mode,
    target.elementBid,
    target.outlineBid,
    target.shifuBid,
    target.preview,
    value,
    learnerId,
    draftRevision,
  ]);

  // Restore the selection without focusing the field or opening a mobile keyboard.
  useLayoutEffect(() => {
    if (active || !selection.current) return;
    const range = selection.current;
    selection.current = null;
    if (disabled || value !== range.value || !setSelection?.(range)) return;
    // Chromium can reset the caret after the click that reveals the editor.
    const frame = requestAnimationFrame(() => {
      const current = getSelection?.();
      if (
        current &&
        !current.focused &&
        (current.start !== range.start || current.end !== range.end)
      )
        setSelection?.(range);
    });
    return () => cancelAnimationFrame(frame);
  }, [active, disabled, value, getSelection, setSelection]);

  const start = async () => {
    if (disabled || current.current || document.hidden) return;
    const range = getSelection?.();
    if (!range) return;
    const { start: from, end: to } = range;
    selection.current = { value, ...range };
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
    const currentSelection = () => {
      if (signal.aborted) return null;
      const range = identityChanged() ? null : getSelection?.();
      if (!range) {
        selection.current = null;
        end('cancelled');
      }
      return range;
    };
    const finish = async () => {
      if (stopped || !audio || !stream || !currentSelection()) return;
      stopped = true;
      setPhase('transcribing');
      try {
        await audio.finishCapture(signal);
        if (!currentSelection()) return;
        release();
        if (!voiced || bytes < MIN_PCM_BYTES) return end('cancelled');
        const pcm = new Blob(parts, { type: 'audio/pcm' });
        parts.length = 0;
        timer = window.setTimeout(() => end('failed'), UPLOAD_TIMEOUT_MS);
        const result = await transcribeInput(target, pcm, signal);
        const latest = currentSelection();
        if (!latest) return;
        if (typeof result?.text !== 'string') return end('failed');
        const text = result.text.trim().replace(/\r\n?/g, '\n');
        if (!text) return end('cancelled');
        const prefix = joinWords(value.slice(0, from), text);
        const suffix = value.slice(to);
        const draft = joinWords(prefix, suffix);
        const replacement = draft.slice(from, draft.length - suffix.length);
        // Keep the action captured at Start. A newer action would accept a
        // late result against a different question, choice or attachment.
        if (
          latest.start !== from ||
          latest.end !== to ||
          (input.mode !== 'live_voice' && !input.insertText(replacement))
        ) {
          selection.current = null;
          return end('cancelled');
        }
        if (input.mode === 'live_voice') input.onValueChange(draft);
        selection.current = {
          value: draft,
          start: prefix.length,
          end: prefix.length,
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
      if (appendPcm16Level(levels.current, frame) > 0.003) voiced = true;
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
      if (!currentSelection() || !audio || !stream) return;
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
