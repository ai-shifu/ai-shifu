import type {
  LiveAskLearningMode,
  LiveAskSurface,
} from '@/lib/live-voice-ask';

export const LIVE_VOICE_FOLLOW_UP_ATTEMPT_EVENT =
  'learner_voice_follow_up_attempt' as const;
export const LIVE_VOICE_FOLLOW_UP_RESULT_EVENT =
  'learner_voice_follow_up_result' as const;
export const LIVE_VOICE_FOLLOW_UP_RENEWAL_ATTEMPT_EVENT =
  'learner_voice_follow_up_renewal_attempt' as const;
export const LIVE_VOICE_FOLLOW_UP_RENEWAL_RESULT_EVENT =
  'learner_voice_follow_up_renewal_result' as const;
export const LIVE_VOICE_FOLLOW_UP_SESSION_END_EVENT =
  'learner_voice_follow_up_session_end' as const;
export const LIVE_VOICE_FOLLOW_UP_TEXT_SUBMIT_EVENT =
  'learner_voice_follow_up_text_submit' as const;
export const LIVE_TEXT_REPLY = 'learner_voice_follow_up_text_reply';
export const LIVE_TEXT_DELIVERY = 'learner_voice_follow_up_text_delivery';
export const LIVE_RESTART_ATTEMPT = 'learner_voice_follow_up_restart_attempt';
export const LIVE_RESTART_RESULT = 'learner_voice_follow_up_restart_result';
export const LIVE_VOICE_FOLLOW_UP_MICROPHONE_RESULT_EVENT =
  'learner_voice_follow_up_microphone_result' as const;
export const LIVE_VOICE_FOLLOW_UP_MUTE_CHANGE_EVENT =
  'learner_voice_follow_up_mute_change' as const;
export const LIVE_VOICE_FOLLOW_UP_PAUSE_EVENT =
  'learner_voice_follow_up_pause' as const;
export const LIVE_VOICE_FOLLOW_UP_RESUME_EVENT =
  'learner_voice_follow_up_resume' as const;

export const LIVE_VOICE_FOLLOW_UP_PAUSE_REASONS = [
  'panel_closed',
  'page_hidden',
  'audio_replaced',
  'microphone_off',
] as const;

export type LiveVoiceAskPauseReason =
  (typeof LIVE_VOICE_FOLLOW_UP_PAUSE_REASONS)[number];

export const buildLiveVoiceAskPauseAnalytics = (
  input: LiveVoiceAskBaseAnalyticsInput & {
    reason: LiveVoiceAskPauseReason;
  },
) => ({
  ...buildLiveVoiceAskAttemptAnalytics(input),
  reason: input.reason,
});

export const buildLiveVoiceAskResumeAnalytics = (
  input: LiveVoiceAskBaseAnalyticsInput,
) => buildLiveVoiceAskAttemptAnalytics(input);

export const buildLiveVoiceAskTextAnalytics = (
  input: LiveVoiceAskBaseAnalyticsInput & {
    submissionMethod: 'keyboard' | 'button';
    interrupted: boolean;
  },
) => ({
  ...buildLiveVoiceAskAttemptAnalytics(input),
  submission_method: input.submissionMethod,
  interrupted: input.interrupted,
});

export const buildLiveVoiceAskMuteAnalytics = (
  input: LiveVoiceAskBaseAnalyticsInput,
  muted: boolean,
) => ({
  ...buildLiveVoiceAskAttemptAnalytics(input),
  muted,
});

export const buildLiveVoiceAskMicrophoneAnalytics = (
  input: LiveVoiceAskBaseAnalyticsInput & {
    enabled: boolean;
    outcome: LiveVoiceAskOutcome;
    errorCode: LiveVoiceAskErrorCode;
  },
) => ({
  ...buildLiveVoiceAskAttemptAnalytics(input),
  enabled: input.enabled,
  outcome: input.outcome,
  error_code: input.errorCode,
});

export type LiveVoiceAskOutcome = 'success' | 'failed' | 'cancelled';
export type LiveVoiceConnectionReason =
  | 'user_start'
  | 'takeover'
  | 'expiry'
  | 'connection_lost';

export const LIVE_VOICE_FOLLOW_UP_ERROR_CODES = [
  'none',
  'microphone_denied',
  'microphone_unavailable',
  'microphone_busy',
  'audio_unavailable',
  'session_create_failed',
  'session_expired',
  'capacity_exceeded',
  'origin_rejected',
  'configuration_error',
  'network_error',
  'websocket_failed',
  'server_error',
  'reply_timeout',
  'restart_limit',
  'text_failed',
  'unknown',
] as const;

