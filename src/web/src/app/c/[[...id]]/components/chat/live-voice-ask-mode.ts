export const resolveLiveVoiceAskAvailability = ({
  askMode,
  isClassroomMode,
}: {
  askMode: 'text' | 'live_voice' | 'disabled';
  isClassroomMode: boolean;
}) => {
  const configured = askMode !== 'text';
  return {
    configured,
    supported: askMode === 'live_voice' && !isClassroomMode,
  };
};

export type AskPresentationMode = 'text' | 'live_voice' | 'disabled';

export const resolveAskPresentationMode = ({
  configured,
  supported,
}: {
  configured: boolean;
  supported: boolean;
}): AskPresentationMode => {
  if (!configured) {
    return 'text';
  }
  return supported ? 'live_voice' : 'disabled';
};

export const hasLiveVoiceAskHistory = (askList: unknown): boolean =>
  Array.isArray(askList) && askList.length > 0;
