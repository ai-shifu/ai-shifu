import type { ModelIndex } from '@/types/shifu';

export type ShifuSettingSaveAnalyticsInput = {
  shifuBid: string;
  saveType: 'auto' | 'manual';
  ttsEnabled: boolean;
  defaultListenModeEnabled: boolean;
  useLearnerLanguage: boolean;
  askMode: 'text' | 'live_voice';
  price: number;
  mainModelIndex?: ModelIndex | null;
  askModelIndex?: ModelIndex | null;
  mainModelFallback?: boolean;
  askModelFallback?: boolean;
  dictationEnabled?: boolean;
};

const normalizeIndex = (value: unknown): ModelIndex =>
  typeof value === 'string' && /^[1-9]$/.test(value)
    ? (value as ModelIndex)
    : '1';

export const buildShifuSettingSaveAnalytics = ({
  shifuBid,
  saveType,
  ttsEnabled,
  defaultListenModeEnabled,
  useLearnerLanguage,
  askMode,
  price,
  mainModelIndex,
  askModelIndex,
  mainModelFallback = false,
  askModelFallback = false,
  dictationEnabled,
}: ShifuSettingSaveAnalyticsInput) => ({
  shifu_bid: shifuBid,
  save_type: saveType,
  tts_enabled: ttsEnabled,
  default_listen_mode_enabled: ttsEnabled && defaultListenModeEnabled,
  use_learner_language: useLearnerLanguage,
  // Preserve the existing Umami payload for saved reports.
  follow_up_mode: askMode,
  main_model_index: normalizeIndex(mainModelIndex),
  follow_up_model_index:
    askMode === 'live_voice' ? 'not_applicable' : normalizeIndex(askModelIndex),
  main_model_fallback: mainModelFallback,
  follow_up_model_fallback: askMode === 'live_voice' ? false : askModelFallback,
  ...(typeof dictationEnabled === 'boolean' && {
    dictation_enabled: dictationEnabled,
  }),
  price_tier:
    price === 0 ? 'free' : price < 0.5 ? 'micro_paid' : 'standard_paid',
});
