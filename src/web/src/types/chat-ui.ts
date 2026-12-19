import type { ComponentType, ReactNode } from 'react';
import type { DebugVariableValues } from '@/types/debug-session';
import type {
  AudioSegmentData,
  BlockType,
  ElementType,
  LikeStatus,
  ListenSlideData,
  StudyRecordPayload,
} from '@/api/learning';
import type { AudioTrack } from '@/lib/audio-utils';

export enum ChatContentItemType {
  CONTENT = 'content',
  INTERACTION = 'interaction',
  ASK = 'ask',
  LIKE_STATUS = 'likeStatus',
  ERROR = 'error',
}

export interface ChatContentItem {
  content?: string;
  customRenderBar?: (() => ReactNode | null) | ComponentType<any>;
  user_input?: string;
  readonly?: boolean;
  isHistory?: boolean;
  shouldRenderAsHistoryInReadMode?: boolean;
  shouldUseTypewriter?: boolean;
  element_bid: string;
  target_element_bid?: string;
  element_index?: number;
  generated_block_bid?: string;
  ask_element_bid?: string;
  interaction_mode?: 'text' | 'live_voice';
  parent_element_bid?: string;
  parent_block_bid?: string;
  like_status?: LikeStatus;
  type: ChatContentItemType | BlockType | ElementType;
  ask_list?: ChatContentItem[];
  isAskExpanded?: boolean;
  generateTime?: number;
  variables?: DebugVariableValues;
  audioUrl?: string;
  audioTracks?: AudioTrack[];
  isAudioStreaming?: boolean;
  isAudioBackfillReady?: boolean;
  listenAudioBackfillMode?: 'listen' | 'block';
  audioDurationMs?: number;
  listenSlides?: ListenSlideData[];
  element_type?: ElementType;
  run_event_seq?: number;
  is_dictation_anchor?: boolean;
  sequence_number?: number;
  is_marker?: boolean;
  is_new?: boolean;
  is_final?: boolean;
  is_renderable?: boolean;
  is_speakable?: boolean;
  audio_url?: string;
  audio_segments?: AudioSegmentData[];
  business_code?: number;
  payload?: StudyRecordPayload;
}
