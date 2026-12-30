import type {
  LiveAskLearningMode,
  LiveAskSurface,
  LiveAskState,
  LiveAskCapacityScope,
  LiveAskTranscriptRole,
  LiveAskControlReason,
  LiveProvider,
} from '@/lib/live-voice-ask';
import type {
  LiveVoiceAskErrorCode,
  LiveVoiceAskEndReason,
  LiveVoiceAskPauseReason,
} from './live-voice-ask-analytics';
import type { LiveSpeakerReply } from './live-ask-turn-writer';
import type { LiveReadinessState } from './use-live-ask-readiness';
// JavaScript string length counts UTF-16 code units. Trim before checking.
export const LIVE_QUESTION_LIMIT = 8_000;

export type LiveVoiceTranscript = {
  messageId?: string;
  role: LiveAskTranscriptRole;
  turnIndex: number;
  text: string;
  final: boolean;
};

export type LiveVoiceAskTarget = {
  anchorElementBid: string;
  surface: LiveAskSurface;
};
export type StartTarget = LiveVoiceAskTarget;

export type LiveVoiceAskHistoryTurn = {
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
  capacityScopes?: LiveAskCapacityScope[];
  reason?: LiveAskControlReason;
  stage: 'session_create' | 'resume' | 'heartbeat' | 'websocket';
  websocketCloseCode?: number;
};

// A muted microphone stays attached for the duration of voice chat.
// Text-only Live sessions have no microphone, even while the teacher speaks.
export type MicrophoneMode = 'off' | 'muted' | 'live';

export type LiveVoiceAskViewState = {
  open: boolean;
  paused: boolean;
  state: LiveAskState;
  microphoneMode: MicrophoneMode;
  inputActive: boolean;
  microphonePending: boolean;
  microphoneError: LiveVoiceAskErrorCode | null;
  textPending: boolean;
  anchorElementBid: string | null;
  warning: boolean;
  errorCode: LiveVoiceAskErrorCode | null;
  errorDiagnostic?: LiveVoiceErrorDiagnostic | null;
  retryable: boolean;
  retryAvailableAt: number | null;
  endReason: LiveVoiceAskEndReason | null;
};

export type LiveVoiceAskController = LiveVoiceAskViewState & {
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
  pause: (reason?: LiveVoiceAskPauseReason) => void;
};

export type UseLiveVoiceAskOptions = {
  liveProvider?: LiveProvider;
  shifuBid: string;
  outlineBid: string;
  previewMode: boolean;
  learningMode: LiveAskLearningMode;
  sessionScope: LiveAskLearningMode | 'classroom';
  onTurnCommitted?: (turn: LiveVoiceAskHistoryTurn) => void;
  onTurnFinalized?: (turn: LiveVoiceAskHistoryTurn) => void;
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
export const initialState: LiveVoiceAskViewState = {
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
