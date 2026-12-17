import type { LiveVoiceFollowUpController } from '@/components/live-follow-up/use-live-voice-follow-up';
import type { ChatContentItem } from '@/types/chat-ui';

export function hasDictationAnchor(item: ChatContentItem | undefined) {
  if (!item) return false;
  // Older servers omit the flag. Their saved elements have an event sequence
  // (including zero), while IDs rebuilt for display have none.
  return (
    item.is_dictation_anchor ?? (!item.isHistory || item.run_event_seq != null)
  );
}

// A typed exchange can keep Live open with the learner's microphone off.
export function liveVoiceBlocksDictation(live?: LiveVoiceFollowUpController) {
  return (
    !!live &&
    (live.microphonePending ||
      live.microphoneMode !== 'off' ||
      live.textPending ||
      live.reconnectPending ||
      live.teacherPlaybackPending ||
      (live.open && live.state !== 'ended' && live.state !== 'listening'))
  );
}

export const resolveLiveVoiceFollowUpAvailability = ({
  followUpMode,
  isClassroomMode,
}: {
  followUpMode: 'text' | 'live_voice' | 'disabled';
  isClassroomMode: boolean;
}) => {
  const configured = followUpMode !== 'text';
  return {
    configured,
    supported: followUpMode === 'live_voice' && !isClassroomMode,
  };
};

export type FollowUpPresentationMode = 'text' | 'live_voice' | 'disabled';

export const resolveFollowUpPresentationMode = ({
  configured,
  supported,
}: {
  configured: boolean;
  supported: boolean;
}): FollowUpPresentationMode => {
  if (!configured) {
    return 'text';
  }
  return supported ? 'live_voice' : 'disabled';
};

export const hasLiveVoiceFollowUpHistory = (askList: unknown): boolean =>
  Array.isArray(askList) && askList.length > 0;
