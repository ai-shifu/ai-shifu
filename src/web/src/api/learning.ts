import request, { getCurrentRequestLanguage } from '@/lib/request';
import {
  dispatchSseBusinessError,
  onSseJson,
  openSseStream,
} from '@/lib/sse-client';
import { getResolvedBaseURL } from '@/lib/env-utils';
import type { CreditInsufficientAudience } from '@/lib/credit-insufficient-toast';

export type DictationTarget = {
  shifuBid: string;
  outlineBid: string;
  elementBid: string;
  preview: boolean;
  inputKind?: 'interaction';
};

export const transcribeFollowUp = (
  target: DictationTarget,
  pcm: Blob,
  signal: AbortSignal,
): Promise<{ text: string }> => {
  const body = new FormData();
  body.append('anchor_element_bid', target.elementBid);
  if (target.inputKind) body.append('input_kind', target.inputKind);
  body.append('preview_mode', String(target.preview));
  body.append('file', pcm, 'dictation.pcm');
  return request.post(
    `/api/learn/shifu/${encodeURIComponent(target.shifuBid)}/follow-up/${encodeURIComponent(target.outlineBid)}/transcription`,
    body,
    { signal, skipErrorToast: true, cache: 'no-store', redirect: 'error' },
  );
};

export const uploadLearnerImage = (file: File): Promise<string> => {
  const body = new FormData();
  body.append('file', file);
  return request.post('/api/learn/images', body, { skipErrorToast: true });
};
import {
  getMockRunFixtureMode,
  MockRunStreamFixtureSource,
} from './mock-run-stream-fixture';

export const ELEMENT_TYPE = {
  INTERACTION: 'interaction',
  HTML: 'html',
  TEXT: 'text',
  TABLES: 'tables',
  CODE: 'code',
  LATEX: 'latex',
  MD_IMG: 'md_img',
  MERMAID: 'mermaid',
  TITLE: 'title',
  SVG: 'svg',
  DIFF: 'diff',
  IMG: 'img',
  IMAGE: 'image',
} as const;

export type ElementType = (typeof ELEMENT_TYPE)[keyof typeof ELEMENT_TYPE];

// ===== Constants  Types for shared literals =====
// record history block type
export const BLOCK_TYPE = {
  CONTENT: 'content',
  INTERACTION: 'interaction',
  ASK: 'ask',
  ANSWER: 'answer',
  ERROR: 'error_message',
} as const;
export type BlockType = (typeof BLOCK_TYPE)[keyof typeof BLOCK_TYPE];

export const LIKE_STATUS = {
  LIKE: 'like',
  DISLIKE: 'dislike',
  NONE: 'none',
} as const;
export type LikeStatus = (typeof LIKE_STATUS)[keyof typeof LIKE_STATUS];

export const SSE_INPUT_TYPE = {
  NORMAL: 'normal',
  ASK: 'ask',
} as const;
export type SSE_INPUT_TYPE =
  (typeof SSE_INPUT_TYPE)[keyof typeof SSE_INPUT_TYPE];

export const LEARNING_PERMISSION = {
  NORMAL: 'normal',
  TRIAL: 'trial',
  GUEST: 'guest',
} as const;
export type LearningPermission =
  (typeof LEARNING_PERMISSION)[keyof typeof LEARNING_PERMISSION];

// run sse output type
export const SSE_OUTPUT_TYPE = {
  ELEMENT: 'element',
  CONTENT: 'content',
  ERROR: 'error',
  BREAK: 'break',
  ASK: 'ask',
  TEXT_END: 'done',
  INTERACTION: 'interaction',
  OUTLINE_ITEM_UPDATE: 'outline_item_update',
  HEARTBEAT: 'heartbeat',
  VARIABLE_UPDATE: 'variable_update',
  PROFILE_UPDATE: 'update_user_info', // TODO: update user_info
  // Audio types for TTS
  AUDIO_SEGMENT: 'audio_segment',
  AUDIO_COMPLETE: 'audio_complete',
  AUDIO_BACKFILL_READY: 'audio_backfill_ready',
  NEW_SLIDE: 'new_slide',
} as const;
export type SSE_OUTPUT_TYPE =
  (typeof SSE_OUTPUT_TYPE)[keyof typeof SSE_OUTPUT_TYPE];

export const SYS_INTERACTION_TYPE = {
  PAY: '_sys_pay',
  LOGIN: '_sys_login',
  NEXT_CHAPTER: '_sys_next_chapter',
} as const;
export const LESSON_FEEDBACK_VARIABLE_NAME =
  'sys_lesson_feedback_score' as const;
