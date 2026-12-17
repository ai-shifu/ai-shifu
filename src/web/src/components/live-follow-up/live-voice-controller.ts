import type {
  LiveFollowUpLearningMode,
  LiveFollowUpSurface,
  LiveFollowUpState,
  LiveFollowUpCapacityScope,
  LiveFollowUpTranscriptRole,
  LiveFollowUpControlReason,
  LiveProvider,
} from '@/lib/live-voice-follow-up';
import type {
  LiveVoiceFollowUpErrorCode,
  LiveVoiceFollowUpEndReason,
  LiveVoiceFollowUpPauseReason,
} from './live-voice-follow-up-analytics';
import type { LiveSpeakerReply } from './live-follow-up-turn-writer';
import type { LiveReadinessState } from './use-live-follow-up-readiness';
// JavaScript string length counts UTF-16 code units. Trim before checking.
export const LIVE_QUESTION_LIMIT = 8_000;

export type LiveVoiceTranscript = {
  messageId?: string;
  role: LiveFollowUpTranscriptRole;
  turnIndex: number;
  text: string;
  final: boolean;
};

export type LiveVoiceFollowUpTarget = {
  anchorElementBid: string;
  surface: LiveFollowUpSurface;
};
export type StartTarget = LiveVoiceFollowUpTarget;

export type LiveVoiceFollowUpHistoryTurn = {
  messageId?: string;
  replies?: Array<LiveSpeakerReply & { elementBid?: string }>;
  sessionBid: string;
  outlineBid: string;
  anchorElementBid: string;
  turnIndex: number;
  userTranscript: string;
  assistantTranscript: string;
  interrupted: boolean;
  askElementBid?: string;
  answerElementBid?: string;
};

export type LiveVoiceErrorDiagnostic = {
  capacityScopes?: LiveFollowUpCapacityScope[];
  reason?: LiveFollowUpControlReason;
  stage: 'session_create' | 'resume' | 'heartbeat' | 'websocket';
  websocketCloseCode?: number;
};

// A muted microphone stays attached for the duration of voice chat.
// Text-only Live sessions have no microphone, even while the teacher speaks.
export type MicrophoneMode = 'off' | 'muted' | 'live';

export type LiveVoiceFollowUpViewState = {
  open: boolean;
  paused: boolean;
  state: LiveFollowUpState;
  microphoneMode: MicrophoneMode;
  inputActive: boolean;
  microphonePending: boolean;
  microphoneError: LiveVoiceFollowUpErrorCode | null;
  textPending: boolean;
  anchorElementBid: string | null;
  warning: boolean;
  errorCode: LiveVoiceFollowUpErrorCode | null;
  errorDiagnostic?: LiveVoiceErrorDiagnostic | null;
  retryable: boolean;
  retryAvailableAt: number | null;
  endReason: LiveVoiceFollowUpEndReason | null;
};

export type LiveVoiceFollowUpController = LiveVoiceFollowUpViewState & {
  liveProvider?: LiveProvider;
  readiness: LiveReadinessState;
  prepare: () => void;
  readVoiceLevel: () => number;
  start: (target: StartTarget) => void;
  startMicrophone: (target: StartTarget) => void;
  stopMicrophone: () => void;
  sendText: (
    target: StartTarget,
    text: string,
    method: 'keyboard' | 'button',
  ) => Promise<boolean>;
  retry: () => void;
  toggleMuted: () => void;
  end: () => void;
  close: () => void;
  pause: (reason?: LiveVoiceFollowUpPauseReason) => void;
};

export type UseLiveVoiceFollowUpOptions = {
  liveProvider?: LiveProvider;
  shifuBid: string;
  outlineBid: string;
  previewMode: boolean;
  learningMode: LiveFollowUpLearningMode;
  sessionScope: LiveFollowUpLearningMode | 'classroom';
  onTurnCommitted?: (turn: LiveVoiceFollowUpHistoryTurn) => void;
  onTurnFinalized?: (turn: LiveVoiceFollowUpHistoryTurn) => void;
  onTranscript?: (
    update: LiveVoiceTranscript & {
      sessionBid: string;
      outlineBid: string;
      anchorElementBid: string;
    },
  ) => void;
  onSessionFinished?: (session: {
    sessionBid: string;
    outlineBid: string;
    anchorElementBid: string;
  }) => void;
};
export const initialState: LiveVoiceFollowUpViewState = {
  open: false,
  paused: false,
  state: 'ended',
  microphoneMode: 'off',
  inputActive: false,
  microphonePending: false,
  microphoneError: null,
  textPending: false,
  anchorElementBid: null,
  warning: false,
  errorCode: null,
  errorDiagnostic: null,
  retryable: false,
  retryAvailableAt: null,
  endReason: null,
};
