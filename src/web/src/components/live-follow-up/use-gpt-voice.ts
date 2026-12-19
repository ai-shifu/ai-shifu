'use client';

import { useEffect, useRef, useState, useCallback } from 'react';
import { useTracking } from '@/hooks/use-tracking';
import useExclusiveAudio from '@/hooks/use-exclusive-audio';
import {
  endLiveFollowUpSession,
  LiveFollowUpControlError,
  type GptLiveSession,
  type LiveFollowUpTurnAcknowledgement,
} from '@/lib/live-voice-follow-up';
import { LiveFollowUpOwnership } from './live-follow-up-ownership';
import {
  LiveFollowUpTurnWriter,
  type LiveTurnCommit,
} from './live-follow-up-turn-writer';
import {
  LiveFollowUpSessionAdmission,
  UnconfirmedGptOfferError,
} from './live-follow-up-session-admission';
import { useLiveFollowUpReadiness } from './use-live-follow-up-readiness';
import {
  initialState,
  LIVE_QUESTION_LIMIT,
  type LiveVoiceFollowUpController,
  type LiveVoiceFollowUpViewState,
  type StartTarget,
  type UseLiveVoiceFollowUpOptions,
} from './live-voice-controller';
import * as analytics from './live-voice-follow-up-analytics';
import { GptPeer } from './gpt-peer';
import { GptTranscript, type GptTranscriptMessage } from './gpt-transcript';
import { buildGptUpdate } from './gpt-typed-question';

type ErrorCode = analytics.LiveVoiceFollowUpErrorCode;
type EndReason = analytics.LiveVoiceFollowUpEndReason;
type Question = { text: string; method: 'button' | 'keyboard'; id: string };

function failureCode(error: unknown): ErrorCode {
  if (error instanceof LiveFollowUpControlError) {
    if (
      error.reason === 'capacity_exceeded' ||
      error.reason === 'restart_limit'
    )
      return error.reason;
    if (error.reason === 'pending' || error.reason === 'response_lost')
      return 'network_error';
    return error.reason === 'admission_unavailable'
      ? 'server_error'
      : 'session_create_failed';
  }
  if (error instanceof DOMException) {
    if (error.name === 'NotAllowedError') return 'microphone_denied';
    if (error.name === 'NotFoundError') return 'microphone_unavailable';
    if (error.name === 'NotReadableError') return 'microphone_busy';
  }
  return 'network_error';
}

type Attempt = {
  target: StartTarget;
  peer?: GptPeer;
  ownership?: LiveFollowUpOwnership;
  writer?: LiveFollowUpTurnWriter;
  session?: GptLiveSession;
  transcript: GptTranscript;
  publishFinished: () => void;
  ready: Promise<boolean>;
  settle: (connected: boolean) => void;
  connected: boolean;
  readyAt?: number;
  reason?: 'user_start' | 'takeover';
  deadline: number;
  resuming?: symbol;
  cancelled?: boolean;
  timer?: ReturnType<typeof setTimeout>;
  paused: boolean;
  pending: boolean;
  sending: boolean;
  hadExchange: boolean;
  deferred?: LiveTurnCommit[];
  candidate?: Attempt;
  waiting?: { id: string; timer: ReturnType<typeof setTimeout> };
  track: (event: string, data: Record<string, unknown>) => void;
  base: Pick<
    UseLiveVoiceFollowUpOptions,
    'shifuBid' | 'outlineBid' | 'learningMode'
  > &
    Pick<StartTarget, 'surface'>;
};

function cancelCandidate(candidate: Attempt, cancelled: boolean) {
  candidate.cancelled = cancelled;
  candidate.peer?.close({ flush: false });
  candidate.settle(false);
  clearTimeout(candidate.timer);
}

function reportAttempt(attempt: Attempt, reason: 'user_start' | 'takeover') {
  if (attempt.reason) return;
  attempt.reason = reason;
  attempt.track(
    analytics.LIVE_VOICE_FOLLOW_UP_ATTEMPT_EVENT,
    analytics.buildLiveVoiceFollowUpAttemptAnalytics(attempt.base, reason),
  );
}