export const LESSON_FEEDBACK_INTERACTION_MARKER =
  `%{{${LESSON_FEEDBACK_VARIABLE_NAME}}}` as const;

export interface SubtitleCueData {
  text: string;
  start_ms: number;
  end_ms: number;
  segment_index?: number;
  position?: number;
}

export interface StudyRecordAudioPayload {
  subtitle_cues?: SubtitleCueData[];
  [key: string]: unknown;
}

export interface StudyRecordPayload {
  audio?: StudyRecordAudioPayload;
  interaction_question?: string;
  previous_visuals?: unknown[];
  user_input?: string;
  [key: string]: unknown;
}

export interface StudyRecordItem {
  is_dictation_anchor?: boolean;
  element_type: ElementType;
  element_bid: string;
  element_index?: number;
  sequence_number?: number;
  target_element_bid?: string;
  change_type?: string;
  content: string;
  is_marker: boolean;
  is_new: boolean;
  is_renderable: boolean;
  is_speakable: boolean;
  like_status?: LikeStatus;
  generated_block_bid?: string;
  user_input?: string;
  payload?: StudyRecordPayload;
  isHistory?: boolean;
  is_final?: boolean;
  audio_url?: string;
  audio_segments?: AudioSegmentData[];
}

export type LessonAskMode = 'text' | 'live_voice' | 'disabled';

export interface OutlineItemUpdate {
  outline_bid: string;
  status: string;
  title: string;
  has_children: boolean;
}

export interface LessonStudyRecords {
  dictation_enabled?: boolean | null;
  elements: StudyRecordItem[];
  follow_up_mode?: LessonAskMode | null;
  last_progress_updated_at?: string | null;
  has_content_update_for_current_user?: boolean;
  outline_progress_updates?: OutlineItemUpdate[];
}

export interface GetLessonStudyRecordParams {
  shifu_bid: string;
  outline_bid: string;
  // Optional preview mode flag
  preview_mode?: boolean;
  signal?: AbortSignal;
}

export interface ApiResponse<T> {
  code: number;
  message: string;
  data: T;
}

export interface RunningResult {
  is_running: boolean;
  running_time: number;
}

export interface SubmitLessonFeedbackParams {
  shifu_bid: string;
  outline_bid: string;
  score: number;
  comment?: string;
  mode?: 'read' | 'listen';
}

export interface SubmitLessonFeedbackResult {
  lesson_feedback_bid: string;
  shifu_bid: string;
  outline_bid: string;
  score: number;
  comment: string;
  mode: 'read' | 'listen';
}

// Audio types for TTS
export interface AudioSegmentData {
  segment_index: number;
  audio_data: string; // Base64 encoded
  duration_ms: number;
  is_final: boolean;
  position?: number;
  stream_element_number?: number;
  stream_element_type?: string;
  element_id?: string;
  slide_id?: string;
  av_contract?: Record<string, unknown> | null;
  subtitle_cues?: SubtitleCueData[];
}

export interface AudioCompleteData {
  audio_url: string;
  audio_bid: string;
  duration_ms: number;
  position?: number;
  stream_element_number?: number;
  stream_element_type?: string;
  slide_id?: string;
  av_contract?: Record<string, unknown> | null;
  subtitle_cues?: SubtitleCueData[];
}

export interface ListenSlideData {
  slide_id: string;
  element_bid?: string;
  target_element_bid?: string;
  generated_block_bid?: string;
  slide_index: number;
  audio_position: number;
  visual_kind: string;
  segment_type: string;
  segment_content: string;
  source_span: number[];
  is_placeholder: boolean;
}

export interface StreamGeneratedBlockAudioParams {
  shifu_bid: string;
  generated_block_bid: string;
  preview_mode?: boolean;
  listen?: boolean;
  creditInsufficientAudience: CreditInsufficientAudience;
  onMessage: (data: any) => void;
  onError?: (error: unknown) => void;
}

