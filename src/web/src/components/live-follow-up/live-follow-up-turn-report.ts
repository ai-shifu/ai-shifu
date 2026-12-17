import type { LiveFollowUpTurnReport } from '@/lib/live-voice-follow-up';

export type LiveSpeakerReply = {
  messageId: string;
  text: string;
};

export type LiveTurnCommit = {
  messageId?: string;
  replies?: LiveSpeakerReply[];
  turnIndex: number;
  userTranscript: string;
  playedAnswerTranscript: string;
  fullAnswerTranscript: string;
  interrupted: boolean;
  usageMetadata: Record<string, unknown> | null;
  latencyMs: number;
};

const MAX_UNLOAD_REPORT_BYTES = 60 * 1024 - 256;
// Match live_follow_up_routes.py and live_follow_up_session_store.py.
const MAX_TRANSCRIPT_CHARACTERS = 32_000;
const MAX_SESSION_TURNS = 200;
const MAX_LATENCY_MS = 900_000;

export const toLiveTurnReport = (
  commit: LiveTurnCommit,
): LiveFollowUpTurnReport => ({
  turn_index: commit.turnIndex,
  user_transcript: commit.userTranscript,
  played_answer_transcript:
    commit.replies === undefined ? commit.playedAnswerTranscript : '',
  ...(commit.messageId !== undefined && commit.replies !== undefined
    ? {
        message_id: commit.messageId,
        replies: commit.replies.map(reply => ({
          message_id: reply.messageId,
          text: reply.text,
        })),
      }
    : {}),
  interrupted: commit.interrupted,
  usage_metadata: commit.usageMetadata,
  latency_ms: commit.latencyMs,
});

export const fitsUnloadRequest = (commits: LiveTurnCommit[]) =>
  new Blob([JSON.stringify(commits.map(toLiveTurnReport))]).size <=
  MAX_UNLOAD_REPORT_BYTES;

/** Check a candidate display update with the same encoding used at End. */
export const fitsGptLiveTurnReport = (
  turnIndex: number,
  learner: LiveSpeakerReply,
  replies: LiveSpeakerReply[],
) => {
  if (
    turnIndex > MAX_SESSION_TURNS ||
    [learner, ...replies].some(
      ({ text }) =>
        text.length > MAX_TRANSCRIPT_CHARACTERS &&
        Array.from(text).length > MAX_TRANSCRIPT_CHARACTERS,
    )
  ) {
    return false;
  }
  return fitsUnloadRequest([
    {
      messageId: learner.messageId,
      turnIndex,
      userTranscript: learner.text,
      replies,
      playedAnswerTranscript: '',
      fullAnswerTranscript: '',
      interrupted: false,
      usageMetadata: null,
      latencyMs: MAX_LATENCY_MS,
    },
  ]);
};