function reportConnectionResult(
  attempt: Attempt,
  outcome: analytics.LiveVoiceFollowUpOutcome,
  errorCode: ErrorCode,
) {
  reportAttempt(attempt, 'user_start');
  attempt.track(
    analytics.LIVE_VOICE_FOLLOW_UP_RESULT_EVENT,
    analytics.buildLiveVoiceFollowUpResultAnalytics({
      ...attempt.base,
      outcome,
      errorCode,
      connectionReason: attempt.reason!,
    }),
  );
  if (attempt.pending) microphoneResult(attempt, outcome, errorCode);
}

function microphoneResult(
  attempt: Attempt,
  outcome: analytics.LiveVoiceFollowUpOutcome,
  errorCode: ErrorCode,
) {
  attempt.track(
    analytics.LIVE_VOICE_FOLLOW_UP_MICROPHONE_RESULT_EVENT,
    analytics.buildLiveVoiceFollowUpMicrophoneAnalytics({
      ...attempt.base,
      outcome,
      errorCode,
      enabled: true,
    }),
  );
}

type GptOutcomes = {
  [analytics.LIVE_TEXT_DELIVERY]: 'accepted' | 'rejected';
  [analytics.LIVE_TEXT_REPLY]: 'cancelled' | 'rejected' | 'audible' | 'timeout';
  [analytics.LIVE_RESTART_RESULT]:
    | 'success'
    | 'cancelled'
    | 'refused'
    | 'failed';
};

function outcomeEvent<Event extends keyof GptOutcomes>(
  attempt: Attempt,
  name: Event,
  outcome: GptOutcomes[Event],
) {
  attempt.track(name, {
    ...analytics.buildLiveVoiceFollowUpAttemptAnalytics(attempt.base),
    outcome,
  });
}

function settleReply(
  attempt: Attempt,
  outcome: GptOutcomes[typeof analytics.LIVE_TEXT_REPLY],
  id = attempt.waiting?.id,
) {
  if (!attempt.waiting || attempt.waiting.id !== id) return false;
  clearTimeout(attempt.waiting.timer);
  attempt.waiting = undefined;
  outcomeEvent(attempt, analytics.LIVE_TEXT_REPLY, outcome);
  return true;
}

function enqueue(attempt: Attempt, turns: LiveTurnCommit[]) {
  if (turns.length) attempt.writer?.enqueue(turns);
}