export const getRunMessage = (
  shifu_bid: string,
  outline_bid: string,
  preview_mode: boolean,
  body: {
    input: Record<string, any> | string;
    language?: string;
    listen?: boolean;
    [key: string]: any;
  },
  creditInsufficientAudience: CreditInsufficientAudience,
  onMessage: (data: any) => void,
  onError?: (error: unknown) => void,
) => {
  const payload = { ...body };
  payload.listen = Boolean(body.listen);
  const requestLanguage =
    String(body.language || '').trim() || getCurrentRequestLanguage();
  if (requestLanguage) {
    payload.language = requestLanguage;
  } else {
    delete payload.language;
  }

  const baseURL = getResolvedBaseURL();

  // Convert input values to array format for markdown-flow 0.2.27+
  // Backend expects: { "variableName": ["value1", "value2"] }
  if (typeof body.input === 'object' && body.input !== null) {
    payload.input = Object.fromEntries(
      Object.entries(body.input).map(([key, value]) => [
        key,
        Array.isArray(value) ? value : [value],
      ]),
    );
  } else if (typeof body.input === 'string') {
    // If input is string, use default 'input' as key
    payload.input = { input: [body.input] };
  }

  const mockRunFixtureMode = getMockRunFixtureMode(body);
  if (mockRunFixtureMode) {
    const source = new MockRunStreamFixtureSource(mockRunFixtureMode);

    onSseJson(source, onMessage);

    source.addEventListener('error', e => {
      if (onError) {
        onError(e);
        return;
      }
      console.error('[Mock SSE error]', e);
    });

    source.stream();

    return source;
  }

  const url = `${baseURL}/api/learn/shifu/${shifu_bid}/run/${outline_bid}?preview_mode=${preview_mode}`;
  const source = openSseStream({
    url,
    method: 'PUT',
    payload,
    language: requestLanguage,
    meta: { creditInsufficientAudience },
    onBusinessError: (error, stream) => dispatchSseBusinessError(stream, error),
  });

  onSseJson(source, onMessage);

  source.addEventListener('error', e => {
    if (onError) {
      onError(e);
      return;
    }
    // Business errors (with `detail`) are never logged without a handler.
    if (!(e as { detail?: unknown }).detail) {
      console.error('[SSE error]', e);
    }
  });

  source.stream();

  return source;
};

const createSseSource = (
  url: string,
  payload: Record<string, unknown>,
  onMessage: (data: any) => void,
  onError?: (error: unknown) => void,
  creditInsufficientAudience: CreditInsufficientAudience = 'learner',
) => {
  const source = openSseStream({
    url,
    method: 'POST',
    payload,
    meta: { creditInsufficientAudience },
    onBusinessError: (error, stream) => dispatchSseBusinessError(stream, error),
  });

  onSseJson(source, onMessage);

  source.addEventListener('error', e => {
    onError?.(e);
  });

  source.stream();

  return source;
};

export const streamGeneratedBlockAudio = ({
  shifu_bid,
  generated_block_bid,
  preview_mode = false,
  listen = false,
  creditInsufficientAudience,
  onMessage,
  onError,
}: StreamGeneratedBlockAudioParams) => {
  const baseURL = getResolvedBaseURL();
  const url = `${baseURL}/api/learn/shifu/${shifu_bid}/generated-blocks/${generated_block_bid}/tts?preview_mode=${preview_mode}&listen=${listen}`;
  return createSseSource(
    url,
    {},
    onMessage,
    onError,
    creditInsufficientAudience,
  );
};

/**
 * Fetch course study records
 * @param {*} lessonId
 *  shifu_bid : shifu bid
    outline_bid: outline bid
    preview_mode: whether preview mode is enabled
 * @returns
 */
export const getLessonStudyRecord = async ({
  shifu_bid,
  outline_bid,
  preview_mode = false,
  signal,
}: GetLessonStudyRecordParams): Promise<LessonStudyRecords> => {
  return request
    .get(
      `/api/learn/shifu/${shifu_bid}/records/${outline_bid}?preview_mode=${preview_mode}`,
      // The caller of a cancellable read owns its retry and error feedback.
      signal ? { signal, skipErrorToast: true } : undefined,
    )
    .catch(() => {
      // when error, return empty records, go run api
      return {
        elements: [],
      };
    });
};

export const checkIsRunning = async (
  shifu_bid: string,
  outline_bid: string,
  signal?: AbortSignal,
): Promise<RunningResult> => {
  const url = `/api/learn/shifu/${shifu_bid}/run/${outline_bid}`;
  return signal
    ? request.get(url, { signal, skipErrorToast: true })
    : request.get(url);
};

export const submitLessonFeedback = async (
  params: SubmitLessonFeedbackParams,
): Promise<SubmitLessonFeedbackResult> => {
  const { shifu_bid, outline_bid, ...payload } = params;
  return request.post(
    `/api/learn/shifu/${shifu_bid}/lesson-feedback/${outline_bid}`,
    payload,
  );
};
