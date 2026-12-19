'use client';

import { useGeminiVoice } from './use-gemini-voice';
import { useGptVoice } from './use-gpt-voice';
import type {
  UseLiveVoiceFollowUpOptions,
  LiveVoiceFollowUpController,
} from './live-voice-controller';

export type * from './live-voice-controller';

export const useLiveVoiceFollowUp = (
  options: UseLiveVoiceFollowUpOptions,
): LiveVoiceFollowUpController => {
  const openai = options.liveProvider === 'openai';
  const gemini = useGeminiVoice({
    ...options,
    outlineBid: openai ? '' : options.outlineBid,
  });
  const gpt = useGptVoice({
    ...options,
    outlineBid: openai ? options.outlineBid : '',
  });
  return openai ? gpt : { ...gemini, liveProvider: 'google' };
};
