'use client';

import { useGeminiVoice } from './use-gemini-voice';
import { useGptVoice } from './use-gpt-voice';
import type {
  UseLiveVoiceAskOptions,
  LiveVoiceAskController,
} from './live-voice-controller';

export type * from './live-voice-controller';

export const useLiveVoiceAsk = (
  options: UseLiveVoiceAskOptions,
): LiveVoiceAskController => {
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