export type LiveVoiceAskErrorCode =
  (typeof LIVE_VOICE_FOLLOW_UP_ERROR_CODES)[number];

export const LIVE_VOICE_FOLLOW_UP_END_REASONS = [
  'user_end',
  'user_close',
  'timeout',
  'page_hidden',
  'lesson_changed',
  'connection_closed',
  'connection_error',
  'server_end',
  'server_timeout',
  'replaced',
] as const;

export type LiveVoiceAskEndReason =
  (typeof LIVE_VOICE_FOLLOW_UP_END_REASONS)[number];

type LiveVoiceAskBaseAnalyticsInput = {
  shifuBid: string;
  outlineBid: string;
  learningMode: LiveAskLearningMode;
  surface: LiveAskSurface;
};

export const shouldTrackLiveVoiceAsk = ({
  previewMode,
  learningMode,
}: {
  previewMode: boolean;
  learningMode: string;
}) => !previewMode && learningMode !== 'classroom';

export const normalizeLiveVoiceAskErrorCode = (
  code: unknown,
): LiveVoiceAskErrorCode => {
  const normalized = String(code || '').trim();
  const serverCodeAliases: Record<string, LiveVoiceAskErrorCode> = {
    auth_failed: 'session_expired',
    capacity_reached: 'capacity_exceeded',
    connection_lost: 'network_error',
    feature_disabled: 'configuration_error',
    invalid_audio: 'audio_unavailable',
    invalid_control: 'configuration_error',
    lease_lost: 'server_error',
    persistence_failed: 'server_error',
    service_unavailable: 'server_error',
    upstream_ended: 'server_error',
    upstream_unavailable: 'server_error',
  };
  if (serverCodeAliases[normalized]) {
    return serverCodeAliases[normalized];
  }
  return (LIVE_VOICE_FOLLOW_UP_ERROR_CODES as readonly string[]).includes(
    normalized,
  )
    ? (normalized as LiveVoiceAskErrorCode)
    : 'unknown';
};

export const normalizeLiveVoiceAskEndReason = (
  reason: unknown,
): LiveVoiceAskEndReason => {
  const normalized = String(reason || '').trim();
  return (LIVE_VOICE_FOLLOW_UP_END_REASONS as readonly string[]).includes(
    normalized,
  )
    ? (normalized as LiveVoiceAskEndReason)
    : 'server_end';
};

export const buildLiveVoiceAskAttemptAnalytics = (
  {
    shifuBid,
    outlineBid,
    learningMode,
    surface,
  }: LiveVoiceAskBaseAnalyticsInput,
  connectionReason?: LiveVoiceConnectionReason,
) => ({
  shifu_bid: shifuBid,
  outline_bid: outlineBid,
  learning_mode: learningMode,
  surface,
  ...(connectionReason && { connection_reason: connectionReason }),
});

export const buildLiveVoiceAskResultAnalytics = ({
  shifuBid,
  outlineBid,
  learningMode,
  surface,
  outcome,
  errorCode,
  connectionReason,
}: LiveVoiceAskBaseAnalyticsInput & {
  outcome: LiveVoiceAskOutcome;
  errorCode: LiveVoiceAskErrorCode;
  connectionReason?: LiveVoiceConnectionReason;
}) => ({
  shifu_bid: shifuBid,
  outline_bid: outlineBid,
  learning_mode: learningMode,
  surface,
  outcome,
  error_code: errorCode,
  ...(connectionReason && { connection_reason: connectionReason }),
});

export const buildLiveVoiceAskSessionEndAnalytics = ({
  shifuBid,
  outlineBid,
  learningMode,
  surface,
  durationMs,
  hadExchange,
  endReason,
}: LiveVoiceAskBaseAnalyticsInput & {
  durationMs: number;
  hadExchange: boolean;
  endReason: LiveVoiceAskEndReason;
}) => {
  const normalizedDurationMs = Number.isFinite(durationMs)
    ? Math.max(0, Math.round(durationMs))
    : 0;
  return {
    shifu_bid: shifuBid,
    outline_bid: outlineBid,
    learning_mode: learningMode,
    surface,
    duration_ms: normalizedDurationMs,
    had_exchange: hadExchange,
    end_reason: endReason,
  };
};