export function useGptVoice(
  options: UseLiveVoiceFollowUpOptions,
): LiveVoiceFollowUpController {
  const { shifuBid, outlineBid, sessionScope, learningMode, previewMode } =
    options;
  const scope = JSON.stringify([
    shifuBid,
    outlineBid,
    sessionScope,
    previewMode,
  ]);
  const { trackEvent } = useTracking();
  const { requestExclusive, releaseExclusive } = useExclusiveAudio();
  const [view, setView] = useState<LiveVoiceFollowUpViewState>(initialState);
  const live = useRef<Attempt | null>(null);
  const closing = useRef(new Map<LiveFollowUpTurnWriter, string>());
  const drainPrevious = useRef<(() => Promise<void>) | null>(null);
  const [offerPending, setOfferPending] = useState(false);
  const admission = useRef(new LiveFollowUpSessionAdmission(setOfferPending));
  const { prepare, readiness } = useLiveFollowUpReadiness(
    scope,
    'openai',
    // An offer being retired here is not another device. Keep the draft
    // editable until retirement finishes, then refresh account ownership.
    view.state !== 'ended' || offerPending,
  );

  const retire = useCallback(
    (attempt: Attempt, end: string, unload = false) => {
      clearTimeout(attempt.timer);
      attempt.settle(false);
      settleReply(attempt, 'cancelled');
      attempt.ownership?.stop();
      attempt.peer?.close();
      if (attempt.session) attempt.publishFinished();
      const writer = attempt.writer;
      if (!writer) return;
      const save = unload
        ? writer.handOffForUnload([], end)
        : writer.finish(end);
      if (!unload) {
        const pending = closing.current;
        pending.set(writer, end);
        const done = () => pending.delete(writer);
        void save.then(done, done);
      }
      const drain = () => writer.retryFinish(end);
      drainPrevious.current = drain;
      void save.catch(() => {
        if (!live.current && drainPrevious.current === drain)
          setView(v => ({ ...v, errorCode: 'server_error' }));
      });
    },
    [],
  );

  const finish = useCallback(
    (reason: EndReason, error?: ErrorCode, unload = false) => {
      const attempt = live.current;
      if (!attempt) return;
      live.current = null;
      attempt.cancelled =
        reason === 'user_end' ||
        reason === 'user_close' ||
        reason === 'lesson_changed';
      if (attempt.candidate)
        cancelCandidate(attempt.candidate, attempt.cancelled);
      if (attempt.deferred) {
        const turns = attempt.deferred;
        attempt.deferred = undefined;
        enqueue(attempt, turns);
      }
      if (performance.now() >= attempt.deadline) {
        reason = 'timeout';
        error = 'session_expired';
      }
      retire(
        attempt,
        reason === 'user_end' || reason === 'user_close'
          ? 'ended_by_user'
          : reason,
        unload,
      );
      releaseExclusive();
      if (attempt.readyAt === undefined)
        reportConnectionResult(
          attempt,
          error ? 'failed' : 'cancelled',
          error ?? 'none',
        );
      else {
        if (attempt.pending)
          microphoneResult(
            attempt,
            error ? 'failed' : 'cancelled',
            error ?? 'none',
          );
        attempt.track(
          analytics.LIVE_VOICE_FOLLOW_UP_SESSION_END_EVENT,
          analytics.buildLiveVoiceFollowUpSessionEndAnalytics({
            ...attempt.base,
            durationMs: performance.now() - attempt.readyAt,
            hadExchange: attempt.hadExchange || attempt.transcript.exchanged,
            endReason: reason,
          }),
        );
      }
      setView({
        ...initialState,
        anchorElementBid: attempt.target.anchorElementBid,
        endReason: reason,
        errorCode: error ?? null,
      });
    },
    [releaseExclusive, retire],
  );

  const fail = useCallback(
    (attempt: Attempt, error?: unknown) => {
      if (live.current === attempt)
        finish('connection_error', failureCode(error));
    },
    [finish],
  );

  const pause = useCallback(
    (reason: analytics.LiveVoiceFollowUpPauseReason = 'panel_closed') => {
      const attempt = live.current;
      if (!attempt) return;
      if (attempt.readyAt === undefined) return finish('user_close');
      if (attempt.paused && !attempt.resuming) return;
      const wasPaused = attempt.paused;
      attempt.paused = true;
      attempt.resuming = undefined;
      if (attempt.pending) {
        microphoneResult(attempt, 'cancelled', 'none');
        attempt.pending = false;
      }
      if (attempt.candidate) {
        const next = attempt.candidate;
        if (attempt.deferred) {
          // The server may already be transferring ownership. Resolve that
          // request with both peers silent and preserve whichever call survives.
          next.paused = true;
          next.peer?.pause();
        } else {
          attempt.candidate = undefined;
          cancelCandidate(next, true);
        }
      }
      settleReply(attempt, 'cancelled');
      if (attempt.connected) {
        attempt.peer?.pause();
        attempt.ownership?.pause();
      } else {
        attempt.peer?.holdForValidation();
      }
      releaseExclusive();
      setView(v => ({
        ...v,
        paused: true,
        microphoneMode: 'off',
        microphonePending: false,
        inputActive: false,
      }));
      if (!wasPaused)
        attempt.track(
          analytics.LIVE_VOICE_FOLLOW_UP_PAUSE_EVENT,
          analytics.buildLiveVoiceFollowUpPauseAnalytics({
            ...attempt.base,
            reason,
          }),
        );
    },
    [finish, releaseExclusive],
  );

  const submitted = useCallback(
    (attempt: Attempt, question: Question, interrupted: boolean) => {
      settleReply(attempt, 'cancelled');
      attempt.track(
        analytics.LIVE_VOICE_FOLLOW_UP_TEXT_SUBMIT_EVENT,
        analytics.buildLiveVoiceFollowUpTextAnalytics({
          ...attempt.base,
          submissionMethod: question.method,
          interrupted,
        }),
      );
      attempt.waiting = {
        id: question.id,
        timer: setTimeout(() => {
          if (
            live.current === attempt &&
            settleReply(attempt, 'timeout', question.id)
          )
            setView(v => ({ ...v, errorCode: 'reply_timeout' }));
        }, 20_000),
      };
    },
    [],
  );

  // A connection owns its transcript, clock, callbacks and ordered outbox.
  // Keep the predecessor active until the server admits its replacement.
  const connect = useCallback(
    (target: StartTarget, question?: Question, prior?: Attempt) => {
      const { anchorElementBid } = target;
      const identity = () => ({
        outlineBid,
        anchorElementBid,
        sessionBid: attempt.session!.session_bid,
      });
      const history = (
        turn: LiveTurnCommit,
        ack?: LiveFollowUpTurnAcknowledgement,
      ) => ({
        ...identity(),
        turnIndex: turn.turnIndex,
        messageId: turn.messageId,
        userTranscript: turn.userTranscript,
        assistantTranscript: turn.playedAnswerTranscript,
        interrupted: turn.interrupted,
        askElementBid: ack?.ask_element_bid,
        answerElementBid: ack?.answer_element_bid || undefined,
        replies: turn.replies?.map(reply => ({
          ...reply,
          elementBid: ack?.replies?.find(
            item => item.message_id === reply.messageId,
          )?.element_bid,
        })),
      });
      // Allow early playback while server registration is in flight. Until
      // registration succeeds the draft still belongs to the composer.
      let provisional = question
        ? new Map<string, GptTranscriptMessage>()
        : undefined;
      let earlyReply = false;
      const show = (message: GptTranscriptMessage) => {
        if (attempt.session)
          options.onTranscript?.({ ...identity(), ...message });
      };
      const transcript = new GptTranscript(
        message => {
          if (provisional) provisional.set(message.messageId, message);
          else show(message);
        },
        turn => {
          if (provisional || !attempt.writer) return;
          options.onTurnFinalized?.(history(turn));
          try {
            if (attempt.deferred) attempt.deferred.push(turn);
            else enqueue(attempt, [turn]);
          } catch (error) {
            fail(attempt, error);
          }
        },
        () =>
          queueMicrotask(() => {
            if (live.current === attempt)
              finish('connection_error', 'server_error');
          }),
      );
      let settle!: (ready: boolean) => void;
      const ready = new Promise<boolean>(resolve => {
        settle = resolve;
      });
      const attempt: Attempt = {
        target,
        transcript,
        ready,
        settle,
        connected: false,
        hadExchange: false,
        publishFinished: () => options.onSessionFinished?.(identity()),
        base: { shifuBid, outlineBid, learningMode, surface: target.surface },
        deadline: Infinity,
        paused: false,
        pending: !question,
        sending: !!question,
        readyAt: prior?.readyAt,
        reason: prior?.reason,
        track: (event, data) => {
          if (
            previewMode ||
            target.surface === 'teacher_preview' ||
            sessionScope === 'classroom'
          )
            return;
          try {
            void Promise.resolve(
              trackEvent(event, { ...data, live_provider: 'openai' }),
            ).catch(() => {});
          } catch {
            /* Tracking is best effort. */
          }
        },
      };
      if (prior) prior.candidate = attempt;
      else {
        live.current = attempt;
        setView({
          ...initialState,
          open: true,
          state: 'connecting',
          anchorElementBid,
          microphonePending: !question,
          textPending: !!question,
        });
        requestExclusive(() => pause('audio_replaced'));
      }
      const current = () =>
        !notified &&
        (!document.hidden || attempt.paused) &&
        (live.current === attempt ||
          (!!prior && live.current === prior && prior.candidate === attempt));
      let interrupted = false;
      let muted = false;
      let notified = false;
      let awaitingAdmission = false;
      const failure = (error?: unknown) => {
        if (!current()) return;
        if (prior && live.current === prior) {
          if (
            (awaitingAdmission && error === undefined) ||
            error instanceof UnconfirmedGptOfferError
          ) {
            // The lost POST can still admit the replacement after a heartbeat
            // validates the old peer. Keep both directions closed while its
            // exact request is reconciled.
            fail(prior, error);
            return;
          }
          notified = true;
          clearTimeout(attempt.timer);
          attempt.peer?.close({ flush: false });
          // Revalidate the old revision before accepting more input. A lost
          // create response can mean the server already transferred ownership.
          void (async () => {
            try {
              await prior.ownership!.resume();
              if (live.current !== prior || prior.candidate !== attempt) return;
              if (prior.paused) prior.ownership!.pause();
              else prior.peer!.activate(!prior.peer!.muted);
              prior.candidate = undefined;
              const turns = prior.deferred ?? [];
              prior.deferred = undefined;
              enqueue(prior, turns);
              setView(v => ({ ...v, errorCode: failureCode(error) }));
            } catch (lost) {
              fail(prior, lost);
            } finally {
              attempt.settle(false);
            }
          })();
        } else fail(attempt, error);
      };
      const connected = async () => {
        if (
          !current() ||
          live.current !== attempt ||
          attempt.connected ||
          !attempt.session
        )
          return;
        if (performance.now() >= attempt.deadline) return finish('timeout');
        const peer = attempt.peer!;
        try {
          if (question) {
            peer.registerTyped(question.id, question.text);
            if (!attempt.paused) peer.activate(false);
            if (attempt.session.registration_status === 'pending') {
              await admission.current.register(attempt.session);
              if (!current()) return;
            }
            provisional?.forEach(show);
            provisional = undefined;
            submitted(attempt, question, interrupted);
            if (earlyReply) settleReply(attempt, 'audible', question.id);
          }
          attempt.connected = true;
          if (attempt.paused) {
            settleReply(attempt, 'cancelled');
            peer.pause();
            attempt.ownership?.pause();
          } else peer.activate(!muted);
          clearTimeout(attempt.timer);
          attempt.timer = setTimeout(
            () => {
              if (live.current === attempt)
                finish('timeout', 'session_expired');
            },
            Math.max(0, attempt.deadline - performance.now()),
          );
          if (!prior) {
            attempt.readyAt = performance.now();
            reportConnectionResult(attempt, 'success', 'none');
          }
          attempt.pending = false;
          if (question) attempt.sending = false;
          setView(v => ({
            ...v,
            state: 'listening',
            paused: attempt.paused,
            inputActive: peer.hasMicrophone && !muted && !attempt.paused,
            microphoneMode: peer.hasMicrophone
              ? muted
                ? 'muted'
                : 'live'
              : 'off',
            microphonePending: false,
            textPending: false,
          }));
          attempt.settle(true);
        } catch (error) {
          failure(error);
        }
      };
      const delivery = (id: string, outcome: 'accepted' | 'rejected') => {
        if (live.current !== attempt) return;
        outcomeEvent(attempt, analytics.LIVE_TEXT_DELIVERY, outcome);
        if (attempt.paused) return;
        if (outcome === 'rejected' && settleReply(attempt, 'rejected', id))
          setView(v => ({ ...v, errorCode: 'text_failed' }));
      };
      const setup = async () => {
        try {
          const peer = new GptPeer(
            transcript,
            () => void connected(),
            failure,
            {
              onAudibleReply: id => {
                if (live.current !== attempt) return;
                if (provisional && id === question?.id) earlyReply = true;
                else settleReply(attempt, 'audible', id);
              },
              onSpokenQuestion: () => {
                if (live.current === attempt) settleReply(attempt, 'cancelled');
              },
              onMicrophoneEnded: () => {
                if (live.current === attempt)
                  setView(v => ({
                    ...v,
                    microphoneMode: 'off',
                    inputActive: false,
                    microphoneError: 'microphone_unavailable',
                  }));
              },
              onTypedReceipt: id => delivery(id, 'accepted'),
              onTypedError: id => delivery(id, 'rejected'),
            },
          );
          attempt.peer = peer;
          if (prior) await peer.copyMicrophone(prior.peer!);
          else if (!question) await peer.capture();
          if (!current()) return;
          const setupDeadline = performance.now() + 20_000;
          attempt.timer = setTimeout(failure, 20_000);
          const offer = await peer.offer();
          if (!current()) return;
          if (prior) {
            await prior.writer!.drain();
            if (!current()) return;
            // Freeze the exact visible context until handover. The old
            // tracks can resume on refusal after ownership validation.
            interrupted = prior.peer!.audibleNow;
            muted = prior.peer!.muted;
            prior.peer!.holdForValidation();
            prior.deferred = [];
            prior.ownership!.pause();
          } else await drainPrevious.current?.();
          if (!current()) return;
          awaitingAdmission = true;
          const session = await admission.current.create(
            shifuBid,
            outlineBid,
            {
              anchor_element_bid: anchorElementBid,
              preview_mode: previewMode,
              learning_mode: learningMode,
              surface: target.surface,
              webrtc_offer: offer,
              ...(question && { initial_question: question.text }),
              ...(prior && {
                operation: 'replace',
                replace_session_bid: prior.session!.session_bid,
                expected_admission_revision: prior.session!.admission_revision,
                visible_messages: prior.transcript.visibleMessages().slice(-20),
              }),
            },
            current,
            prior ? undefined : reason => reportAttempt(attempt, reason),
          );
          awaitingAdmission = false;
          if (!current()) {
            await endLiveFollowUpSession(session.session_bid, 'ended_by_user');
            return;
          }
          if (prior) {
            attempt.paused = prior.paused;
            prior.candidate = undefined;
            live.current = attempt;
            const buffered = prior.deferred ?? [];
            prior.deferred = undefined;
            enqueue(prior, buffered);
            retire(prior, 'replaced');
            attempt.hadExchange =
              prior.hadExchange || prior.transcript.exchanged;
          }
          attempt.session = session;
          attempt.writer = new LiveFollowUpTurnWriter(
            session.session_bid,
            (turn, ack) => options.onTurnCommitted?.(history(turn, ack)),
            failure,
          );
          const remaining = session.expires_in_ms;
          if (
            typeof remaining !== 'number' ||
            !Number.isFinite(remaining) ||
            !session.admission_revision ||
            // A voice-only server may silently ignore the startup question.
            (question && !session.registration_status)
          )
            return failure();
          attempt.deadline = performance.now() + Math.min(remaining, 900_000);
          if (remaining <= 0) return finish('timeout');
          if (attempt.deadline < setupDeadline) {
            clearTimeout(attempt.timer);
            attempt.timer = setTimeout(() => {
              if (live.current === attempt)
                finish('timeout', 'session_expired');
            }, remaining);
          }
          let validated = false;
          attempt.ownership = new LiveFollowUpOwnership(
            session.session_bid,
            session.admission_revision,
            () => {
              validated = true;
            },
            failure,
          );
          await attempt.ownership.start(session.previous_admission_revision);
          if (!current()) return;
          if (!validated) return failure();
          if (performance.now() >= attempt.deadline) return finish('timeout');
          // Preserve the order of the two session outboxes even when the
          // predecessor's last acknowledgement is delayed.
          if (prior) await drainPrevious.current?.();
          if (current()) await peer.answer(session.webrtc_answer);
        } catch (error) {
          failure(error);
        }
      };
      void setup();
      return attempt;
    },
    [
      outlineBid,
      shifuBid,
      learningMode,
      options,
      fail,
      previewMode,
      sessionScope,
      trackEvent,
      requestExclusive,
      pause,
      finish,
      submitted,
      retire,
    ],
  );

  const resume = useCallback(
    async (attempt: Attempt, microphone: boolean) => {
      if (document.hidden) return false;
      const wasPaused = attempt.paused;
      const peer = attempt.peer!;
      let silentInput: Promise<void> | undefined;
      if (wasPaused && !microphone && attempt.pending) {
        // Send supersedes Start while a paused call is waiting for permission.
        // Invalidate that capture before waiting for the new ownership check.
        silentInput = peer.releaseMicrophone();
        microphoneResult(attempt, 'cancelled', 'none');
      }
      const request = Symbol();
      attempt.resuming = request;
      const current = () =>
        live.current === attempt && attempt.resuming === request;
      const canResume = () => {
        if (!current()) return false;
        if (document.hidden) {
          pause('page_hidden');
          return false;
        }
        if (performance.now() >= attempt.deadline) {
          finish('timeout', 'session_expired');
          return false;
        }
        return true;
      };
      attempt.pending = microphone;
      setView(v => ({
        ...v,
        microphonePending: microphone,
        microphoneError: null,
        errorCode: null,
      }));
      if (wasPaused) {
        requestExclusive(() => pause('audio_replaced'));
        try {
          await attempt.ownership!.resume();
        } catch (error) {
          if (current()) fail(attempt, error);
          return false;
        }
      }
      if (!canResume()) return false;
      // Once ownership is verified a denied microphone is a recoverable
      // input error. The same peer can still play replies and accept text.
      let microphoneError: ErrorCode | null = null;
      let audioReady = true;
      if (microphone) {
        try {
          await peer.capture();
        } catch (error) {
          microphoneError = failureCode(error);
        }
      } else {
        // This peer was unlocked on the original Start or Send. Restore its
        // context after revalidation with the speaker still at zero gain.
        [audioReady] = await Promise.all([peer.resumeAudio(), silentInput]);
      }
      if (!canResume()) return false;
      if (!audioReady) {
        pause();
        setView(v => ({ ...v, errorCode: 'text_failed' }));
        return false;
      }
      attempt.resuming = undefined;
      attempt.paused = false;
      attempt.pending = false;
      const capturing = microphone && !microphoneError;
      peer.activate(capturing);
      if (microphone)
        microphoneResult(
          attempt,
          microphoneError ? 'failed' : 'success',
          microphoneError ?? 'none',
        );
      setView(v => ({
        ...v,
        paused: false,
        microphoneMode: capturing ? 'live' : 'off',
        inputActive: capturing,
        microphonePending: false,
        microphoneError,
      }));
      if (wasPaused)
        attempt.track(
          analytics.LIVE_VOICE_FOLLOW_UP_RESUME_EVENT,
          analytics.buildLiveVoiceFollowUpResumeAnalytics(attempt.base),
        );
      return !microphoneError;
    },
    [requestExclusive, pause, finish, fail],
  );

  const eligible = !!outlineBid && sessionScope !== 'classroom';
  const start = useCallback(
    (target: StartTarget) => {
      if (!eligible || document.hidden) return;
      const previous = live.current;
      if (!previous) {
        if (readiness === 'ready') connect(target);
        return;
      }
      if (
        !previous.pending &&
        !previous.sending &&
        previous.connected &&
        previous.target.anchorElementBid === target.anchorElementBid &&
        (previous.paused || !previous.peer?.hasMicrophone)
      )
        void resume(previous, true);
    },
    [eligible, readiness, connect, resume],
  );

  const sendText = useCallback(
    async (target: StartTarget, input: string, method: Question['method']) => {
      const text = input.trim();
      if (
        !eligible ||
        document.hidden ||
        !text ||
        text.length > LIVE_QUESTION_LIMIT
      )
        return false;
      const question: Question = { text, method, id: crypto.randomUUID() };
      const attempt = live.current;
      if (!attempt)
        return readiness === 'ready' && connect(target, question).ready;
      if (
        attempt.sending ||
        attempt.target.anchorElementBid !== target.anchorElementBid
      )
        return false;
      attempt.sending = true;
      setView(v => ({ ...v, textPending: true, errorCode: null }));
      try {
        if (!(await attempt.ready) || live.current !== attempt) return false;
        if (attempt.paused && !(await resume(attempt, false))) return false;
        const wire = await buildGptUpdate(question.id, text);
        if (live.current !== attempt || attempt.paused || document.hidden)
          return false;
        if (wire === null) {
          attempt.track(
            analytics.LIVE_RESTART_ATTEMPT,
            analytics.buildLiveVoiceFollowUpAttemptAnalytics(attempt.base),
          );
          const replacement = connect(target, question, attempt);
          const sent = await replacement.ready;
          outcomeEvent(
            attempt,
            analytics.LIVE_RESTART_RESULT,
            sent
              ? 'success'
              : replacement.cancelled
                ? 'cancelled'
                : live.current === attempt
                  ? 'refused'
                  : 'failed',
          );
          return sent;
        }
        // Do not dispatch a question that cannot own another durable turn.
        if (!attempt.transcript.canSubmitTyped(text)) {
          finish('timeout', 'session_expired');
          return false;
        }
        const interrupted = attempt.peer!.sendTyped(wire, question.id, text);
        submitted(attempt, question, interrupted);
        return true;
      } catch {
        if (live.current === attempt)
          setView(v => ({ ...v, errorCode: 'text_failed' }));
        return false;
      } finally {
        attempt.sending = false;
        if (live.current === attempt)
          setView(v => ({ ...v, textPending: false }));
      }
    },
    [eligible, readiness, connect, resume, submitted, finish],
  );
  useEffect(() => {
    const hide = () => {
      if (document.hidden) pause('page_hidden');
      else if (live.current && performance.now() >= live.current.deadline)
        finish('timeout');
    };
    const leave = () => {
      for (const [writer, reason] of closing.current)
        void writer.handOffForUnload([], reason).catch(() => {});
      finish('lesson_changed', undefined, true);
    };
    document.addEventListener('visibilitychange', hide);
    window.addEventListener('pagehide', leave);
    return () => {
      document.removeEventListener('visibilitychange', hide);
      window.removeEventListener('pagehide', leave);
      finish('lesson_changed');
    };
  }, [scope, pause, finish]);

  const close = useCallback(() => finish('user_close'), [finish]);
  const readVoiceLevel = useCallback(
    () => live.current?.peer?.readLevel ?? 0,
    [],
  );
  const toggleMuted = useCallback(() => {
    const attempt = live.current;
    if (!attempt || attempt.pending || attempt.paused) return;
    const muted = attempt.peer?.toggle();
    if (muted === undefined) return;
    setView(v => ({
      ...v,
      microphoneMode: muted ? 'muted' : 'live',
      inputActive: !muted,
    }));
    attempt.track(
      analytics.LIVE_VOICE_FOLLOW_UP_MUTE_CHANGE_EVENT,
      analytics.buildLiveVoiceFollowUpMuteAnalytics(attempt.base, muted),
    );
  }, []);
  return {
    ...view,
    liveProvider: 'openai',
    prepare,
    readiness,
    readVoiceLevel,
    close,
    pause,
    start,
    startMicrophone: start,
    toggleMuted,
    end: () => finish('user_end'),
    retry: () => {},
    stopMicrophone: () => pause('microphone_off'),
    sendText,
  };
}
