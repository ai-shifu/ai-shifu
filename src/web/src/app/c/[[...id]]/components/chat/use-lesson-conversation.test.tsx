import { act, renderHook, waitFor } from '@testing-library/react';
import { toast, toastOnce } from '@/hooks/use-toast';
import useLessonConversation, {
  ChatContentItemType,
} from './use-lesson-conversation';
import { SSE_INPUT_TYPE, SSE_OUTPUT_TYPE } from '@/api/learning';
import {
  buildBaseParams,
  createDeferred,
  mobileWrapper,
  MockRunSource,
  wrapper,
  type ActiveRun,
  type RunRequestBody,
} from './use-lesson-conversation.test-support';
import { stopAllActiveLessonStreams } from '@/app/c/[[...id]]/events';
import { useLessonRunContentStore } from '@/store/use-lesson-run-content-store';

// The lesson API client pulls in the user store, whose transitive SSE import is
// ESM-only under jest; this suite never calls it.
jest.mock('@/api/lesson', () => ({}));

jest.mock('react-i18next', () => ({
  useTranslation: () => ({
    t: (key: string) => key,
    i18n: { language: 'en-US', changeLanguage: jest.fn() },
    ready: true,
  }),
}));

jest.mock('i18next', () => ({
  t: (key: string) => key,
}));

jest.mock('@/i18n', () => ({
  __esModule: true,
  default: {
    t: (key: string) => key,
    language: 'en-US',
    changeLanguage: jest.fn(),
  },
}));

jest.mock('remark-flow', () => ({
  createInteractionParser: jest.fn(() => ({
    parse: jest.fn(),
    parseToRemarkFormat: jest.fn(),
  })),
}));

jest.mock('@/hooks/use-toast', () => ({
  show: jest.fn(),
  toast: jest.fn(),
  toastOnce: jest.fn(),
  fail: jest.fn(),
}));

jest.mock('@/assets/learner/light/icon-ask.svg', () => ({
  __esModule: true,
  default: {
    src: '/ask.svg',
  },
}));

declare global {
  var __chatHookMockUpdateUserInfo__: jest.Mock | undefined;

  var __chatHookMockUpdateResetedChapterId__: jest.Mock | undefined;

  var __chatHookMockUpdateResetedLessonId__: jest.Mock | undefined;

  var __chatHookIsCurrentUserCourseOwner__: boolean | null | undefined;

  var __chatHookCourseState__:
    | { resetedLessonId: string | null; resettingLessonId: string }
    | undefined;

  var __chatHookCourseListeners__:
    | Array<(value: unknown) => unknown>
    | undefined;
}

jest.mock('@/store/use-course-store', () => ({
  useCourseStore: (() => {
    globalThis.__chatHookMockUpdateResetedChapterId__ = jest.fn();
    globalThis.__chatHookMockUpdateResetedLessonId__ = jest.fn();
    globalThis.__chatHookIsCurrentUserCourseOwner__ = true;
    globalThis.__chatHookCourseListeners__ = [];
    const state = {
      resetedLessonId: null as string | null,
      resettingLessonId: '',
      updateResetedChapterId: globalThis.__chatHookMockUpdateResetedChapterId__,
      updateResetedLessonId: globalThis.__chatHookMockUpdateResetedLessonId__,
      get isCurrentUserCourseOwner() {
        return globalThis.__chatHookIsCurrentUserCourseOwner__ === undefined
          ? true
          : globalThis.__chatHookIsCurrentUserCourseOwner__;
      },
    };
    globalThis.__chatHookCourseState__ = state;
    return Object.assign(
      (selector?: (store: typeof state) => unknown) =>
        selector ? selector(state) : state,
      {
        // Keeps the listener, so a test can play a store change the way zustand delivers it.
        subscribe: jest.fn(
          (_selector: unknown, listener: (value: unknown) => unknown) => {
            const listeners = globalThis.__chatHookCourseListeners__!;
            listeners.push(listener);
            return jest.fn(() => {
              const index = listeners.indexOf(listener);
              if (index >= 0) {
                listeners.splice(index, 1);
              }
            });
          },
        ),
      },
    );
  })(),
}));

jest.mock('@/store', () => ({
  useUserStore: (() => {
    globalThis.__chatHookMockUpdateUserInfo__ = jest.fn();
    const state = {
      isLoggedIn: false,
      updateUserInfo: globalThis.__chatHookMockUpdateUserInfo__,
    };
    return Object.assign(
      (selector?: (store: typeof state) => unknown) =>
        selector ? selector(state) : state,
      {
        subscribe: jest.fn(() => jest.fn()),
        getState: jest.fn(() => ({
          getToken: () => '',
          updateUserInfo: globalThis.__chatHookMockUpdateUserInfo__,
        })),
      },
    );
  })(),
}));

const mockGetLessonStudyRecord = jest.fn();
const mockGetRunMessage = jest.fn();
const mockCheckIsRunning = jest.fn();
const mockStreamGeneratedBlockAudio = jest.fn();
const mockSubmitLessonFeedback = jest.fn();
const mockGetShifuDraftMeta = jest.fn();

jest.mock('@/api', () => ({
  __esModule: true,
  default: {
    getShifuDraftMeta: (...args: unknown[]) => mockGetShifuDraftMeta(...args),
  },
}));

jest.mock('@/api/learning', () => {
  return {
    BLOCK_TYPE: {
      CONTENT: 'content',
      INTERACTION: 'interaction',
      ASK: 'ask',
      ANSWER: 'answer',
      ERROR: 'error_message',
    },
    ELEMENT_TYPE: {
      CONTENT: 'content',
      INTERACTION: 'interaction',
      ASK: 'ask',
      ANSWER: 'answer',
      ERROR: 'error_message',
    },
    LIKE_STATUS: {
      LIKE: 'like',
      DISLIKE: 'dislike',
      NONE: 'none',
    },
    SSE_INPUT_TYPE: {
      NORMAL: 'normal',
      ASK: 'ask',
    },
    SSE_OUTPUT_TYPE: {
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
      PROFILE_UPDATE: 'update_user_info',
      AUDIO_SEGMENT: 'audio_segment',
      AUDIO_COMPLETE: 'audio_complete',
      AUDIO_BACKFILL_READY: 'audio_backfill_ready',
      NEW_SLIDE: 'new_slide',
    },
    SYS_INTERACTION_TYPE: {
      PAY: '_sys_pay',
      LOGIN: '_sys_login',
      NEXT_CHAPTER: '_sys_next_chapter',
    },
    LESSON_FEEDBACK_VARIABLE_NAME: 'sys_lesson_feedback_score',
    LESSON_FEEDBACK_INTERACTION_MARKER: '%{{sys_lesson_feedback_score}}',
    getLessonStudyRecord: (...args: unknown[]) =>
      mockGetLessonStudyRecord(...args),
    getRunMessage: (...args: unknown[]) => mockGetRunMessage(...args),
    checkIsRunning: (...args: unknown[]) => mockCheckIsRunning(...args),
    streamGeneratedBlockAudio: (...args: unknown[]) =>
      mockStreamGeneratedBlockAudio(...args),
    submitLessonFeedback: (...args: unknown[]) =>
      mockSubmitLessonFeedback(...args),
  };
});

describe('useLessonConversation stream cleanup', () => {
  let activeRun: ActiveRun | undefined;

  beforeEach(() => {
    jest.clearAllMocks();
    mockStreamGeneratedBlockAudio.mockReset();
    mockGetShifuDraftMeta.mockReset();
    globalThis.__chatHookIsCurrentUserCourseOwner__ = true;
    useLessonRunContentStore.getState().clearAll();
    activeRun = undefined;

    mockGetLessonStudyRecord.mockResolvedValue({
      mdflow: '',
      elements: [],
      records: [],
      slides: [],
    });
    mockCheckIsRunning.mockResolvedValue({
      is_running: false,
      running_time: 0,
    });
    mockSubmitLessonFeedback.mockResolvedValue({});
    mockGetShifuDraftMeta.mockResolvedValue({
      updated_at: '2026-06-30T12:00:00+08:00',
    });

    mockGetRunMessage.mockImplementation(
      (
        _shifuBid: string,
        _outlineBid: string,
        _previewMode: boolean,
        _body: RunRequestBody,
        _creditInsufficientAudience: string,
        onMessage: (response: any) => Promise<void> | void,
        onError: (error: unknown) => void,
      ) => {
        const source = new MockRunSource();
        activeRun = {
          source,
          onMessage,
          onError,
        };
        return source;
      },
    );
  });

  it.each(['success', 'business', 'transport', 'closed', 'stop', 'unmount'])(
    'tracks draft regeneration outcome %s once with exact element anchors',
    async outcome => {
      const params = {
        ...buildBaseParams(),
        previewMode: true,
        trackEvent: jest.fn(),
      };
      const { result, unmount } = renderHook(
        () => useLessonConversation(params),
        {
          wrapper,
        },
      );
      await waitFor(() => expect(activeRun).toBeDefined());
      await act(async () => {
        for (const [element_bid, content] of [
          ['part-1', 'First paragraph'],
          ['part-2', 'Second paragraph'],
        ]) {
          await activeRun?.onMessage({
            type: SSE_OUTPUT_TYPE.ELEMENT,
            content: {
              element_bid,
              generated_block_bid: 'shared-block',
              element_type: 'content',
              content,
              like_status: 'none',
            },
          });
        }
        await activeRun?.onMessage({
          type: SSE_OUTPUT_TYPE.TEXT_END,
          is_terminal: true,
          content: '',
        });
      });
      expect(
        params.trackEvent.mock.calls.filter(([name]) =>
          name.startsWith('teacher_preview_rewind'),
        ),
      ).toHaveLength(0);
      await act(async () => {
        await result.current.onRefresh('part-2');
      });
      expect(mockGetRunMessage.mock.calls.at(-1)?.[3]).toMatchObject({
        reload_generated_block_bid: 'shared-block',
        reload_element_bid: 'part-2',
        input: '',
      });
      expect(
        result.current.items.some(item => item.element_bid === 'part-1'),
      ).toBe(false);
      expect(params.trackEvent).toHaveBeenCalledWith(
        'teacher_preview_rewind_start',
        {
          shifu_bid: params.shifuBid,
          outline_bid: params.outlineBid,
          learning_mode: 'read',
          operation: 'regenerate',
        },
      );
      const stream = activeRun;
      await act(async () => {
        await stream?.onMessage({
          type: SSE_OUTPUT_TYPE.TEXT_END,
          content: '',
          is_terminal: false,
        });
      });
      expect(
        params.trackEvent.mock.calls.filter(
          ([name]) => name === 'teacher_preview_rewind_result',
        ),
      ).toHaveLength(0);
      await act(async () => {
        if (outcome === 'success')
          await stream?.onMessage({
            type: SSE_OUTPUT_TYPE.TEXT_END,
            content: '',
            is_terminal: true,
          });
        if (outcome === 'business')
          await stream?.onMessage({
            type: SSE_OUTPUT_TYPE.ERROR,
            content: 'Failure',
          });
        if (outcome === 'transport') stream?.onError(new Error('Failure'));
        if (outcome === 'closed') stream?.source.close();
        if (outcome === 'stop') stopAllActiveLessonStreams();
        if (outcome === 'unmount') unmount();
        stream?.onError(new Error('Late failure'));
      });
      const terminal = params.trackEvent.mock.calls.filter(
        ([name]) => name === 'teacher_preview_rewind_result',
      );
      expect(terminal).toEqual([
        [
          'teacher_preview_rewind_result',
          {
            shifu_bid: params.shifuBid,
            outline_bid: params.outlineBid,
            learning_mode: 'read',
            operation: 'regenerate',
            result:
              outcome === 'success'
                ? 'success'
                : ['stop', 'unmount'].includes(outcome)
                  ? 'cancelled'
                  : 'failed',
          },
        ],
      ]);
    },
  );

  it.each([
    'success',
    'business',
    'transport',
    'closed',
    'stop',
    'unmount',
    'replacement',
  ])(
    'carries one draft rewind outcome through automatic continuations: %s',
    async outcome => {
      const params = {
        ...buildBaseParams(),
        previewMode: true,
        trackEvent: jest.fn(),
      };
      const { result, unmount } = renderHook(
        () => useLessonConversation(params),
        {
          wrapper,
        },
      );
      await waitFor(() => expect(activeRun).toBeDefined());
      const emitContent = async (elementBid: string) => {
        await activeRun?.onMessage({
          type: SSE_OUTPUT_TYPE.ELEMENT,
          content: {
            element_bid: elementBid,
            generated_block_bid: elementBid,
            element_type: 'content',
            content: 'Teaching',
            like_status: 'none',
          },
        });
      };
      await act(async () => {
        await emitContent('original');
        await activeRun?.onMessage({
          type: SSE_OUTPUT_TYPE.TEXT_END,
          is_terminal: true,
          content: '',
        });
      });
      await act(async () => {
        await result.current.onRefresh('original');
      });
      for (const elementBid of ['continued-1', 'continued-2']) {
        const precedingRun = activeRun;
        const runCount = mockGetRunMessage.mock.calls.length;
        await act(async () => {
          await emitContent(elementBid);
          await precedingRun?.onMessage(
            elementBid === 'continued-1'
              ? {
                  type: SSE_OUTPUT_TYPE.TEXT_END,
                  is_terminal: false,
                  content: '',
                }
              : {
                  type: SSE_OUTPUT_TYPE.OUTLINE_ITEM_UPDATE,
                  content: {
                    outline_bid: params.lessonId,
                    status: 'not_started',
                    has_children: false,
                  },
                },
          );
        });
        expect(mockGetRunMessage).toHaveBeenCalledTimes(runCount + 1);
        expect(mockGetRunMessage.mock.calls.at(-1)?.[3]).toMatchObject({
          input: '',
          input_type: SSE_INPUT_TYPE.NORMAL,
        });
        await act(async () => {
          precedingRun?.onError(new Error('Retired source closed'));
          await precedingRun?.onMessage({
            type: SSE_OUTPUT_TYPE.TEXT_END,
            is_terminal: true,
            content: '',
          });
        });
        expect(
          params.trackEvent.mock.calls.filter(
            ([name]) => name === 'teacher_preview_rewind_result',
          ),
        ).toHaveLength(0);
        expect(
          params.trackEvent.mock.calls.filter(
            ([name]) => name === 'teacher_preview_rewind_start',
          ),
        ).toHaveLength(1);
      }
      const stream = activeRun;
      await act(async () => {
        if (outcome === 'success')
          await stream?.onMessage({
            type: SSE_OUTPUT_TYPE.TEXT_END,
            is_terminal: true,
            content: '',
          });
        if (outcome === 'business')
          await stream?.onMessage({
            type: SSE_OUTPUT_TYPE.ERROR,
            content: 'Failure',
          });
        if (outcome === 'transport') stream?.onError(new Error('Failure'));
        if (outcome === 'closed') stream?.source.close();
        if (outcome === 'stop') stopAllActiveLessonStreams();
        if (outcome === 'unmount') unmount();
        if (outcome === 'replacement')
          await result.current.onRefresh('continued-2');
        stream?.onError(new Error('Late failure'));
      });
      expect(
        params.trackEvent.mock.calls.filter(
          ([name]) => name === 'teacher_preview_rewind_result',
        ),
      ).toEqual([
        [
          'teacher_preview_rewind_result',
          {
            shifu_bid: params.shifuBid,
            outline_bid: params.outlineBid,
            learning_mode: 'read',
            operation: 'regenerate',
            result:
              outcome === 'success'
                ? 'success'
                : ['stop', 'unmount', 'replacement'].includes(outcome)
                  ? 'cancelled'
                  : 'failed',
          },
        ],
      ]);
    },
  );

  it('does not continue automatically after a stream error', async () => {
    const params = buildBaseParams();
    const { result } = renderHook(() => useLessonConversation(params), {
      wrapper,
    });
    await waitFor(() => expect(activeRun).toBeDefined());
    const stream = activeRun;
    await act(async () => {
      await stream?.onMessage({
        type: SSE_OUTPUT_TYPE.ELEMENT,
        content: {
          element_bid: 'partial',
          generated_block_bid: 'partial',
          element_type: 'content',
          content: 'Partial teaching',
          like_status: 'none',
        },
      });
    });
    const runCount = mockGetRunMessage.mock.calls.length;
    // The backend ends a failed block with error, a non-terminal done, then
    // the terminal done.
    await act(async () => {
      await stream?.onMessage({
        type: SSE_OUTPUT_TYPE.ERROR,
        content: 'Model unavailable',
      });
      await stream?.onMessage({
        type: SSE_OUTPUT_TYPE.TEXT_END,
        is_terminal: false,
        content: '',
      });
      await stream?.onMessage({
        type: SSE_OUTPUT_TYPE.TEXT_END,
        is_terminal: true,
        content: '',
      });
    });
    expect(mockGetRunMessage).toHaveBeenCalledTimes(runCount);
    expect(result.current.hasRunFailed).toBe(true);
  });

  it('sends listen=false in the run body when listen requests are disabled', async () => {
    const { result } = renderHook(
      () =>
        useLessonConversation({
          ...buildBaseParams(),
          listenRequestEnabled: false,
        }),
      {
        wrapper,
      },
    );

    await waitFor(() => expect(activeRun).toBeDefined());
    await waitFor(() => expect(result.current.isLoading).toBe(false));

    expect(mockGetRunMessage.mock.calls[0]?.[3]).toEqual(
      expect.objectContaining({
        listen: false,
      }),
    );
  });

  it('does not leave the next lesson generating when its history ends in a question', async () => {
    const pendingQuestion = {
      element_bid: 'lesson-2-question',
      generated_block_bid: 'lesson-2-block',
      element_type: 'interaction',
      content: '?[Continue]',
    };
    mockGetLessonStudyRecord
      .mockResolvedValueOnce({ elements: [] })
      .mockResolvedValueOnce({ elements: [pendingQuestion] });
    const params = buildBaseParams();
    const { result, rerender } = renderHook(
      ({ lessonId }) =>
        useLessonConversation({ ...params, lessonId, outlineBid: lessonId }),
      { wrapper, initialProps: { lessonId: 'lesson-1' } },
    );
    await waitFor(() => expect(result.current.isOutputInProgress).toBe(true));
    const previousRun = activeRun!;
    await act(async () => {
      await previousRun.onMessage({
        type: SSE_OUTPUT_TYPE.ELEMENT,
        content: {
          element_bid: 'old-streaming-content',
          generated_block_bid: 'old-streaming-block',
          element_type: 'content',
          content: 'Still teaching',
          like_status: 'none',
        },
      });
    });
    expect(result.current.currentStreamingElementBid).toBe(
      'old-streaming-content',
    );

    rerender({ lessonId: 'lesson-2' });

    await waitFor(() => {
      expect(result.current.items).toEqual(
        expect.arrayContaining([
          expect.objectContaining({ element_bid: 'lesson-2-question' }),
        ]),
      );
    });
    expect(previousRun.source.close).toHaveBeenCalled();
    expect(mockGetRunMessage).toHaveBeenCalledTimes(1);
    expect(result.current.isOutputInProgress).toBe(false);
    expect(result.current.currentStreamingElementBid).toBe('');
    expect(result.current.currentTypewriterElementBid).toBe('');
  });

  it('cannot start teaching from history that arrives after leaving the version', async () => {
    const staleRecord = createDeferred<{ elements: never[] }>();
    mockGetLessonStudyRecord.mockReturnValueOnce(staleRecord.promise);
    const draft = renderHook(
      () => useLessonConversation({ ...buildBaseParams(), previewMode: true }),
      { wrapper },
    );
    await waitFor(() => expect(mockGetLessonStudyRecord).toHaveBeenCalled());
    draft.unmount();
    renderHook(() => useLessonConversation(buildBaseParams()), { wrapper });
    await waitFor(() => expect(mockGetRunMessage).toHaveBeenCalledTimes(1));

    await act(async () => {
      staleRecord.resolve({ elements: [] });
      await staleRecord.promise;
    });

    expect(mockGetRunMessage).toHaveBeenCalledTimes(1);
    expect(mockGetRunMessage.mock.calls[0]?.[2]).toBe(false);
  });

  it('waits for preview ownership before starting generation', async () => {
    globalThis.__chatHookIsCurrentUserCourseOwner__ = null;
    const studyRecord = createDeferred<{
      mdflow: string;
      elements: never[];
      records: never[];
      slides: never[];
    }>();
    mockGetLessonStudyRecord.mockReturnValueOnce(studyRecord.promise);
    const { result, rerender } = renderHook(
      () =>
        useLessonConversation({
          ...buildBaseParams(),
          previewMode: true,
        }),
      { wrapper },
    );

    await act(async () => {});
    expect(mockGetLessonStudyRecord).not.toHaveBeenCalled();
    expect(mockGetRunMessage).not.toHaveBeenCalled();
    await expect(
      result.current.requestAudioForBlock('block-1'),
    ).resolves.toBeNull();
    expect(mockStreamGeneratedBlockAudio).not.toHaveBeenCalled();

    globalThis.__chatHookIsCurrentUserCourseOwner__ = true;
    rerender();

    await waitFor(() => expect(mockGetLessonStudyRecord).toHaveBeenCalled());
    await act(async () => {
      studyRecord.resolve({
        mdflow: '',
        elements: [],
        records: [],
        slides: [],
      });
      await studyRecord.promise;
      await Promise.resolve();
      await Promise.resolve();
    });
    await waitFor(() => expect(activeRun).toBeDefined());
    await waitFor(() => expect(result.current.isLoading).toBe(false));
    expect(mockGetRunMessage.mock.calls[0]?.[4]).toBe('teacher');
  });

  it('does not count a preview generation as a learner run', async () => {
    const params = buildBaseParams();

    const { result } = renderHook(
      () =>
        useLessonConversation({
          ...params,
          previewMode: true,
        }),
      { wrapper },
    );

    await waitFor(() => expect(activeRun).toBeDefined());
    await waitFor(() => expect(result.current.isLoading).toBe(false));

    expect(params.trackEvent).not.toHaveBeenCalledWith(
      'learner_run_start',
      expect.anything(),
    );
    expect(params.trackEvent).not.toHaveBeenCalledWith(
      'learner_lesson_start',
      expect.anything(),
    );
  });

  it('counts a live learner generation with stable identifiers only', async () => {
    const params = buildBaseParams();

    const { result } = renderHook(() => useLessonConversation(params), {
      wrapper,
    });

    await waitFor(() => expect(activeRun).toBeDefined());
    await waitFor(() => expect(result.current.isLoading).toBe(false));

    expect(params.trackEvent).toHaveBeenCalledWith('learner_run_start', {
      shifu_bid: 'shifu-1',
      outline_bid: 'lesson-1',
      learning_mode: 'read',
    });
    expect(params.trackEvent).toHaveBeenCalledWith('learner_lesson_start', {
      shifu_bid: 'shifu-1',
      outline_bid: 'lesson-1',
    });
  });

  it('does not count an existing lesson record as a new lesson start', async () => {
    mockGetLessonStudyRecord.mockResolvedValueOnce({
      mdflow: '',
      elements: [
        {
          element_type: 'content',
          content: 'Existing lesson content',
          generated_block_bid: 'content-1',
          element_bid: 'content-1',
          like_status: 'none',
          user_input: '',
        },
      ],
      slides: [],
      records: [],
    });
    const params = buildBaseParams();

    const { result } = renderHook(() => useLessonConversation(params), {
      wrapper,
    });

    await waitFor(() => expect(result.current.isLoading).toBe(false));

    expect(params.trackEvent).not.toHaveBeenCalledWith(
      'learner_lesson_start',
      expect.anything(),
    );
  });

  it.each([
    { tailType: 'interaction', expectedRuns: 0 },
    { tailType: 'text', expectedRuns: 1 },
  ])(
    'uses the last teaching element ($tailType) when answers end the history',
    async ({ tailType, expectedRuns }) => {
      mockGetLessonStudyRecord.mockResolvedValueOnce({
        mdflow: '',
        elements: [
          {
            element_type: tailType,
            content:
              tailType === 'interaction' ? '?[...Question B]' : 'Lesson text',
            generated_block_bid: 'lesson-block',
            element_bid: 'lesson-element',
            like_status: 'none',
            user_input: '',
          },
          {
            element_type: 'ask',
            content: 'Can you explain?',
            generated_block_bid: 'ask-block',
            element_bid: 'ask-element',
            payload: { anchor_element_bid: 'lesson-element' },
          },
          {
            element_type: 'answer',
            content: 'Here is the explanation.',
            generated_block_bid: 'answer-block',
            element_bid: 'answer-element',
            payload: {
              anchor_element_bid: 'lesson-element',
              ask_element_bid: 'ask-element',
            },
          },
        ],
        slides: [],
        records: [],
      });

      const { result } = renderHook(
        () => useLessonConversation(buildBaseParams()),
        { wrapper },
      );

      await waitFor(() => expect(result.current.isLoading).toBe(false));

      expect(mockGetRunMessage).toHaveBeenCalledTimes(expectedRuns);
      const ask = result.current.items.find(
        item => item.type === ChatContentItemType.ASK,
      );
      expect(ask?.parent_element_bid).toBe('lesson-element');
      expect(ask?.ask_list?.map(item => item.type)).toEqual(['ask', 'answer']);
    },
  );

  it('starts one run when the open lesson is reset', async () => {
    // Measured on a reset before this was fixed: the reset subscription started a run, then the
    // lesson effect closed it as the reset was cleared and started the same run again. Closing
    // it in the browser does not stop the server, so each reset taught and billed a turn twice.
    const courseState = globalThis.__chatHookCourseState__!;
    courseState.resetedLessonId = null;
    const params = buildBaseParams();
    const { result, rerender } = renderHook(
      () => useLessonConversation(params),
      {
        wrapper,
      },
    );
    await waitFor(() => expect(mockGetRunMessage).toHaveBeenCalledTimes(1));
    await waitFor(() => expect(result.current.isLoading).toBe(false));

    // The store's `resetChapter`: the reset lands and the subscription hears it in the same
    // update, then the page renders it.
    courseState.resetedLessonId = 'lesson-1';
    let reloaded: Promise<unknown> | undefined;
    act(() => {
      reloaded = Promise.all(
        [...globalThis.__chatHookCourseListeners__!].map(listener =>
          listener('lesson-1'),
        ),
      );
    });
    rerender();
    await act(async () => {
      await reloaded;
    });
    // Having reloaded the lesson, the subscription clears the reset.
    expect(
      globalThis.__chatHookMockUpdateResetedLessonId__,
    ).toHaveBeenCalledWith(null);
    courseState.resetedLessonId = null;
    rerender();
    await waitFor(() => expect(result.current.isLoading).toBe(false));

    try {
      expect(mockGetRunMessage).toHaveBeenCalledTimes(2);
      const resetRun = mockGetRunMessage.mock.results[1]
        ?.value as MockRunSource;
      expect(resetRun.close).not.toHaveBeenCalled();
    } finally {
      courseState.resetedLessonId = null;
    }
  });

  it('starts one run when a lesson is reset from the catalog while another is open', async () => {
    // Confirming a reset from the catalog also opens that lesson, before the reset has landed.
    // Measured before this was fixed: the opened lesson started a run on the lesson as it was,
    // and the reset's own reload closed it 70ms later and started another.
    const courseState = globalThis.__chatHookCourseState__!;
    courseState.resetedLessonId = null;
    courseState.resettingLessonId = '';
    let params = buildBaseParams();
    const { result, rerender } = renderHook(
      () => useLessonConversation(params),
      {
        wrapper,
      },
    );
    await waitFor(() => expect(mockGetRunMessage).toHaveBeenCalledTimes(1));
    await waitFor(() => expect(result.current.isLoading).toBe(false));

    try {
      // The reset of lesson-2 starts, and the same click opens lesson-2.
      courseState.resettingLessonId = 'lesson-2';
      params = { ...params, lessonId: 'lesson-2', outlineBid: 'lesson-2' };
      rerender();
      await act(async () => {
        await Promise.resolve();
      });
      expect(mockGetRunMessage).toHaveBeenCalledTimes(1);

      // The reset lands: the subscription hears it and reloads the lesson...
      courseState.resetedLessonId = 'lesson-2';
      let reloaded: Promise<unknown> | undefined;
      act(() => {
        reloaded = Promise.all(
          [...globalThis.__chatHookCourseListeners__!].map(listener =>
            listener('lesson-2'),
          ),
        );
      });
      courseState.resettingLessonId = '';
      rerender();
      await act(async () => {
        await reloaded;
      });
      // ...and hands the reset back.
      courseState.resetedLessonId = null;
      rerender();
      await waitFor(() => expect(result.current.isLoading).toBe(false));

      expect(mockGetRunMessage).toHaveBeenCalledTimes(2);
      expect(mockGetRunMessage.mock.calls[1]?.[1]).toBe('lesson-2');
      const resetRun = mockGetRunMessage.mock.results[1]
        ?.value as MockRunSource;
      expect(resetRun.close).not.toHaveBeenCalled();
    } finally {
      courseState.resetedLessonId = null;
      courseState.resettingLessonId = '';
    }
  });

  it('opens a lesson whose reset failed', async () => {
    const courseState = globalThis.__chatHookCourseState__!;
    courseState.resetedLessonId = null;
    courseState.resettingLessonId = '';
    let params = buildBaseParams();
    const { result, rerender } = renderHook(
      () => useLessonConversation(params),
      {
        wrapper,
      },
    );
    await waitFor(() => expect(mockGetRunMessage).toHaveBeenCalledTimes(1));
    await waitFor(() => expect(result.current.isLoading).toBe(false));

    try {
      courseState.resettingLessonId = 'lesson-2';
      params = { ...params, lessonId: 'lesson-2', outlineBid: 'lesson-2' };
      rerender();
      // The reset request fails: `resettingLessonId` clears and nothing lands.
      courseState.resettingLessonId = '';
      rerender();

      await waitFor(() => expect(mockGetRunMessage).toHaveBeenCalledTimes(2));
      expect(mockGetRunMessage.mock.calls[1]?.[1]).toBe('lesson-2');
    } finally {
      courseState.resettingLessonId = '';
    }
  });

  it('leaves the open lesson alone while another lesson is reset', async () => {
    // Review of the reset fix: watching the store's reset fields for any lesson re-ran the open
    // lesson's effect when another one was reset, closing its stream and starting its run again.
    const courseState = globalThis.__chatHookCourseState__!;
    courseState.resetedLessonId = null;
    courseState.resettingLessonId = '';
    const params = buildBaseParams();
    const { result, rerender } = renderHook(
      () => useLessonConversation(params),
      {
        wrapper,
      },
    );
    await waitFor(() => expect(mockGetRunMessage).toHaveBeenCalledTimes(1));
    await waitFor(() => expect(result.current.isLoading).toBe(false));
    const openRun = mockGetRunMessage.mock.results[0]?.value as MockRunSource;

    try {
      // lesson-2 is reset from the catalog and lesson-1 stays open.
      courseState.resettingLessonId = 'lesson-2';
      rerender();
      courseState.resetedLessonId = 'lesson-2';
      await act(async () => {
        await Promise.all(
          [...globalThis.__chatHookCourseListeners__!].map(listener =>
            listener('lesson-2'),
          ),
        );
      });
      courseState.resettingLessonId = '';
      rerender();
      await act(async () => {
        await Promise.resolve();
      });

      expect(mockGetRunMessage).toHaveBeenCalledTimes(1);
      expect(openRun.close).not.toHaveBeenCalled();
    } finally {
      courseState.resetedLessonId = null;
      courseState.resettingLessonId = '';
    }
  });

  it('loads the lesson again when the reload after a reset fails', async () => {
    // Review of the reset fix: marking the reload as done before it succeeded left the lesson
    // blank when its history request failed, with nothing to load it again.
    const courseState = globalThis.__chatHookCourseState__!;
    courseState.resetedLessonId = null;
    courseState.resettingLessonId = '';
    const params = buildBaseParams();
    const { result, rerender } = renderHook(
      () => useLessonConversation(params),
      {
        wrapper,
      },
    );
    await waitFor(() => expect(mockGetRunMessage).toHaveBeenCalledTimes(1));
    await waitFor(() => expect(result.current.isLoading).toBe(false));

    try {
      mockGetLessonStudyRecord.mockRejectedValueOnce(new Error('network'));
      courseState.resetedLessonId = 'lesson-1';
      let reloaded: Promise<unknown> | undefined;
      act(() => {
        reloaded = Promise.all(
          [...globalThis.__chatHookCourseListeners__!].map(listener =>
            listener('lesson-1'),
          ),
        );
      });
      rerender();
      await act(async () => {
        await reloaded;
      });
      expect(mockGetRunMessage).toHaveBeenCalledTimes(1);

      courseState.resetedLessonId = null;
      rerender();

      await waitFor(() => expect(mockGetRunMessage).toHaveBeenCalledTimes(2));
      expect(mockGetLessonStudyRecord).toHaveBeenCalledTimes(3);
    } finally {
      courseState.resetedLessonId = null;
    }
  });

  it('sends listen=true in the run body when listen requests are enabled', async () => {
    const { result } = renderHook(
      () =>
        useLessonConversation({
          ...buildBaseParams(),
          listenRequestEnabled: true,
        }),
      {
        wrapper,
      },
    );

    await waitFor(() => expect(activeRun).toBeDefined());
    await waitFor(() => expect(result.current.isLoading).toBe(false));

    expect(mockGetRunMessage.mock.calls[0]?.[3]).toEqual(
      expect.objectContaining({
        listen: true,
      }),
    );
  });

  it('can force listen=true for generated-block audio backfill while the run body uses listen=false', async () => {
    mockGetLessonStudyRecord.mockResolvedValueOnce({
      mdflow: '',
      elements: [
        {
          element_type: 'content',
          content: 'History content without audio',
          generated_block_bid: 'content-1',
          element_bid: 'content-1',
          like_status: 'none',
          user_input: '',
        },
      ],
      slides: [],
      records: [],
    });
    mockStreamGeneratedBlockAudio.mockReturnValue({
      close: jest.fn(),
    });

    const { result } = renderHook(
      () =>
        useLessonConversation({
          ...buildBaseParams(),
          listenRequestEnabled: false,
        }),
      {
        wrapper,
      },
    );

    await waitFor(() => expect(result.current.isLoading).toBe(false));

    act(() => {
      void result.current.requestAudioForBlock('content-1', { listen: true });
    });

    expect(mockGetRunMessage.mock.calls[0]?.[3]).toEqual(
      expect.objectContaining({
        listen: false,
      }),
    );
    expect(mockStreamGeneratedBlockAudio).toHaveBeenCalledWith(
      expect.objectContaining({
        generated_block_bid: 'content-1',
        listen: true,
      }),
    );
  });

  it('allows preview listen mode to request generated-block audio backfill', async () => {
    mockGetLessonStudyRecord.mockResolvedValueOnce({
      mdflow: '',
      elements: [
        {
          element_type: 'content',
          content: 'Preview history content without audio',
          generated_block_bid: 'preview-content-1',
          element_bid: 'preview-content-1',
          like_status: 'none',
          user_input: '',
        },
      ],
      slides: [],
      records: [],
    });
    mockStreamGeneratedBlockAudio.mockReturnValue({
      close: jest.fn(),
    });

    const { result } = renderHook(
      () =>
        useLessonConversation({
          ...buildBaseParams(),
          previewMode: true,
          listenRequestEnabled: true,
        }),
      {
        wrapper,
      },
    );

    await waitFor(() => expect(result.current.isLoading).toBe(false));

    await act(async () => {
      void result.current.requestAudioForBlock('preview-content-1', {
        listen: true,
      });
      await Promise.resolve();
    });

    expect(mockStreamGeneratedBlockAudio).toHaveBeenCalledWith(
      expect.objectContaining({
        generated_block_bid: 'preview-content-1',
        preview_mode: true,
        listen: true,
      }),
    );
  });

  it('uses generated_block_bid for audio backfill and writes audio to speakable elements by history order', async () => {
    mockGetLessonStudyRecord.mockResolvedValueOnce({
      mdflow: '',
      elements: [
        {
          element_type: 'text',
          content: 'First history content without audio',
          generated_block_bid: 'generated-block-1',
          element_bid: 'element-1',
          element_index: 0,
          like_status: 'none',
          user_input: '',
          is_speakable: true,
          is_renderable: true,
          is_marker: false,
          is_new: false,
        },
        {
          element_type: 'html',
          content: '<section>First visual marker</section>',
          generated_block_bid: 'generated-block-1',
          element_bid: 'visual-1',
          element_index: 1,
          like_status: 'none',
          user_input: '',
          is_speakable: false,
          is_renderable: true,
          is_marker: true,
          is_new: false,
        },
        {
          element_type: 'text',
          content: 'Second history content without audio',
          generated_block_bid: 'generated-block-1',
          element_bid: 'element-2',
          element_index: 2,
          like_status: 'none',
          user_input: '',
          is_speakable: true,
          is_renderable: true,
          is_marker: false,
          is_new: false,
        },
        {
          element_type: 'html',
          content: '<section>Second visual marker</section>',
          generated_block_bid: 'generated-block-1',
          element_bid: 'visual-2',
          element_index: 3,
          like_status: 'none',
          user_input: '',
          is_speakable: false,
          is_renderable: true,
          is_marker: true,
          is_new: false,
        },
        {
          element_type: 'text',
          content: 'Third history content without audio',
          generated_block_bid: 'generated-block-1',
          element_bid: 'element-3',
          element_index: 4,
          like_status: 'none',
          user_input: '',
          is_speakable: true,
          is_renderable: true,
          is_marker: false,
          is_new: false,
        },
      ],
      slides: [],
      records: [],
    });

    let ttsRequest:
      | {
          onMessage: (response: unknown) => void;
        }
      | undefined;
    const close = jest.fn();
    mockStreamGeneratedBlockAudio.mockImplementation(params => {
      ttsRequest = params;
      return {
        close,
      };
    });

    const { result } = renderHook(
      () =>
        useLessonConversation({
          ...buildBaseParams(),
          listenRequestEnabled: false,
        }),
      {
        wrapper,
      },
    );

    await waitFor(() => expect(result.current.isLoading).toBe(false));

    const onStreamSettled = jest.fn();
    let audioPromise: Promise<unknown> | undefined;
    let audioPromiseSettled = false;
    act(() => {
      audioPromise = result.current.requestAudioForBlock('element-1', {
        listen: true,
        onStreamSettled,
      });
      audioPromise?.then(
        () => {
          audioPromiseSettled = true;
        },
        () => {
          audioPromiseSettled = true;
        },
      );
    });

    expect(mockStreamGeneratedBlockAudio).toHaveBeenCalledWith(
      expect.objectContaining({
        generated_block_bid: 'generated-block-1',
        listen: true,
      }),
    );

    await act(async () => {
      ttsRequest?.onMessage({
        type: SSE_OUTPUT_TYPE.AUDIO_SEGMENT,
        content: {
          segment_index: 0,
          audio_data: 'first-streamed-audio',
          duration_ms: 321,
          is_final: false,
          position: 0,
          stream_element_number: 0,
          subtitle_cues: [
            {
              text: '第一段字幕。',
              start_ms: 0,
              end_ms: 321,
              segment_index: 0,
              position: 0,
            },
          ],
        },
      });
    });

    await act(async () => {
      ttsRequest?.onMessage({
        type: SSE_OUTPUT_TYPE.AUDIO_COMPLETE,
        content: {
          audio_url: 'https://example.com/generated-block-1.mp3',
          audio_bid: 'audio-1',
          duration_ms: 321,
          position: 0,
          stream_element_number: 0,
          subtitle_cues: [
            {
              text: '第一段字幕。',
              start_ms: 0,
              end_ms: 321,
              segment_index: 0,
              position: 0,
            },
          ],
        },
      });
      await Promise.resolve();
    });

    expect(
      result.current.items.find(item => item.element_bid === 'element-1')
        ?.audioUrl,
    ).toBe('https://example.com/generated-block-1.mp3');
    expect(audioPromiseSettled).toBe(false);
    expect(close).not.toHaveBeenCalled();
    expect(onStreamSettled).not.toHaveBeenCalled();

    await act(async () => {
      ttsRequest?.onMessage({
        type: SSE_OUTPUT_TYPE.AUDIO_COMPLETE,
        content: {
          audio_url: 'https://example.com/generated-block-1-position-1.mp3',
          audio_bid: 'audio-2',
          duration_ms: 654,
          position: 1,
          subtitle_cues: [
            {
              text: '第二段字幕。',
              start_ms: 0,
              end_ms: 654,
              segment_index: 0,
              position: 1,
            },
          ],
        },
      });
    });

    await act(async () => {
      ttsRequest?.onMessage({
        type: SSE_OUTPUT_TYPE.AUDIO_COMPLETE,
        content: {
          audio_url: 'https://example.com/generated-block-1-position-2.mp3',
          audio_bid: 'audio-3',
          duration_ms: 987,
          position: 2,
          stream_element_number: 99,
          subtitle_cues: [
            {
              text: '第三段字幕。',
              start_ms: 0,
              end_ms: 987,
              segment_index: 0,
              position: 2,
            },
          ],
        },
      });
    });

    const firstElementAudioTracks =
      result.current.items.find(item => item.element_bid === 'element-1')
        ?.audioTracks ?? [];
    expect(firstElementAudioTracks.map(track => track.audioUrl)).toEqual([
      'https://example.com/generated-block-1.mp3',
    ]);
    expect(firstElementAudioTracks[0]?.audioSegments).toEqual([
      expect.objectContaining({
        segmentIndex: 0,
        audioData: 'first-streamed-audio',
        durationMs: 321,
        isFinal: true,
        position: 0,
      }),
    ]);
    expect(firstElementAudioTracks.map(track => track.subtitleCues)).toEqual([
      [
        {
          text: '第一段字幕。',
          start_ms: 0,
          end_ms: 321,
          segment_index: 0,
          position: 0,
        },
      ],
    ]);

    expect(
      result.current.items.find(item => item.element_bid === 'visual-1')
        ?.audioTracks ?? [],
    ).toEqual([]);
    expect(
      result.current.items.find(item => item.element_bid === 'visual-2')
        ?.audioTracks ?? [],
    ).toEqual([]);

    const secondElementAudioTracks =
      result.current.items.find(item => item.element_bid === 'element-2')
        ?.audioTracks ?? [];
    expect(secondElementAudioTracks.map(track => track.audioUrl)).toEqual([
      'https://example.com/generated-block-1-position-1.mp3',
    ]);
    expect(secondElementAudioTracks.map(track => track.subtitleCues)).toEqual([
      [
        {
          text: '第二段字幕。',
          start_ms: 0,
          end_ms: 654,
          segment_index: 0,
          position: 1,
        },
      ],
    ]);

    const thirdElementAudioTracks =
      result.current.items.find(item => item.element_bid === 'element-3')
        ?.audioTracks ?? [];
    expect(thirdElementAudioTracks.map(track => track.audioUrl)).toEqual([
      'https://example.com/generated-block-1-position-2.mp3',
    ]);
    expect(thirdElementAudioTracks.map(track => track.subtitleCues)).toEqual([
      [
        {
          text: '第三段字幕。',
          start_ms: 0,
          end_ms: 987,
          segment_index: 0,
          position: 2,
        },
      ],
    ]);
    expect(close).not.toHaveBeenCalled();

    await act(async () => {
      ttsRequest?.onMessage({
        type: SSE_OUTPUT_TYPE.TEXT_END,
        content: '',
        is_terminal: true,
      });
      await audioPromise;
    });
    expect(audioPromiseSettled).toBe(true);
    expect(close).toHaveBeenCalled();
    expect(onStreamSettled).toHaveBeenCalledTimes(1);
  });

  it('writes listen backfill audio to nested interaction answer feedback', async () => {
    mockGetLessonStudyRecord.mockResolvedValueOnce({
      mdflow: '',
      elements: [
        {
          element_type: 'interaction',
          content: '?[A | B]',
          generated_block_bid: 'interaction-block-1',
          element_bid: 'interaction-1',
          like_status: 'none',
          user_input: '',
          is_renderable: false,
        },
        {
          element_type: 'ask',
          content: 'A',
          generated_block_bid: 'learner-answer-generated-1',
          element_bid: 'learner-answer-1',
          payload: {
            anchor_element_bid: 'interaction-1',
          },
        },
        {
          element_type: 'answer',
          content: '答对了，继续看下一个坑。',
          generated_block_bid: 'feedback-generated-1',
          element_bid: 'feedback-answer-1',
          payload: {
            anchor_element_bid: 'interaction-1',
            ask_element_bid: 'learner-answer-1',
          },
        },
      ],
      slides: [],
      records: [],
    });

    let ttsRequest:
      | {
          onMessage: (response: unknown) => void;
        }
      | undefined;
    mockStreamGeneratedBlockAudio.mockImplementation(params => {
      ttsRequest = params;
      return {
        close: jest.fn(),
      };
    });

    const { result } = renderHook(
      () => useLessonConversation(buildBaseParams()),
      {
        wrapper,
      },
    );

    await waitFor(() => expect(result.current.isLoading).toBe(false));

    act(() => {
      void result.current.requestAudioForBlock('feedback-generated-1', {
        listen: true,
      });
    });

    expect(mockStreamGeneratedBlockAudio).toHaveBeenCalledWith(
      expect.objectContaining({
        generated_block_bid: 'feedback-generated-1',
        listen: true,
      }),
    );

    await act(async () => {
      ttsRequest?.onMessage({
        type: SSE_OUTPUT_TYPE.AUDIO_COMPLETE,
        content: {
          audio_url: 'https://example.com/feedback.mp3',
          audio_bid: 'feedback-audio-1',
          duration_ms: 1234,
        },
      });
    });

    await waitFor(() => {
      const askBlock = result.current.items.find(
        item =>
          item.type === ChatContentItemType.ASK &&
          item.parent_element_bid === 'interaction-1',
      );
      const feedbackMessage = askBlock?.ask_list?.find(
        message => message.element_bid === 'feedback-answer-1',
      );

      expect(feedbackMessage?.audioUrl).toBe(
        'https://example.com/feedback.mp3',
      );
    });
  });

  it('closes non-listen generated-block audio after the first complete event', async () => {
    mockGetLessonStudyRecord.mockResolvedValueOnce({
      mdflow: '',
      elements: [
        {
          element_type: 'text',
          content: 'History content without audio',
          generated_block_bid: 'generated-block-manual-1',
          element_bid: 'element-manual-1',
          like_status: 'none',
          user_input: '',
          is_speakable: true,
          is_renderable: true,
          is_marker: false,
          is_new: false,
        },
      ],
      slides: [],
      records: [],
    });

    let ttsRequest:
      | {
          onMessage: (response: unknown) => void;
        }
      | undefined;
    const close = jest.fn();
    mockStreamGeneratedBlockAudio.mockImplementation(params => {
      ttsRequest = params;
      return {
        close,
      };
    });

    const { result } = renderHook(
      () =>
        useLessonConversation({
          ...buildBaseParams(),
          listenRequestEnabled: false,
        }),
      {
        wrapper,
      },
    );

    await waitFor(() => expect(result.current.isLoading).toBe(false));

    let audioPromise: Promise<unknown> | undefined;
    act(() => {
      audioPromise = result.current.requestAudioForBlock('element-manual-1');
    });

    await act(async () => {
      ttsRequest?.onMessage({
        type: SSE_OUTPUT_TYPE.AUDIO_COMPLETE,
        content: {
          audio_url: 'https://example.com/manual.mp3',
          audio_bid: 'manual-audio-1',
          duration_ms: 123,
          position: 0,
        },
      });
      await audioPromise;
    });

    expect(close).toHaveBeenCalled();
  });

  it('starts the listen-mode backfill idle timeout before the first SSE message', async () => {
    mockGetLessonStudyRecord.mockResolvedValueOnce({
      mdflow: '',
      elements: [
        {
          element_type: 'text',
          content: 'History content without audio',
          generated_block_bid: 'generated-block-idle-1',
          element_bid: 'element-idle-1',
          like_status: 'none',
          user_input: '',
          is_speakable: true,
          is_renderable: true,
          is_marker: false,
          is_new: false,
        },
      ],
      slides: [],
      records: [],
    });

    const close = jest.fn();
    mockStreamGeneratedBlockAudio.mockReturnValue({
      close,
    });

    const { result } = renderHook(
      () =>
        useLessonConversation({
          ...buildBaseParams(),
          listenRequestEnabled: false,
        }),
      {
        wrapper,
      },
    );

    await waitFor(() => expect(result.current.isLoading).toBe(false));

    jest.useFakeTimers();
    try {
      let audioPromise: Promise<unknown> | undefined;
      act(() => {
        audioPromise = result.current.requestAudioForBlock('element-idle-1', {
          listen: true,
        });
      });

      await act(async () => {
        jest.advanceTimersByTime(120000);
        await audioPromise;
      });

      expect(close).toHaveBeenCalled();
    } finally {
      jest.useRealTimers();
    }
  });

  it('closes listen-mode backfill when the result should no longer apply during a segment', async () => {
    mockGetLessonStudyRecord.mockResolvedValueOnce({
      mdflow: '',
      elements: [
        {
          element_type: 'text',
          content: 'History content without audio',
          generated_block_bid: 'generated-block-stale-1',
          element_bid: 'element-stale-1',
          like_status: 'none',
          user_input: '',
          is_speakable: true,
          is_renderable: true,
          is_marker: false,
          is_new: false,
        },
      ],
      slides: [],
      records: [],
    });

    let ttsRequest:
      | {
          onMessage: (response: unknown) => void;
        }
      | undefined;
    const close = jest.fn();
    mockStreamGeneratedBlockAudio.mockImplementation(params => {
      ttsRequest = params;
      return {
        close,
      };
    });

    const { result } = renderHook(
      () =>
        useLessonConversation({
          ...buildBaseParams(),
          listenRequestEnabled: false,
        }),
      {
        wrapper,
      },
    );

    await waitFor(() => expect(result.current.isLoading).toBe(false));

    let shouldApply = true;
    let audioPromise: Promise<unknown> | undefined;
    act(() => {
      audioPromise = result.current.requestAudioForBlock('element-stale-1', {
        listen: true,
        shouldApplyResult: () => shouldApply,
      });
    });

    shouldApply = false;

    await act(async () => {
      ttsRequest?.onMessage({
        type: SSE_OUTPUT_TYPE.AUDIO_SEGMENT,
        content: {
          segment_index: 0,
          audio_data: 'base64-audio',
          duration_ms: 100,
          is_final: false,
          position: 0,
        },
      });
      await audioPromise;
    });

    expect(close).toHaveBeenCalled();
  });

  it('clears track streaming state when generated-block audio backfill errors', async () => {
    mockGetLessonStudyRecord.mockResolvedValueOnce({
      mdflow: '',
      elements: [
        {
          element_type: 'text',
          content: 'History content without audio',
          generated_block_bid: 'generated-block-error-1',
          element_bid: 'element-error-1',
          like_status: 'none',
          user_input: '',
          is_speakable: true,
          is_renderable: true,
          is_marker: false,
          is_new: false,
        },
      ],
      slides: [],
      records: [],
    });

    let ttsRequest:
      | {
          onMessage: (response: unknown) => void;
          onError: () => void;
        }
      | undefined;
    const close = jest.fn();
    mockStreamGeneratedBlockAudio.mockImplementation(params => {
      ttsRequest = params;
      return {
        close,
      };
    });

    const { result } = renderHook(
      () =>
        useLessonConversation({
          ...buildBaseParams(),
          listenRequestEnabled: false,
        }),
      {
        wrapper,
      },
    );

    await waitFor(() => expect(result.current.isLoading).toBe(false));

    let audioPromise: Promise<unknown> | undefined;
    act(() => {
      audioPromise = result.current
        .requestAudioForBlock('element-error-1', { listen: true })
        .catch(error => error);
    });

    await act(async () => {
      ttsRequest?.onMessage({
        type: SSE_OUTPUT_TYPE.AUDIO_SEGMENT,
        content: {
          segment_index: 0,
          audio_data: 'base64-audio',
          duration_ms: 100,
          is_final: false,
          position: 0,
        },
      });
    });

    expect(
      result.current.items.find(item => item.element_bid === 'element-error-1')
        ?.audioTracks?.[0]?.isAudioStreaming,
    ).toBe(true);

    await act(async () => {
      ttsRequest?.onError();
      await audioPromise;
    });

    const erroredItem = result.current.items.find(
      item => item.element_bid === 'element-error-1',
    );
    expect(erroredItem?.isAudioStreaming).toBe(false);
    expect(erroredItem?.audioTracks?.[0]?.isAudioStreaming).toBe(false);
    expect(close).toHaveBeenCalled();
  });

  it('clears generated-block sibling audio streaming state when backfill errors', async () => {
    mockGetLessonStudyRecord.mockResolvedValueOnce({
      mdflow: '',
      elements: [
        {
          element_type: 'text',
          content: 'First history content without audio',
          generated_block_bid: 'generated-block-error-all-1',
          element_bid: 'element-error-all-1',
          element_index: 0,
          like_status: 'none',
          user_input: '',
          is_speakable: true,
          is_renderable: true,
          is_marker: false,
          is_new: false,
        },
        {
          element_type: 'text',
          content: 'Second history content without audio',
          generated_block_bid: 'generated-block-error-all-1',
          element_bid: 'element-error-all-2',
          element_index: 1,
          like_status: 'none',
          user_input: '',
          is_speakable: true,
          is_renderable: true,
          is_marker: false,
          is_new: false,
        },
      ],
      slides: [],
      records: [],
    });

    let ttsRequest:
      | {
          onMessage: (response: unknown) => void;
          onError: () => void;
        }
      | undefined;
    const close = jest.fn();
    mockStreamGeneratedBlockAudio.mockImplementation(params => {
      ttsRequest = params;
      return {
        close,
      };
    });

    const { result } = renderHook(
      () =>
        useLessonConversation({
          ...buildBaseParams(),
          listenRequestEnabled: false,
        }),
      {
        wrapper,
      },
    );

    await waitFor(() => expect(result.current.isLoading).toBe(false));

    let audioPromise: Promise<unknown> | undefined;
    act(() => {
      audioPromise = result.current
        .requestAudioForBlock('element-error-all-1', { listen: true })
        .catch(error => error);
    });

    await act(async () => {
      ttsRequest?.onMessage({
        type: SSE_OUTPUT_TYPE.AUDIO_SEGMENT,
        content: {
          segment_index: 0,
          audio_data: 'second-base64-audio',
          duration_ms: 100,
          is_final: false,
          position: 1,
        },
      });
    });

    expect(
      result.current.items.find(
        item => item.element_bid === 'element-error-all-2',
      )?.audioTracks?.[0]?.isAudioStreaming,
    ).toBe(true);

    await act(async () => {
      ttsRequest?.onError();
      await audioPromise;
    });

    const firstItem = result.current.items.find(
      item => item.element_bid === 'element-error-all-1',
    );
    const secondItem = result.current.items.find(
      item => item.element_bid === 'element-error-all-2',
    );
    expect(firstItem?.isAudioStreaming).toBe(false);
    expect(secondItem?.isAudioStreaming).toBe(false);
    expect(secondItem?.audioTracks?.[0]?.isAudioStreaming).toBe(false);
    expect(close).toHaveBeenCalled();
  });

  it('closes run and generated-block TTS streams on a global stop event', async () => {
    mockGetLessonStudyRecord.mockResolvedValueOnce({
      mdflow: '',
      elements: [
        {
          element_type: 'text',
          content: 'History content without audio',
          generated_block_bid: 'generated-block-stop-1',
          element_bid: 'element-stop-1',
          element_index: 0,
          like_status: 'none',
          user_input: '',
          is_speakable: true,
          is_renderable: true,
          is_marker: false,
          is_new: false,
        },
      ],
      slides: [],
      records: [],
    });

    let ttsRequest:
      | {
          onMessage: (response: unknown) => void;
        }
      | undefined;
    const closeTtsSource = jest.fn();
    mockStreamGeneratedBlockAudio.mockImplementation(params => {
      ttsRequest = params;
      return {
        close: closeTtsSource,
      };
    });

    const { result } = renderHook(
      () => useLessonConversation(buildBaseParams()),
      {
        wrapper,
      },
    );

    await waitFor(() => expect(activeRun).toBeDefined());
    await waitFor(() => expect(result.current.isLoading).toBe(false));

    let audioPromise: Promise<unknown> | undefined;
    act(() => {
      audioPromise = result.current.requestAudioForBlock('element-stop-1', {
        listen: true,
      });
    });

    await waitFor(() => expect(ttsRequest).toBeDefined());

    await act(async () => {
      ttsRequest?.onMessage({
        type: SSE_OUTPUT_TYPE.AUDIO_SEGMENT,
        content: {
          segment_index: 0,
          audio_data: 'base64-audio',
          duration_ms: 100,
          is_final: false,
          position: 0,
        },
      });
    });

    await waitFor(() =>
      expect(
        result.current.items.find(item => item.element_bid === 'element-stop-1')
          ?.audioTracks?.[0]?.isAudioStreaming,
      ).toBe(true),
    );

    await act(async () => {
      stopAllActiveLessonStreams();
      await audioPromise;
    });

    expect(activeRun?.source.close).toHaveBeenCalled();
    expect(closeTtsSource).toHaveBeenCalled();
    expect(result.current.isOutputInProgress).toBe(false);

    const stoppedItem = result.current.items.find(
      item => item.element_bid === 'element-stop-1',
    );
    expect(stoppedItem?.isAudioStreaming).toBe(false);
    expect(stoppedItem?.audioTracks?.[0]?.isAudioStreaming).toBe(false);
  });

  it('resolves cancelled and de-duplicated audio requests as undefined rather than a failure', async () => {
    mockGetLessonStudyRecord.mockResolvedValueOnce({
      mdflow: '',
      elements: [
        {
          element_type: 'text',
          content: 'History content without audio',
          generated_block_bid: 'generated-block-skip-1',
          element_bid: 'element-skip-1',
          element_index: 0,
          like_status: 'none',
          user_input: '',
          is_speakable: true,
          is_renderable: true,
          is_marker: false,
          is_new: false,
        },
      ],
      slides: [],
      records: [],
    });

    const closeTtsSource = jest.fn();
    mockStreamGeneratedBlockAudio.mockImplementation(() => ({
      close: closeTtsSource,
    }));

    const { result } = renderHook(
      () => useLessonConversation(buildBaseParams()),
      {
        wrapper,
      },
    );

    await waitFor(() => expect(result.current.isLoading).toBe(false));

    let firstRequest: Promise<unknown> | undefined;
    act(() => {
      firstRequest = result.current.requestAudioForBlock('element-skip-1', {
        listen: true,
      });
    });

    await waitFor(() =>
      expect(mockStreamGeneratedBlockAudio).toHaveBeenCalled(),
    );

    // A second request while the first stream is still in flight is de-duplicated.
    // That is not a failure, so it must stay retryable.
    let duplicateRequest: Promise<unknown> | undefined;
    act(() => {
      duplicateRequest = result.current.requestAudioForBlock('element-skip-1', {
        listen: true,
      });
    });
    await expect(duplicateRequest).resolves.toBeUndefined();

    // Answering an interaction tears down every in-flight TTS stream. The
    // cancelled request must not be reported as a synthesis failure, otherwise
    // the block is blacklisted and its narration is silenced for good.
    await act(async () => {
      stopAllActiveLessonStreams();
      await firstRequest;
    });
    await expect(firstRequest).resolves.toBeUndefined();
  });

  it('keeps an active read run open when presentation mode changes', async () => {
    const { result, rerender } = renderHook(
      ({ isListenMode }) =>
        useLessonConversation({
          ...buildBaseParams(),
          isListenMode,
        }),
      {
        wrapper,
        initialProps: {
          isListenMode: false,
        },
      },
    );

    await waitFor(() => expect(activeRun).toBeDefined());
    await waitFor(() => expect(result.current.isOutputInProgress).toBe(true));
    const initialRunCount = mockGetRunMessage.mock.calls.length;
    const activeRunSource = activeRun?.source;

    await act(async () => {
      await activeRun?.onMessage({
        generated_block_bid: 'streaming-content-1',
        type: SSE_OUTPUT_TYPE.ELEMENT,
        content: {
          element_bid: 'streaming-content-1',
          generated_block_bid: 'streaming-content-1',
          element_type: 'text',
          content: 'Read mode text',
          is_final: false,
        },
      });
    });

    expect(
      result.current.items.find(
        item => item.element_bid === 'streaming-content-1',
      )?.content,
    ).toContain('Read mode text');

    rerender({ isListenMode: true });

    expect(activeRunSource?.close).not.toHaveBeenCalled();
    expect(result.current.isOutputInProgress).toBe(true);
    expect(mockGetRunMessage).toHaveBeenCalledTimes(initialRunCount);

    await act(async () => {
      await activeRun?.onMessage({
        generated_block_bid: 'streaming-content-1',
        type: SSE_OUTPUT_TYPE.ELEMENT,
        content: {
          element_bid: 'streaming-content-1',
          generated_block_bid: 'streaming-content-1',
          element_type: 'text',
          content: 'Read mode text while listening',
          is_final: false,
        },
      });
    });

    rerender({ isListenMode: false });
    expect(activeRunSource?.close).not.toHaveBeenCalled();
    expect(mockGetRunMessage).toHaveBeenCalledTimes(initialRunCount);
    expect(
      result.current.items.find(
        item => item.element_bid === 'streaming-content-1',
      )?.content,
    ).toContain('while listening');
  });

  it('clears loading after a control-only stream closes', async () => {
    const { result } = renderHook(
      () => useLessonConversation(buildBaseParams()),
      {
        wrapper,
      },
    );

    await waitFor(() => expect(activeRun).toBeDefined());
    await waitFor(() => expect(result.current.isOutputInProgress).toBe(true));
    await waitFor(() =>
      expect(
        result.current.items.some(
          item => item.generated_block_bid === 'loading',
        ),
      ).toBe(true),
    );

    act(() => {
      if (!activeRun) {
        throw new Error('Expected active run source');
      }
      activeRun.source.readyState = 1;
      activeRun?.source.emit('readystatechange');
    });

    await waitFor(() => expect(result.current.isOutputInProgress).toBe(true));

    await act(async () => {
      await activeRun?.onMessage({
        generated_block_bid: '',
        type: SSE_OUTPUT_TYPE.VARIABLE_UPDATE,
        content: {
          variable_name: 'sys_user_nickname',
          variable_value: 'Tester',
        },
      });
    });

    expect(globalThis.__chatHookMockUpdateUserInfo__).toHaveBeenCalledWith({
      name: 'Tester',
    });

    act(() => {
      if (!activeRun) {
        throw new Error('Expected active run source');
      }
      activeRun.source.readyState = 2;
      activeRun.source.emit('readystatechange');
    });

    await waitFor(() =>
      expect(
        result.current.items.some(
          item => item.generated_block_bid === 'loading',
        ),
      ).toBe(false),
    );
    expect(result.current.isOutputInProgress).toBe(false);
  });

  it('keeps lesson feedback popup pending until prompting is allowed', async () => {
    const { result, rerender } = renderHook(
      ({ shouldPromptLessonFeedback }) =>
        useLessonConversation({
          ...buildBaseParams(),
          shouldPromptLessonFeedback,
        }),
      {
        wrapper,
        initialProps: {
          shouldPromptLessonFeedback: false,
        },
      },
    );

    await waitFor(() => expect(activeRun).toBeDefined());

    await act(async () => {
      await activeRun?.onMessage({
        generated_block_bid: 'feedback-1',
        type: SSE_OUTPUT_TYPE.ELEMENT,
        content: {
          element_bid: 'feedback-1',
          generated_block_bid: 'feedback-1',
          element_type: 'interaction',
          content: '%{{sys_lesson_feedback_score}}1|2|3|4|5|...comment',
        },
      });
    });

    expect(result.current.lessonFeedbackPopup.open).toBe(false);

    rerender({ shouldPromptLessonFeedback: true });

    await waitFor(() =>
      expect(result.current.lessonFeedbackPopup.open).toBe(true),
    );
    expect(result.current.lessonFeedbackPopup.elementBid).toBe('feedback-1');
  });

  it('hides lesson feedback popup when prompting becomes disallowed', async () => {
    const { result, rerender } = renderHook(
      ({ shouldPromptLessonFeedback }) =>
        useLessonConversation({
          ...buildBaseParams(),
          shouldPromptLessonFeedback,
        }),
      {
        wrapper,
        initialProps: {
          shouldPromptLessonFeedback: true,
        },
      },
    );

    await waitFor(() => expect(activeRun).toBeDefined());

    await act(async () => {
      await activeRun?.onMessage({
        generated_block_bid: 'feedback-1',
        type: SSE_OUTPUT_TYPE.ELEMENT,
        content: {
          element_bid: 'feedback-1',
          generated_block_bid: 'feedback-1',
          element_type: 'interaction',
          content: '%{{sys_lesson_feedback_score}}1|2|3|4|5|...comment',
        },
      });
    });

    await waitFor(() =>
      expect(result.current.lessonFeedbackPopup.open).toBe(true),
    );

    rerender({ shouldPromptLessonFeedback: false });

    expect(result.current.lessonFeedbackPopup.open).toBe(false);
    expect(result.current.lessonFeedbackPopup.elementBid).toBe('feedback-1');
  });

  it('closes lesson feedback popup when switching lessons', async () => {
    const { result, rerender } = renderHook(
      ({ outlineBid }) =>
        useLessonConversation({
          ...buildBaseParams(),
          outlineBid,
          lessonId: outlineBid,
          shouldPromptLessonFeedback: true,
        }),
      {
        wrapper,
        initialProps: {
          outlineBid: 'lesson-1',
        },
      },
    );

    await waitFor(() => expect(activeRun).toBeDefined());

    await act(async () => {
      await activeRun?.onMessage({
        generated_block_bid: 'feedback-1',
        type: SSE_OUTPUT_TYPE.ELEMENT,
        content: {
          element_bid: 'feedback-1',
          generated_block_bid: 'feedback-1',
          element_type: 'interaction',
          content: '%{{sys_lesson_feedback_score}}1|2|3|4|5|...comment',
        },
      });
    });

    await waitFor(() =>
      expect(result.current.lessonFeedbackPopup.open).toBe(true),
    );

    rerender({ outlineBid: 'lesson-2' });

    expect(result.current.lessonFeedbackPopup.open).toBe(false);
    expect(result.current.lessonFeedbackPopup.elementBid).toBe('');
  });

  it('closes lesson feedback popup when switching learning modes before prompting is allowed again', async () => {
    const { result, rerender } = renderHook(
      ({ isListenMode, shouldPromptLessonFeedback }) =>
        useLessonConversation({
          ...buildBaseParams(),
          isListenMode,
          shouldPromptLessonFeedback,
        }),
      {
        wrapper,
        initialProps: {
          isListenMode: false,
          shouldPromptLessonFeedback: true,
        },
      },
    );

    await waitFor(() => expect(activeRun).toBeDefined());

    await act(async () => {
      await activeRun?.onMessage({
        generated_block_bid: 'feedback-1',
        type: SSE_OUTPUT_TYPE.ELEMENT,
        content: {
          element_bid: 'feedback-1',
          generated_block_bid: 'feedback-1',
          element_type: 'interaction',
          content: '%{{sys_lesson_feedback_score}}1|2|3|4|5|...comment',
        },
      });
    });

    await waitFor(() =>
      expect(result.current.lessonFeedbackPopup.open).toBe(true),
    );

    rerender({ isListenMode: true, shouldPromptLessonFeedback: false });

    expect(result.current.lessonFeedbackPopup.open).toBe(false);
    expect(result.current.lessonFeedbackPopup.elementBid).toBe('feedback-1');
  });

  it('reopens pending lesson feedback after switching modes once prompting is allowed again', async () => {
    const { result, rerender } = renderHook(
      ({ isListenMode, shouldPromptLessonFeedback }) =>
        useLessonConversation({
          ...buildBaseParams(),
          isListenMode,
          shouldPromptLessonFeedback,
        }),
      {
        wrapper,
        initialProps: {
          isListenMode: true,
          shouldPromptLessonFeedback: true,
        },
      },
    );

    await waitFor(() => expect(activeRun).toBeDefined());

    await act(async () => {
      await activeRun?.onMessage({
        generated_block_bid: 'feedback-1',
        type: SSE_OUTPUT_TYPE.ELEMENT,
        content: {
          element_bid: 'feedback-1',
          generated_block_bid: 'feedback-1',
          element_type: 'interaction',
          content: '%{{sys_lesson_feedback_score}}1|2|3|4|5|...comment',
        },
      });
    });

    await waitFor(() =>
      expect(result.current.lessonFeedbackPopup.open).toBe(true),
    );

    rerender({
      isListenMode: false,
      shouldPromptLessonFeedback: false,
    });

    expect(result.current.lessonFeedbackPopup.open).toBe(false);
    expect(result.current.lessonFeedbackPopup.elementBid).toBe('feedback-1');

    rerender({
      isListenMode: false,
      shouldPromptLessonFeedback: true,
    });

    await waitFor(() =>
      expect(result.current.lessonFeedbackPopup.open).toBe(true),
    );
  });

  it('pushes an error item and shows a destructive toast after the run stream idle timeout', async () => {
    jest.useFakeTimers();

    const { result } = renderHook(
      () =>
        useLessonConversation({
          ...buildBaseParams(),
          isListenMode: true,
        }),
      {
        wrapper,
      },
    );

    await waitFor(() => expect(activeRun).toBeDefined());

    act(() => {
      jest.advanceTimersByTime(15000);
    });

    await waitFor(() =>
      expect(
        result.current.items.some(
          item => item.type === ChatContentItemType.ERROR,
        ),
      ).toBe(true),
    );

    const timeoutErrorItem = result.current.items.find(
      item => item.type === ChatContentItemType.ERROR,
    );

    expect(timeoutErrorItem?.content).toBe('module.chat.streamTimeoutRetry');
    expect(toast).toHaveBeenCalledWith({
      'data-failure-category': 'unavailable',
      title: 'module.chat.streamTimeoutRetry',
      variant: 'destructive',
    });
    expect(result.current.hasRunFailed).toBe(true);
    expect(activeRun?.source.close).toHaveBeenCalled();

    jest.useRealTimers();
  });

  it('shows a deduped friendly toast for technical AI service stream errors', async () => {
    renderHook(
      () =>
        useLessonConversation({
          ...buildBaseParams(),
          isListenMode: false,
        }),
      {
        wrapper,
      },
    );

    await waitFor(() => expect(activeRun).toBeDefined());

    await act(async () => {
      await activeRun?.onMessage({
        type: SSE_OUTPUT_TYPE.ERROR,
        content: '模型 deepseek 调用失败：provider unavailable',
      });
    });

    expect(toast).not.toHaveBeenCalledWith(
      expect.objectContaining({
        title: expect.stringContaining('deepseek'),
      }),
    );
    expect(toastOnce).toHaveBeenCalledWith(
      expect.objectContaining({
        dedupeKey: 'ai-service-unavailable',
        title: 'module.chat.contentGenerationUnavailable',
        variant: 'destructive',
      }),
    );
  });

  it('does not duplicate the global credit toast for preview fallback errors', async () => {
    const { result } = renderHook(
      () =>
        useLessonConversation({
          ...buildBaseParams(),
          previewMode: true,
        }),
      {
        wrapper,
      },
    );

    await waitFor(() => expect(activeRun).toBeDefined());

    act(() => {
      activeRun?.onError({
        detail: {
          code: 7101,
          message: '模型 deepseek 调用失败：provider unavailable',
        },
      });
    });

    expect(toast).not.toHaveBeenCalledWith(
      expect.objectContaining({
        title: expect.stringContaining('deepseek'),
      }),
    );
    expect(toastOnce).not.toHaveBeenCalled();
    expect(
      result.current.items.find(
        item => item.type === ChatContentItemType.ERROR,
      ),
    ).toMatchObject({
      business_code: 7101,
      content: 'module.billing.creditInsufficient.teacher',
    });
  });

  it('uses the collaborator notice for a non-owner preview', async () => {
    globalThis.__chatHookIsCurrentUserCourseOwner__ = false;
    const { result } = renderHook(
      () =>
        useLessonConversation({
          ...buildBaseParams(),
          previewMode: true,
        }),
      {
        wrapper,
      },
    );

    await waitFor(() => expect(activeRun).toBeDefined());
    expect(mockGetRunMessage.mock.calls.at(-1)?.[4]).toBe(
      'teacher-collaborator',
    );

    await act(async () => {
      await activeRun?.onMessage({
        type: SSE_OUTPUT_TYPE.ERROR,
        content: { code: 7101, message: 'server message' },
      });
    });

    expect(toastOnce).toHaveBeenCalledWith(
      expect.objectContaining({
        dedupeKey: 'credit-insufficient:teacher-collaborator:7101',
        title: 'module.billing.creditInsufficient.teacherCollaborator',
        duration: 0,
        action: undefined,
      }),
    );
    expect(
      result.current.items.find(
        item => item.type === ChatContentItemType.ERROR,
      ),
    ).toMatchObject({
      business_code: 7101,
      content: 'module.billing.creditInsufficient.teacherCollaborator',
    });
  });

  it('uses the longer run stream idle timeout on mobile', async () => {
    jest.useFakeTimers();

    const { result } = renderHook(
      () =>
        useLessonConversation({
          ...buildBaseParams(),
          isListenMode: true,
        }),
      {
        wrapper: mobileWrapper,
      },
    );

    await waitFor(() => expect(activeRun).toBeDefined());

    act(() => {
      jest.advanceTimersByTime(15000);
    });

    expect(
      result.current.items.some(
        item => item.type === ChatContentItemType.ERROR,
      ),
    ).toBe(false);
    expect(activeRun?.source.close).not.toHaveBeenCalled();

    act(() => {
      jest.advanceTimersByTime(45000);
    });

    await waitFor(() =>
      expect(
        result.current.items.some(
          item => item.type === ChatContentItemType.ERROR,
        ),
      ).toBe(true),
    );

    expect(activeRun?.source.close).toHaveBeenCalled();

    jest.useRealTimers();
  });

  it('does not auto-open lesson feedback popup for an already rated lesson', async () => {
    mockGetLessonStudyRecord.mockResolvedValueOnce({
      mdflow: '',
      elements: [
        {
          block_type: 'content',
          content: 'Lesson done',
          generated_block_bid: 'content-1',
          element_bid: 'content-1',
          like_status: 'none',
          user_input: '',
        },
        {
          block_type: 'interaction',
          content: '%{{sys_lesson_feedback_score}}1|2|3|4|5|...comment',
          generated_block_bid: 'feedback-1',
          element_bid: 'feedback-1',
          user_input: JSON.stringify({
            score: 4,
            comment: 'Helpful',
          }),
        },
      ],
      slides: [],
      records: [],
    });

    const { result } = renderHook(
      () =>
        useLessonConversation({
          ...buildBaseParams(),
          shouldPromptLessonFeedback: true,
        }),
      { wrapper },
    );

    await waitFor(() => expect(result.current.isLoading).toBe(false));

    expect(result.current.lessonFeedbackPopup.open).toBe(false);
    expect(
      result.current.items.some(
        item => item.generated_block_bid === 'feedback-1',
      ),
    ).toBe(true);
  });

  it('maps history ask/answer elements into ask block messages', async () => {
    mockGetLessonStudyRecord.mockResolvedValueOnce({
      mdflow: '',
      elements: [
        {
          element_type: 'content',
          content: 'course content',
          generated_block_bid: 'content-1',
          element_bid: 'content-1',
          like_status: 'none',
          user_input: '',
        },
        {
          element_type: 'ask',
          content: '111',
          generated_block_bid: 'ask-block-1',
          element_bid: 'ask-element-1',
          payload: {
            anchor_element_bid: 'content-1',
          },
        },
        {
          element_type: 'ask',
          content: '1111',
          generated_block_bid: 'ask-block-1',
          element_bid: 'ask-element-1',
          payload: {
            anchor_element_bid: 'content-1',
          },
        },
        {
          element_type: 'answer',
          content: 'hello',
          generated_block_bid: 'answer-block-1',
          element_bid: 'answer-element-1',
          payload: {
            anchor_element_bid: 'content-1',
            ask_element_bid: 'ask-element-1',
          },
        },
        {
          element_type: 'answer',
          content: 'hello world',
          generated_block_bid: 'answer-block-1',
          element_bid: 'answer-element-1',
          payload: {
            anchor_element_bid: 'content-1',
            ask_element_bid: 'ask-element-1',
          },
        },
      ],
      slides: [],
      records: [],
    });

    const { result } = renderHook(
      () => useLessonConversation(buildBaseParams()),
      {
        wrapper,
      },
    );

    await waitFor(() => expect(result.current.isLoading).toBe(false));

    const askBlock = result.current.items.find(
      item =>
        item.type === ChatContentItemType.ASK &&
        item.parent_element_bid === 'content-1',
    );
    expect(askBlock).toBeDefined();
    expect(askBlock?.ask_list).toHaveLength(2);
    expect(askBlock?.ask_list?.[0]?.type).toBe('ask');
    expect(askBlock?.ask_list?.[0]?.content).toBe('1111');
    expect(askBlock?.ask_list?.[1]?.type).toBe('answer');
    expect(askBlock?.ask_list?.[1]?.content).toBe('hello world');

    expect(
      result.current.items.some(item => item.element_bid === 'ask-element-1'),
    ).toBe(false);
    expect(
      result.current.items.some(
        item => item.element_bid === 'answer-element-1',
      ),
    ).toBe(false);
  });

  it('keeps ask block collapsed by default on mobile when history ask/answer exists', async () => {
    mockGetLessonStudyRecord.mockResolvedValueOnce({
      mdflow: '',
      elements: [
        {
          element_type: 'content',
          content: 'course content',
          generated_block_bid: 'content-1',
          element_bid: 'content-1',
          like_status: 'none',
          user_input: '',
        },
        {
          element_type: 'ask',
          content: 'question',
          generated_block_bid: 'ask-block-1',
          element_bid: 'ask-element-1',
          payload: {
            anchor_element_bid: 'content-1',
          },
        },
        {
          element_type: 'answer',
          content: 'answer',
          generated_block_bid: 'answer-block-1',
          element_bid: 'answer-element-1',
          payload: {
            anchor_element_bid: 'content-1',
            ask_element_bid: 'ask-element-1',
          },
        },
      ],
      slides: [],
      records: [],
    });

    const { result } = renderHook(
      () => useLessonConversation(buildBaseParams()),
      {
        wrapper: mobileWrapper,
      },
    );

    await waitFor(() => expect(result.current.isLoading).toBe(false));

    const askBlock = result.current.items.find(
      item =>
        item.type === ChatContentItemType.ASK &&
        item.parent_element_bid === 'content-1',
    );
    expect(askBlock).toBeDefined();
    expect(askBlock?.isAskExpanded).toBe(false);
  });

  it('keeps canonical history content free of mobile Ask markup after mode switches', async () => {
    mockGetLessonStudyRecord.mockResolvedValueOnce({
      mdflow: '',
      elements: [
        {
          element_type: 'content',
          content: 'History lesson summary',
          generated_block_bid: 'content-1',
          element_bid: 'content-1',
          like_status: 'none',
          user_input: '',
        },
      ],
      slides: [],
      records: [],
    });

    const { result, rerender } = renderHook(
      ({ isListenMode }) =>
        useLessonConversation({
          ...buildBaseParams(),
          isListenMode,
        }),
      {
        wrapper: mobileWrapper,
        initialProps: {
          isListenMode: true,
        },
      },
    );

    await waitFor(() => expect(result.current.isLoading).toBe(false));

    expect(
      result.current.items.find(item => item.element_bid === 'content-1')
        ?.content,
    ).not.toContain('<custom-button-after-content>');

    rerender({ isListenMode: false });

    expect(
      result.current.items.find(item => item.element_bid === 'content-1')
        ?.content,
    ).not.toContain('<custom-button-after-content>');
  });

  it.each(['history', 'stream'])(
    'preserves interaction controls and question metadata through %s hydration and mode switches',
    async source => {
      const interaction = {
        element_type: 'interaction',
        element_bid: 'native-question',
        generated_block_bid: 'native-question-turn',
        content: '?[A | B]',
        payload: { interaction_question: 'Q?' },
      };
      if (source === 'history') {
        mockGetLessonStudyRecord.mockResolvedValueOnce({
          elements: [interaction],
          records: [],
          slides: [],
        });
      }
      const { result, rerender } = renderHook(
        ({ isListenMode }) =>
          useLessonConversation({ ...buildBaseParams(), isListenMode }),
        { wrapper, initialProps: { isListenMode: false } },
      );
      await waitFor(() => expect(result.current.isLoading).toBe(false));
      if (source === 'stream') {
        await waitFor(() => expect(activeRun).toBeDefined());
        await act(async () => {
          await activeRun?.onMessage({
            type: SSE_OUTPUT_TYPE.ELEMENT,
            content: interaction,
          });
        });
      }

      const expectPreservedQuestion = () => {
        expect(
          result.current.items.find(
            item => item.element_bid === 'native-question',
          ),
        ).toMatchObject({
          content: '?[A | B]',
          payload: { interaction_question: 'Q?' },
        });
      };
      expectPreservedQuestion();
      rerender({ isListenMode: true });
      expectPreservedQuestion();
      rerender({ isListenMode: false });
      expectPreservedQuestion();
    },
  );

  it('does not inherit history state when run stream updates an existing history element', async () => {
    mockGetLessonStudyRecord.mockResolvedValueOnce({
      mdflow: '',
      elements: [
        {
          element_type: 'text',
          content: 'History lesson summary',
          generated_block_bid: 'content-1',
          element_bid: 'content-1',
          like_status: 'none',
          user_input: '',
        },
      ],
      slides: [],
      records: [],
    });

    const { result } = renderHook(
      () => useLessonConversation(buildBaseParams()),
      {
        wrapper,
      },
    );

    await waitFor(() => expect(result.current.isLoading).toBe(false));
    expect(
      result.current.items.find(item => item.element_bid === 'content-1')
        ?.isHistory,
    ).toBe(true);
    expect(
      result.current.items.find(item => item.element_bid === 'content-1')
        ?.shouldUseTypewriter,
    ).toBe(false);

    await waitFor(() => expect(activeRun).toBeDefined());

    await act(async () => {
      await activeRun?.onMessage({
        generated_block_bid: 'content-1',
        type: SSE_OUTPUT_TYPE.ELEMENT,
        content: {
          element_type: 'text',
          content: 'Updated lesson summary',
          generated_block_bid: 'content-1',
          element_bid: 'content-1',
          like_status: 'none',
          user_input: '',
        },
      });
    });

    expect(
      result.current.items.find(item => item.element_bid === 'content-1')
        ?.isHistory,
    ).toBeUndefined();
    expect(
      result.current.items.find(item => item.element_bid === 'content-1')
        ?.shouldUseTypewriter,
    ).toBe(false);
  });

  it('finalizes previous mobile content when a new element arrives', async () => {
    const { result } = renderHook(
      () => useLessonConversation(buildBaseParams()),
      {
        wrapper: mobileWrapper,
      },
    );

    await waitFor(() => expect(activeRun).toBeDefined());

    await act(async () => {
      await activeRun?.onMessage({
        generated_block_bid: 'content-html-1',
        type: SSE_OUTPUT_TYPE.ELEMENT,
        content: {
          element_bid: 'content-html-1',
          generated_block_bid: 'content-html-1',
          element_type: 'html',
          content: '<p>HTML block</p>',
          like_status: 'none',
        },
      });
    });

    expect(
      result.current.items.find(item => item.element_bid === 'content-html-1')
        ?.content,
    ).not.toContain('<custom-button-after-content>');

    await act(async () => {
      await activeRun?.onMessage({
        generated_block_bid: 'content-text-2',
        type: SSE_OUTPUT_TYPE.ELEMENT,
        content: {
          element_bid: 'content-text-2',
          generated_block_bid: 'content-text-2',
          element_type: 'text',
          content: 'Text block',
          like_status: 'none',
        },
      });
    });

    expect(
      result.current.items.find(item => item.element_bid === 'content-html-1')
        ?.content,
    ).not.toContain('<custom-button-after-content>');
    expect(
      result.current.items.find(
        item =>
          item.type === ChatContentItemType.LIKE_STATUS &&
          item.parent_element_bid === 'content-html-1',
      ),
    ).toBeDefined();
    expect(
      result.current.items.find(item => item.element_bid === 'content-text-2')
        ?.content,
    ).not.toContain('<custom-button-after-content>');
  });

  it('marks streamed elements audio-backfill-ready only after the persisted ready event', async () => {
    const { result } = renderHook(
      () => useLessonConversation(buildBaseParams()),
      {
        wrapper,
      },
    );

    await waitFor(() => expect(activeRun).toBeDefined());

    await act(async () => {
      await activeRun?.onMessage({
        generated_block_bid: 'generated-block-ready-1',
        type: SSE_OUTPUT_TYPE.ELEMENT,
        content: {
          element_bid: 'element-ready-1',
          generated_block_bid: 'generated-block-ready-1',
          element_type: 'text',
          content: 'Persisted later',
          is_speakable: true,
          like_status: 'none',
        },
      });
    });

    expect(
      result.current.items.find(item => item.element_bid === 'element-ready-1')
        ?.isAudioBackfillReady,
    ).toBeFalsy();

    await act(async () => {
      await activeRun?.onMessage({
        generated_block_bid: 'generated-block-ready-1',
        type: SSE_OUTPUT_TYPE.AUDIO_BACKFILL_READY,
        content: {
          generated_block_bid: 'generated-block-ready-1',
          element_bids: ['element-ready-1'],
        },
      });
    });

    expect(
      result.current.items.find(item => item.element_bid === 'element-ready-1')
        ?.isAudioBackfillReady,
    ).toBe(true);
  });

  it('keeps multiple final elements from the same generated block distinct', async () => {
    const { result } = renderHook(
      () => useLessonConversation(buildBaseParams()),
      {
        wrapper,
      },
    );

    await waitFor(() => expect(activeRun).toBeDefined());

    await act(async () => {
      await activeRun?.onMessage({
        generated_block_bid: 'generated-multi-1',
        type: SSE_OUTPUT_TYPE.ELEMENT,
        content: {
          element_bid: 'streaming-multi-1',
          generated_block_bid: 'generated-multi-1',
          element_type: 'text',
          content: '',
          is_renderable: false,
          is_speakable: false,
          is_new: true,
          like_status: 'none',
        },
      });
      await activeRun?.onMessage({
        generated_block_bid: 'generated-multi-1',
        type: SSE_OUTPUT_TYPE.ELEMENT,
        content: {
          element_bid: 'visual-final-1',
          generated_block_bid: 'generated-multi-1',
          element_type: 'image',
          content: '',
          payload: {
            previous_visuals: [
              {
                visual_type: 'image',
                content: '![figure](https://example.com/figure.png)',
              },
            ],
          },
          is_renderable: true,
          is_speakable: false,
          is_new: true,
          like_status: 'none',
        },
      });
      await activeRun?.onMessage({
        generated_block_bid: 'generated-multi-1',
        type: SSE_OUTPUT_TYPE.ELEMENT,
        content: {
          element_bid: 'text-final-1',
          generated_block_bid: 'generated-multi-1',
          element_type: 'text',
          content: 'Final explanation after the image',
          is_renderable: false,
          is_speakable: true,
          is_new: true,
          like_status: 'none',
        },
      });
    });

    const visualItem = result.current.items.find(
      item => item.element_bid === 'visual-final-1',
    );
    const textItem = result.current.items.find(
      item => item.element_bid === 'text-final-1',
    );

    expect(visualItem?.content).toBe(
      '![figure](https://example.com/figure.png)',
    );
    expect(textItem?.content).toBe('Final explanation after the image');
  });

  it('hydrates history visual elements from payload previous visuals', async () => {
    mockGetLessonStudyRecord.mockResolvedValueOnce({
      mdflow: '',
      elements: [
        {
          element_type: 'image',
          content: '',
          generated_block_bid: 'history-generated-visual-1',
          element_bid: 'history-visual-1',
          is_renderable: true,
          is_speakable: false,
          is_new: true,
          like_status: 'none',
          user_input: '',
          payload: {
            previous_visuals: [
              {
                visual_type: 'image',
                content: '![history](https://example.com/history.png)',
              },
            ],
          },
        },
      ],
      slides: [],
      records: [],
    });

    const { result } = renderHook(
      () => useLessonConversation(buildBaseParams()),
      {
        wrapper,
      },
    );

    await waitFor(() => expect(result.current.isLoading).toBe(false));

    expect(
      result.current.items.find(item => item.element_bid === 'history-visual-1')
        ?.content,
    ).toBe('![history](https://example.com/history.png)');
  });

  it('keeps canonical stream content raw after text end for the current element', async () => {
    const { result } = renderHook(
      () => useLessonConversation(buildBaseParams()),
      {
        wrapper: mobileWrapper,
      },
    );

    await waitFor(() => expect(activeRun).toBeDefined());

    await act(async () => {
      await activeRun?.onMessage({
        generated_block_bid: 'content-text-1',
        type: SSE_OUTPUT_TYPE.ELEMENT,
        content: {
          element_bid: 'content-text-1',
          generated_block_bid: 'content-text-1',
          element_type: 'text',
          content: 'First line',
          like_status: 'none',
        },
      });
    });

    expect(
      result.current.items.find(item => item.element_bid === 'content-text-1')
        ?.content,
    ).not.toContain('<custom-button-after-content>');

    await act(async () => {
      await activeRun?.onMessage({
        generated_block_bid: 'content-text-1',
        type: SSE_OUTPUT_TYPE.TEXT_END,
        content: '',
        is_terminal: false,
      });
    });

    expect(
      result.current.items.find(item => item.element_bid === 'content-text-1')
        ?.content,
    ).not.toContain('<custom-button-after-content>');
    expect(
      result.current.items.find(item => item.element_bid === 'content-text-1')
        ?.isHistory,
    ).toBeUndefined();
    expect(
      result.current.items.find(
        item =>
          item.type === ChatContentItemType.LIKE_STATUS &&
          item.parent_element_bid === 'content-text-1',
      ),
    ).toBeDefined();
  });

  it('marks finalized listen mode elements for history-like read mode rendering during streaming', async () => {
    const { result } = renderHook(
      ({ isListenMode }) =>
        useLessonConversation({
          ...buildBaseParams(),
          isListenMode,
        }),
      {
        wrapper,
        initialProps: {
          isListenMode: true,
        },
      },
    );

    await waitFor(() => expect(activeRun).toBeDefined());

    await act(async () => {
      await activeRun?.onMessage({
        generated_block_bid: 'content-text-1',
        type: SSE_OUTPUT_TYPE.ELEMENT,
        content: {
          element_bid: 'content-text-1',
          generated_block_bid: 'content-text-1',
          element_type: 'text',
          content: 'First line',
          like_status: 'none',
        },
      });
    });

    await act(async () => {
      await activeRun?.onMessage({
        generated_block_bid: 'content-text-1',
        type: SSE_OUTPUT_TYPE.TEXT_END,
        content: '',
        is_terminal: false,
      });
    });

    const finalizedItem = result.current.items.find(
      item => item.element_bid === 'content-text-1',
    );

    expect(finalizedItem?.isHistory).toBeUndefined();
    expect(finalizedItem?.shouldRenderAsHistoryInReadMode).toBe(true);
  });

  it('does not keep using stale listen mode when a streamed element is finalized after switching back to read mode', async () => {
    const { result, rerender } = renderHook(
      ({ isListenMode }) =>
        useLessonConversation({
          ...buildBaseParams(),
          isListenMode,
        }),
      {
        wrapper,
        initialProps: {
          isListenMode: true,
        },
      },
    );

    await waitFor(() => expect(activeRun).toBeDefined());

    await act(async () => {
      await activeRun?.onMessage({
        generated_block_bid: 'content-text-1',
        type: SSE_OUTPUT_TYPE.ELEMENT,
        content: {
          element_bid: 'content-text-1',
          generated_block_bid: 'content-text-1',
          element_type: 'text',
          content: 'First line',
          like_status: 'none',
        },
      });
    });

    rerender({ isListenMode: false });

    await act(async () => {
      await activeRun?.onMessage({
        generated_block_bid: 'content-text-2',
        type: SSE_OUTPUT_TYPE.ELEMENT,
        content: {
          element_bid: 'content-text-2',
          generated_block_bid: 'content-text-2',
          element_type: 'text',
          content: 'Second line',
          like_status: 'none',
        },
      });
    });

    const firstItem = result.current.items.find(
      item => item.element_bid === 'content-text-1',
    );

    expect(firstItem?.is_final).toBe(true);
    expect(firstItem?.shouldRenderAsHistoryInReadMode).toBe(false);
  });

  it('keeps canonical finalized content raw after receiving more stream text', async () => {
    const { result } = renderHook(
      () => useLessonConversation(buildBaseParams()),
      {
        wrapper: mobileWrapper,
      },
    );

    await waitFor(() => expect(activeRun).toBeDefined());

    await act(async () => {
      await activeRun?.onMessage({
        generated_block_bid: 'content-text-1',
        type: SSE_OUTPUT_TYPE.ELEMENT,
        content: {
          element_bid: 'content-text-1',
          generated_block_bid: 'content-text-1',
          element_type: 'text',
          content: 'First line',
          like_status: 'none',
        },
      });
      await activeRun?.onMessage({
        generated_block_bid: 'content-text-1',
        type: SSE_OUTPUT_TYPE.TEXT_END,
        content: '',
        is_terminal: false,
      });
    });

    expect(
      result.current.items.find(item => item.element_bid === 'content-text-1')
        ?.content,
    ).not.toContain('<custom-button-after-content>');

    await act(async () => {
      await activeRun?.onMessage({
        generated_block_bid: 'content-text-1',
        type: SSE_OUTPUT_TYPE.ELEMENT,
        content: {
          element_bid: 'content-text-1',
          generated_block_bid: 'content-text-1',
          element_type: 'text',
          content: 'First line and second line',
          like_status: 'none',
          is_final: false,
        },
      });
    });

    const content = result.current.items.find(
      item => item.element_bid === 'content-text-1',
    )?.content;

    expect(content).toBe('First line and second line');
    expect(content).not.toContain('<custom-button-after-content>');
  });

  it('keeps previously streamed text when a resumed run sends a cumulative content snapshot', async () => {
    const { result } = renderHook(
      () => useLessonConversation(buildBaseParams()),
      {
        wrapper: mobileWrapper,
      },
    );

    await waitFor(() => expect(activeRun).toBeDefined());

    await act(async () => {
      await activeRun?.onMessage({
        generated_block_bid: 'content-text-1',
        type: SSE_OUTPUT_TYPE.ELEMENT,
        content: {
          element_bid: 'content-text-1',
          generated_block_bid: 'content-text-1',
          element_type: 'text',
          content: 'First line',
          like_status: 'none',
        },
      });
      await activeRun?.onMessage({
        generated_block_bid: 'content-text-1',
        type: SSE_OUTPUT_TYPE.TEXT_END,
        content: '',
        is_terminal: false,
      });
    });

    expect(
      result.current.items.find(item => item.element_bid === 'content-text-1')
        ?.content,
    ).not.toContain('<custom-button-after-content>');

    await act(async () => {
      await activeRun?.onMessage({
        generated_block_bid: 'content-text-1',
        type: SSE_OUTPUT_TYPE.ELEMENT,
        content: {
          element_bid: 'content-text-1',
          generated_block_bid: 'content-text-1',
          element_type: 'text',
          content: 'First line and second line',
          like_status: 'none',
        },
      });
    });

    const content = result.current.items.find(
      item => item.element_bid === 'content-text-1',
    )?.content;

    expect(content).toContain('First line and second line');
    expect(content).not.toContain('<custom-button-after-content>');
  });

  it('keeps canonical finalized content raw after receiving another element update', async () => {
    const { result } = renderHook(
      () => useLessonConversation(buildBaseParams()),
      {
        wrapper: mobileWrapper,
      },
    );

    await waitFor(() => expect(activeRun).toBeDefined());

    await act(async () => {
      await activeRun?.onMessage({
        generated_block_bid: 'content-html-1',
        type: SSE_OUTPUT_TYPE.ELEMENT,
        content: {
          element_bid: 'content-html-1',
          generated_block_bid: 'content-html-1',
          element_type: 'html',
          content: '<p>HTML block</p>',
          like_status: 'none',
        },
      });
      await activeRun?.onMessage({
        generated_block_bid: 'content-html-1',
        type: SSE_OUTPUT_TYPE.TEXT_END,
        content: '',
        is_terminal: false,
      });
    });

    expect(
      result.current.items.find(item => item.element_bid === 'content-html-1')
        ?.content,
    ).not.toContain('<custom-button-after-content>');

    await act(async () => {
      await activeRun?.onMessage({
        generated_block_bid: 'content-html-1',
        type: SSE_OUTPUT_TYPE.ELEMENT,
        content: {
          element_bid: 'content-html-1',
          generated_block_bid: 'content-html-1',
          element_type: 'html',
          content: '<p>Updated HTML block</p>',
          like_status: 'none',
        },
      });
    });

    expect(
      result.current.items.find(item => item.element_bid === 'content-html-1')
        ?.content,
    ).not.toContain('<custom-button-after-content>');
    expect(
      result.current.items.find(item => item.element_bid === 'content-html-1')
        ?.is_final,
    ).toBe(true);
  });

  it('keeps a finalized element final when a later element snapshot still reports false', async () => {
    const { result } = renderHook(
      () => useLessonConversation(buildBaseParams()),
      {
        wrapper,
      },
    );

    await waitFor(() => expect(activeRun).toBeDefined());

    await act(async () => {
      await activeRun?.onMessage({
        generated_block_bid: 'content-text-1',
        type: SSE_OUTPUT_TYPE.ELEMENT,
        content: {
          element_bid: 'content-text-1',
          generated_block_bid: 'content-text-1',
          element_type: 'text',
          content: 'First text',
          like_status: 'none',
          is_final: false,
        },
      });
      await activeRun?.onMessage({
        generated_block_bid: 'content-text-2',
        type: SSE_OUTPUT_TYPE.ELEMENT,
        content: {
          element_bid: 'content-text-2',
          generated_block_bid: 'content-text-2',
          element_type: 'text',
          content: 'Second text',
          like_status: 'none',
          is_final: false,
        },
      });
    });

    expect(
      result.current.items.find(item => item.element_bid === 'content-text-1')
        ?.is_final,
    ).toBe(true);

    await act(async () => {
      await activeRun?.onMessage({
        generated_block_bid: 'content-text-1',
        type: SSE_OUTPUT_TYPE.ELEMENT,
        content: {
          element_bid: 'content-text-1',
          generated_block_bid: 'content-text-1',
          element_type: 'text',
          content: 'First text updated',
          like_status: 'none',
          is_final: false,
        },
      });
    });

    expect(
      result.current.items.find(item => item.element_bid === 'content-text-1')
        ?.is_final,
    ).toBe(true);
  });

  it('places history ask block right after its anchor element across multiple content elements', async () => {
    mockGetLessonStudyRecord.mockResolvedValueOnce({
      mdflow: '',
      elements: [
        {
          element_type: 'content',
          content: 'content-1',
          generated_block_bid: 'content-1',
          element_bid: 'content-1',
          like_status: 'none',
          user_input: '',
        },
        {
          element_type: 'content',
          content: 'content-2',
          generated_block_bid: 'content-2',
          element_bid: 'content-2',
          like_status: 'none',
          user_input: '',
        },
        {
          element_type: 'ask',
          content: 'question',
          generated_block_bid: 'ask-block-1',
          element_bid: 'ask-element-1',
          payload: {
            anchor_element_bid: 'content-1',
          },
        },
        {
          element_type: 'answer',
          content: 'answer',
          generated_block_bid: 'answer-block-1',
          element_bid: 'answer-element-1',
          payload: {
            anchor_element_bid: 'content-1',
            ask_element_bid: 'ask-element-1',
          },
        },
      ],
      slides: [],
      records: [],
    });

    const { result } = renderHook(
      () => useLessonConversation(buildBaseParams()),
      {
        wrapper,
      },
    );

    await waitFor(() => expect(result.current.isLoading).toBe(false));

    const askBlockIndex = result.current.items.findIndex(
      item =>
        item.type === ChatContentItemType.ASK &&
        item.parent_element_bid === 'content-1',
    );
    const contentOneIndex = result.current.items.findIndex(
      item => item.element_bid === 'content-1',
    );
    const contentTwoIndex = result.current.items.findIndex(
      item => item.element_bid === 'content-2',
    );

    expect(askBlockIndex).toBeGreaterThan(contentOneIndex);
    expect(askBlockIndex).toBeLessThan(contentTwoIndex);
  });

  it('inserts only one ask block and keeps it under like status', async () => {
    const { result } = renderHook(
      () => useLessonConversation(buildBaseParams()),
      {
        wrapper,
      },
    );

    await waitFor(() => expect(activeRun).toBeDefined());

    await act(async () => {
      await activeRun?.onMessage({
        generated_block_bid: 'content-1',
        type: SSE_OUTPUT_TYPE.ELEMENT,
        content: {
          element_bid: 'content-1',
          generated_block_bid: 'content-1',
          element_type: 'content',
          content: 'Hello',
          like_status: 'none',
        },
      });
      await activeRun?.onMessage({
        generated_block_bid: 'content-1',
        type: SSE_OUTPUT_TYPE.TEXT_END,
        content: '',
        is_terminal: false,
      });
    });

    await act(async () => {
      await activeRun?.onMessage({
        generated_block_bid: 'content-1',
        type: SSE_OUTPUT_TYPE.TEXT_END,
        content: '',
      });
    });

    act(() => {
      result.current.toggleAskExpanded('content-1');
    });

    const askItems = result.current.items.filter(
      item =>
        item.type === ChatContentItemType.ASK &&
        item.parent_element_bid === 'content-1',
    );
    const likeStatusIndex = result.current.items.findIndex(
      item =>
        item.type === ChatContentItemType.LIKE_STATUS &&
        item.parent_element_bid === 'content-1',
    );
    const askIndex = result.current.items.findIndex(
      item =>
        item.type === ChatContentItemType.ASK &&
        item.parent_element_bid === 'content-1',
    );

    expect(askItems).toHaveLength(1);
    expect(likeStatusIndex).toBeGreaterThan(-1);
    expect(askIndex).toBe(likeStatusIndex + 1);
  });

  it('continues the lesson stream after a non-terminal done event', async () => {
    renderHook(() => useLessonConversation(buildBaseParams()), {
      wrapper,
    });

    await waitFor(() => expect(activeRun).toBeDefined());
    const initialRunCount = mockGetRunMessage.mock.calls.length;

    await act(async () => {
      await activeRun?.onMessage({
        generated_block_bid: 'content-1',
        type: SSE_OUTPUT_TYPE.ELEMENT,
        content: {
          element_bid: 'content-1',
          generated_block_bid: 'content-1',
          element_type: 'content',
          content: 'Hello',
          like_status: 'none',
        },
      });
      await activeRun?.onMessage({
        generated_block_bid: 'content-1',
        type: SSE_OUTPUT_TYPE.TEXT_END,
        content: '',
        is_terminal: false,
      });
    });

    await waitFor(() =>
      expect(mockGetRunMessage).toHaveBeenCalledTimes(initialRunCount + 1),
    );
  });

  it('stops auto-continuation after the current lesson reports completed', async () => {
    const params = buildBaseParams();
    const { result } = renderHook(() => useLessonConversation(params), {
      wrapper,
    });

    await waitFor(() => expect(activeRun).toBeDefined());
    await waitFor(() => expect(result.current.isOutputInProgress).toBe(true));
    const initialRunCount = mockGetRunMessage.mock.calls.length;

    await act(async () => {
      await activeRun?.onMessage({
        generated_block_bid: 'content-1',
        type: SSE_OUTPUT_TYPE.ELEMENT,
        content: {
          element_bid: 'content-1',
          generated_block_bid: 'content-1',
          element_type: 'content',
          content: 'Hello',
          like_status: 'none',
        },
      });
      await activeRun?.onMessage({
        type: SSE_OUTPUT_TYPE.OUTLINE_ITEM_UPDATE,
        content: {
          outline_bid: 'lesson-1',
          title: 'Lesson 1',
          status: 'completed',
          has_children: false,
        },
      });
      await activeRun?.onMessage({
        generated_block_bid: 'content-1',
        type: SSE_OUTPUT_TYPE.TEXT_END,
        content: '',
        is_terminal: true,
      });
      activeRun?.onError(new Error('source closed after terminal event'));
    });

    expect(params.lessonUpdate).toHaveBeenCalledWith({
      id: 'lesson-1',
      name: 'Lesson 1',
      status: 'completed',
      status_value: 'completed',
    });
    expect(mockGetRunMessage).toHaveBeenCalledTimes(initialRunCount);
    await waitFor(() => expect(result.current.isOutputInProgress).toBe(false));
    expect(result.current.hasRunFailed).toBe(false);
    expect(activeRun?.source.close).toHaveBeenCalled();
  });

  it.each([true, false])(
    'keeps the next lesson control after completion (draft=%s)',
    async previewMode => {
      const { result } = renderHook(
        () => useLessonConversation({ ...buildBaseParams(), previewMode }),
        {
          wrapper,
        },
      );

      await waitFor(() => expect(activeRun).toBeDefined());

      await act(async () => {
        await activeRun?.onMessage({
          type: SSE_OUTPUT_TYPE.OUTLINE_ITEM_UPDATE,
          content: {
            outline_bid: 'lesson-1',
            title: 'Lesson 1',
            status: 'completed',
            has_children: false,
          },
        });
        await activeRun?.onMessage({
          generated_block_bid: 'interaction-after-complete',
          type: SSE_OUTPUT_TYPE.ELEMENT,
          content: {
            element_bid: 'interaction-after-complete',
            generated_block_bid: 'interaction-after-complete',
            element_type: 'interaction',
            content: '?[下一节//_sys_next_chapter]',
            is_marker: true,
            is_new: true,
            is_renderable: false,
            is_speakable: false,
            user_input: '',
            like_status: 'none',
          },
        });
      });

      await waitFor(() =>
        expect(
          result.current.items.find(
            item => item.element_bid === 'interaction-after-complete',
          ),
        ).toEqual(
          expect.objectContaining({
            element_bid: 'interaction-after-complete',
            type: ChatContentItemType.INTERACTION,
            content: '?[下一节//_sys_next_chapter]',
          }),
        ),
      );
    },
  );

  it('marks the active run failed when the connection drops before a new completion update', async () => {
    const { result } = renderHook(
      () => useLessonConversation(buildBaseParams()),
      {
        wrapper,
      },
    );

    await waitFor(() => expect(activeRun).toBeDefined());

    await act(async () => {
      activeRun?.onError(new Error('connection dropped'));
    });

    await waitFor(() => expect(result.current.hasRunFailed).toBe(true));
    expect(result.current.isOutputInProgress).toBe(false);
  });

  it('clears a previous run failure when a retry starts and succeeds', async () => {
    const { result } = renderHook(
      () => useLessonConversation(buildBaseParams()),
      {
        wrapper,
      },
    );

    await waitFor(() => expect(activeRun).toBeDefined());
    await act(async () => {
      await activeRun?.onMessage({
        generated_block_bid: 'content-1',
        type: SSE_OUTPUT_TYPE.ELEMENT,
        content: {
          element_bid: 'content-1',
          generated_block_bid: 'content-1',
          element_type: 'content',
          content: 'partial content',
          like_status: 'none',
        },
      });
      activeRun?.onError(new Error('connection dropped'));
    });

    await waitFor(() => expect(result.current.hasRunFailed).toBe(true));
    const failedRun = activeRun;
    const initialRunCount = mockGetRunMessage.mock.calls.length;

    await act(async () => {
      await result.current.onRefresh('content-1');
    });

    await waitFor(() =>
      expect(mockGetRunMessage).toHaveBeenCalledTimes(initialRunCount + 1),
    );
    expect(activeRun).not.toBe(failedRun);
    expect(result.current.hasRunFailed).toBe(false);
    expect(result.current.isOutputInProgress).toBe(true);

    await act(async () => {
      await activeRun?.onMessage({
        generated_block_bid: 'content-1',
        type: SSE_OUTPUT_TYPE.TEXT_END,
        content: '',
        is_terminal: true,
      });
    });

    await waitFor(() => expect(result.current.isOutputInProgress).toBe(false));
    expect(result.current.hasRunFailed).toBe(false);
  });

  it('clears a stale local streaming guard before retrying the original run', async () => {
    const { result } = renderHook(
      () => useLessonConversation(buildBaseParams()),
      {
        wrapper,
      },
    );

    await waitFor(() => expect(activeRun).toBeDefined());
    const staleRun = activeRun;
    const initialRunCount = mockGetRunMessage.mock.calls.length;

    await act(async () => {
      await staleRun?.onMessage({
        generated_block_bid: 'content-1',
        type: SSE_OUTPUT_TYPE.ELEMENT,
        content: {
          element_bid: 'content-1',
          generated_block_bid: 'content-1',
          element_type: 'content',
          content: 'partial content',
          like_status: 'none',
        },
      });
    });

    mockCheckIsRunning.mockResolvedValueOnce({
      is_running: false,
      running_time: 0,
    });

    await act(async () => {
      await result.current.onRefresh('content-1');
    });

    await waitFor(() =>
      expect(mockGetRunMessage).toHaveBeenCalledTimes(initialRunCount + 1),
    );
    expect(staleRun?.source.close).toHaveBeenCalled();
    expect(activeRun).not.toBe(staleRun);
    expect(toast).not.toHaveBeenCalledWith({
      title: 'module.chat.outputInProgress',
    });
    expect(result.current.hasRunFailed).toBe(false);
    expect(result.current.isOutputInProgress).toBe(true);
  });

  it('keeps the current stream guard when run status cannot be confirmed', async () => {
    const params = buildBaseParams();
    const { result } = renderHook(() => useLessonConversation(params), {
      wrapper,
    });

    await waitFor(() => expect(activeRun).toBeDefined());
    const staleRun = activeRun;
    const initialRunCount = mockGetRunMessage.mock.calls.length;

    await act(async () => {
      await staleRun?.onMessage({
        generated_block_bid: 'content-1',
        type: SSE_OUTPUT_TYPE.ELEMENT,
        content: {
          element_bid: 'content-1',
          generated_block_bid: 'content-1',
          element_type: 'content',
          content: 'partial content',
          like_status: 'none',
        },
      });
    });

    mockCheckIsRunning.mockRejectedValueOnce(new Error('network down'));

    await act(async () => {
      await result.current.onRefresh('content-1');
    });

    expect(mockGetRunMessage).toHaveBeenCalledTimes(initialRunCount);
    expect(staleRun?.source.close).not.toHaveBeenCalled();
    expect(activeRun).toBe(staleRun);
    expect(params.showOutputInProgressToast).toHaveBeenCalledTimes(1);
    expect(result.current.isOutputInProgress).toBe(true);
  });

  it('does not treat the latest interaction as regenerate when helper rows are trailing', async () => {
    mockGetLessonStudyRecord.mockResolvedValueOnce({
      mdflow: '',
      elements: [
        {
          block_type: 'content',
          element_type: 'content',
          content: 'intro',
          generated_block_bid: 'content-1',
          element_bid: 'content-1',
          like_status: 'none',
          user_input: '',
        },
        {
          block_type: 'interaction',
          element_type: 'interaction',
          content: '?[%{{knowledge_level}} 完全不了解 | 略知一二 | 比较熟悉]',
          generated_block_bid: 'interaction-1',
          element_bid: 'interaction-1',
          like_status: 'none',
          user_input: '',
        },
      ],
      slides: [],
      records: [],
    });

    const { result } = renderHook(
      () => useLessonConversation(buildBaseParams()),
      {
        wrapper,
      },
    );

    await waitFor(() => expect(result.current.isLoading).toBe(false));
    expect(result.current.items[result.current.items.length - 1]?.type).toBe(
      ChatContentItemType.LIKE_STATUS,
    );

    const runCallCountBeforeSend = mockGetRunMessage.mock.calls.length;

    act(() => {
      result.current.onSend(
        {
          variableName: 'knowledge_level',
          selectedValues: ['比较熟悉'],
        },
        'interaction-1',
      );
    });

    await waitFor(() =>
      expect(mockGetRunMessage).toHaveBeenCalledTimes(
        runCallCountBeforeSend + 1,
      ),
    );
    expect(result.current.reGenerateConfirm.open).toBe(false);
  });

  const siblingQuestions = ['place', 'day', 'time'].map(key => ({
    block_type: 'interaction',
    element_type: 'interaction',
    content: `?[{{${key}}} ...${key}]`,
    generated_block_bid: 'planning-turn',
    element_bid: key,
    like_status: 'none',
    user_input: '',
  }));

  it('protects the first sibling through its status check and first event', async () => {
    mockGetLessonStudyRecord.mockResolvedValueOnce({
      elements: siblingQuestions,
    });
    const status = createDeferred<{ is_running: boolean }>();
    mockCheckIsRunning.mockReturnValueOnce(status.promise);
    const params = buildBaseParams();
    const { result } = renderHook(() => useLessonConversation(params), {
      wrapper,
    });
    await waitFor(() => expect(result.current.isLoading).toBe(false));
    const send = (key: string) =>
      result.current.onSend({ variableName: key, inputText: key }, key);

    await act(async () => {
      send('day');
      send('place');
    });
    expect(mockGetRunMessage).not.toHaveBeenCalled();
    await act(async () => status.resolve({ is_running: false }));
    const first = activeRun;
    expect(first).toBeDefined();
    await act(async () => send('place'));
    expect(mockCheckIsRunning).toHaveBeenCalledTimes(1);
    expect(first?.source.close).not.toHaveBeenCalled();
    expect(params.showOutputInProgressToast).toHaveBeenCalledTimes(2);
    await act(async () => {
      await first?.onMessage({
        type: SSE_OUTPUT_TYPE.TEXT_END,
        is_terminal: true,
      });
      send('place');
    });
    expect(
      mockGetRunMessage.mock.calls.map(call => call[3].answer_element_bid),
    ).toEqual(['day', 'place']);
  });

  it('releases a stalled status check without sending the old answer or cancelling the retry', async () => {
    mockGetLessonStudyRecord.mockResolvedValueOnce({
      elements: siblingQuestions,
    });
    const stalled = createDeferred<{ is_running: boolean }>();
    const retry = createDeferred<{ is_running: boolean }>();
    mockCheckIsRunning
      .mockReturnValueOnce(stalled.promise)
      .mockReturnValueOnce(retry.promise);
    const params = buildBaseParams();
    const { result } = renderHook(() => useLessonConversation(params), {
      wrapper,
    });
    await waitFor(() => expect(result.current.isLoading).toBe(false));
    const send = (key: string) => {
      result.current.onSend({ variableName: key, inputText: key }, key);
    };
    jest.useFakeTimers();
    try {
      await act(async () => {
        send('day');
        jest.advanceTimersByTime(15000);
      });
      expect(mockGetRunMessage).not.toHaveBeenCalled();
      await act(async () => send('place'));
      expect(mockCheckIsRunning).toHaveBeenCalledTimes(2);
      expect(mockCheckIsRunning.mock.calls[0][2].aborted).toBe(true);
      expect(toast).toHaveBeenCalledWith(
        expect.objectContaining({ title: 'module.chat.requestFailed' }),
      );
      await act(async () => stalled.resolve({ is_running: false }));
      await act(async () => send('day'));
      expect(mockCheckIsRunning).toHaveBeenCalledTimes(2);
      expect(mockGetRunMessage).not.toHaveBeenCalled();
      await act(async () => retry.resolve({ is_running: false }));
      expect(mockGetRunMessage).toHaveBeenCalledTimes(1);
      expect(mockGetRunMessage.mock.calls[0][3].answer_element_bid).toBe(
        'place',
      );
    } finally {
      jest.useRealTimers();
    }
  });

  it('cancels the pending sibling check when leaving the lesson', async () => {
    mockGetLessonStudyRecord.mockResolvedValueOnce({
      elements: siblingQuestions,
    });
    const stalled = createDeferred<{ is_running: boolean }>();
    mockCheckIsRunning.mockReturnValueOnce(stalled.promise);
    const params = buildBaseParams();
    const { result, unmount } = renderHook(
      () => useLessonConversation(params),
      { wrapper },
    );
    await waitFor(() => expect(result.current.isLoading).toBe(false));
    await act(async () => {
      result.current.onSend(
        { variableName: 'day', inputText: 'Monday' },
        'day',
      );
    });
    unmount();
    await act(async () => stalled.resolve({ is_running: false }));
    expect(mockCheckIsRunning.mock.calls[0][2]?.aborted).toBe(true);
    expect(mockGetRunMessage).not.toHaveBeenCalled();
    expect(toast).not.toHaveBeenCalled();
    expect(params.showOutputInProgressToast).not.toHaveBeenCalled();
  });

  describe('interrupted first sibling answer', () => {
    const savedDay = JSON.stringify({
      inputText: 'Monday',
      selectedValues: [],
      buttonText: '',
    });
    const savedHistory = {
      elements: siblingQuestions.map(item =>
        item.element_bid === 'day'
          ? {
              ...item,
              user_input: undefined,
              payload: { user_input: savedDay },
            }
          : item,
      ),
    };

    const submitDay = async () => {
      mockGetLessonStudyRecord.mockResolvedValue({
        elements: siblingQuestions,
      });
      const params = buildBaseParams();
      const { result } = renderHook(() => useLessonConversation(params), {
        wrapper,
      });
      await waitFor(() => expect(result.current.isLoading).toBe(false));
      const send = (key: string, inputText: string) =>
        act(async () => {
          result.current.onSend({ variableName: key, inputText }, key);
        });
      const questions = () =>
        result.current.items.filter(
          item => item.type === ChatContentItemType.INTERACTION,
        );
      await send('day', 'Monday');
      expect(mockGetRunMessage.mock.calls.at(-1)?.[3]).toMatchObject({
        answer_element_bid: 'day',
        input: { day: ['Monday'] },
      });
      expect(questions()[1].user_input).toBe('');
      return { result, questions, send };
    };

    it.each(['closed', 'transport', 'timeout'])(
      'restores a saved answer without submitting it again (%s)',
      async outcome => {
        if (outcome === 'timeout') jest.useFakeTimers();
        const { result, questions, send } = await submitDay();
        const reads = mockGetLessonStudyRecord.mock.calls.length;
        mockGetLessonStudyRecord.mockResolvedValue(savedHistory);
        try {
          await act(async () => {
            if (outcome === 'timeout') jest.advanceTimersByTime(15000);
            else if (outcome === 'closed') activeRun?.source.close();
            else activeRun?.onError(new Error('connection dropped'));
          });
        } finally {
          if (outcome === 'timeout') jest.useRealTimers();
        }
        expect(questions()).toMatchObject([
          { element_bid: 'place', user_input: '' },
          { element_bid: 'day', user_input: savedDay },
          { element_bid: 'time', user_input: '' },
        ]);
        expect(mockGetLessonStudyRecord).toHaveBeenCalledTimes(reads + 1);
        expect(result.current.isOutputInProgress).toBe(false);
        if (outcome !== 'timeout') expect(toast).not.toHaveBeenCalled();
        await send('day', 'Monday');
        expect(mockGetRunMessage).toHaveBeenCalledTimes(1);
        expect(result.current.reGenerateConfirm.open).toBe(false);
        await send('day', 'Tuesday');
        expect(result.current.reGenerateConfirm.open).toBe(true);
        await act(async () => {
          result.current.reGenerateConfirm.onConfirm();
        });
        expect(mockGetRunMessage).toHaveBeenCalledTimes(2);
        const edit = mockGetRunMessage.mock.calls.at(-1)?.[3];
        expect(edit).toMatchObject({
          reload_element_bid: 'day',
          reload_generated_block_bid: 'planning-turn',
          input: { day: ['Tuesday'] },
        });
        expect(edit.answer_element_bid).toBeUndefined();
      },
    );

    it.each(['transport', 'error', 'unavailable'])(
      'keeps an unsaved question open after a different answer succeeds (%s)',
      async outcome => {
        const { result, questions, send } = await submitDay();
        await act(async () => {
          if (outcome === 'unavailable') {
            mockGetLessonStudyRecord
              .mockResolvedValueOnce({ elements: [] })
              .mockResolvedValueOnce({ elements: [] });
          }
          if (outcome !== 'error') {
            activeRun?.onError(new Error('connection dropped'));
          } else {
            await activeRun?.onMessage({
              type: SSE_OUTPUT_TYPE.ERROR,
              content: 'failed',
            });
          }
        });
        expect(questions()[1]).toMatchObject({
          element_bid: 'day',
          user_input: '',
        });
        if (outcome === 'transport') {
          expect(result.current.hasRunFailed).toBe(true);
          expect(toast).toHaveBeenCalledWith(
            expect.objectContaining({
              title: 'module.chat.requestFailed',
            }),
          );
        }
        expect(result.current.isOutputInProgress).toBe(false);
        await send('place', 'Library');
        expect(mockGetRunMessage.mock.calls.at(-1)?.[3]).toMatchObject({
          answer_element_bid: 'place',
          input: { place: ['Library'] },
        });
        await act(async () => {
          await activeRun?.onMessage({
            type: SSE_OUTPUT_TYPE.TEXT_END,
            is_terminal: true,
            content: '',
          });
        });
        expect(questions()).toMatchObject([
          { element_bid: 'place', user_input: 'Library' },
          { element_bid: 'day', user_input: '' },
          { element_bid: 'time', user_input: '' },
        ]);
        await send('day', 'Monday');
        expect(result.current.reGenerateConfirm.open).toBe(false);
        expect(mockGetRunMessage).toHaveBeenCalledTimes(3);
        expect(mockGetRunMessage.mock.calls.at(-1)?.[3]).toMatchObject({
          answer_element_bid: 'day',
          input: { day: ['Monday'] },
        });
      },
    );
  });

  it.each([
    { editing: false, prefix: '' },
    { editing: true, prefix: '' },
    { editing: false, prefix: 'Next les' },
  ])(
    'recovers the next turn after a disconnect (edit=$editing, prefix=$prefix)',
    async ({ editing, prefix }) => {
      const group = siblingQuestions.map(item => ({
        ...item,
        user_input: item.element_bid === 'time' && !editing ? '' : 'old',
      }));
      mockGetLessonStudyRecord.mockResolvedValueOnce({ elements: group });
      const params = buildBaseParams();
      const { result } = renderHook(() => useLessonConversation(params), {
        wrapper,
      });
      await waitFor(() => expect(result.current.isLoading).toBe(false));
      await act(async () => {
        result.current.onSend(
          { variableName: 'time', inputText: 'Noon' },
          'time',
        );
      });
      if (editing)
        await act(async () => result.current.reGenerateConfirm.onConfirm());

      const intro = {
        element_type: 'text',
        block_type: 'content',
        generated_block_bid: 'next-turn',
        element_bid: 'intro',
        content: 'Next lesson question',
        is_final: true,
      };
      const feedback = () =>
        result.current.items.filter(item => item.element_bid === 'intro');
      if (prefix) {
        await act(async () => {
          await activeRun?.onMessage({
            type: SSE_OUTPUT_TYPE.ELEMENT,
            content: { ...intro, content: prefix, is_final: false },
          });
        });
        expect(feedback()).toMatchObject([{ content: prefix }]);
      }
      const next = {
        ...group[0],
        generated_block_bid: 'next-turn',
        element_bid: 'next',
        user_input: '',
      };
      mockGetLessonStudyRecord.mockResolvedValueOnce({
        elements: [
          group[0],
          group[1],
          { ...group[2], user_input: 'Noon' },
          intro,
          next,
        ],
        outline_progress_updates: [
          {
            outline_bid: params.outlineBid,
            status: 'completed',
            has_children: false,
          },
        ],
      });
      await act(async () => activeRun?.source.close());
      expect(
        result.current.items
          .filter(
            item =>
              item.type !== ChatContentItemType.LIKE_STATUS &&
              item.type !== ChatContentItemType.ASK,
          )
          .map(item => item.element_bid),
      ).toEqual(['place', 'day', 'time', 'intro', 'next']);
      expect(feedback()).toMatchObject([
        { content: intro.content, is_final: true },
      ]);
      expect(params.lessonUpdate).toHaveBeenCalledWith(
        expect.objectContaining({ id: params.outlineBid, status: 'completed' }),
        { refreshMissingLesson: true },
      );
      expect(mockGetRunMessage).toHaveBeenCalledTimes(1);
    },
  );

  it('keeps a rejected edit retryable without replacing its draft with saved text', async () => {
    const group = siblingQuestions.map(item => ({
      ...item,
      user_input: 'Monday',
    }));
    mockGetLessonStudyRecord.mockResolvedValue({ elements: group });
    const { result } = renderHook(
      () => useLessonConversation(buildBaseParams()),
      { wrapper },
    );
    await waitFor(() => expect(result.current.isLoading).toBe(false));
    const send = () =>
      act(async () => {
        result.current.onSend(
          { variableName: 'day', inputText: 'Tuesday' },
          'day',
        );
      });
    await send();
    await act(async () => result.current.reGenerateConfirm.onConfirm());
    const value = () =>
      result.current.items.find(item => item.element_bid === 'day')?.user_input;
    expect(value()).toBe('Monday');
    await act(async () => activeRun?.onError(new Error('offline')));
    expect(value()).toBe('Monday');
    expect(result.current.hasRunFailed).toBe(true);
    expect(toast).toHaveBeenCalledWith(
      expect.objectContaining({ title: 'module.chat.requestFailed' }),
    );
    await send();
    expect(result.current.reGenerateConfirm.open).toBe(true);
    await act(async () => {
      result.current.reGenerateConfirm.onConfirm();
      await activeRun?.onMessage({
        type: SSE_OUTPUT_TYPE.TEXT_END,
        is_terminal: true,
      });
    });
    expect(value()).toBe('Tuesday');
  });

  it('keeps a late preview credit failure when a sibling stream closes first', async () => {
    mockGetLessonStudyRecord.mockResolvedValue({ elements: siblingQuestions });
    const params = { ...buildBaseParams(), previewMode: true };
    const { result } = renderHook(() => useLessonConversation(params), {
      wrapper,
    });
    await waitFor(() => expect(result.current.isLoading).toBe(false));
    const reads = mockGetLessonStudyRecord.mock.calls.length;
    await act(async () => {
      result.current.onSend(
        { variableName: 'day', inputText: 'Monday' },
        'day',
      );
    });
    await act(async () => {
      activeRun?.source.close();
      await Promise.resolve();
      activeRun?.onError({
        detail: { code: 7101, message: 'Credit unavailable' },
      });
    });
    expect(
      result.current.items.find(
        item => item.type === ChatContentItemType.ERROR,
      ),
    ).toMatchObject({
      business_code: 7101,
      content: 'module.billing.creditInsufficient.teacher',
    });
    expect(toast).not.toHaveBeenCalled();
    expect(mockGetLessonStudyRecord).toHaveBeenCalledTimes(reads + 1);
    expect(result.current.hasRunFailed).toBe(true);
  });

  it('can retry a failed sibling after another answer succeeds', async () => {
    mockGetLessonStudyRecord.mockResolvedValue({
      elements: siblingQuestions,
    });
    const params = buildBaseParams();
    const { result } = renderHook(() => useLessonConversation(params), {
      wrapper,
    });
    await waitFor(() => expect(result.current.isLoading).toBe(false));
    const send = (key: string) =>
      act(async () => {
        result.current.onSend({ selectedValues: ['choice'] }, key);
      });
    await send('place');
    await act(async () => {
      activeRun?.onError(new Error('network down'));
    });
    await send('day');
    await act(async () => {
      await activeRun?.onMessage({
        type: SSE_OUTPUT_TYPE.TEXT_END,
        is_terminal: true,
        content: '',
      });
    });
    await send('place');
    expect(
      mockGetRunMessage.mock.calls.map(call => call[3].answer_element_bid),
    ).toEqual(['place', 'day', 'place']);
    expect(result.current.reGenerateConfirm.open).toBe(false);
  });

  it.each(['delayed', 'failed', 'timeout', 'navigated', 'unmounted'])(
    'waits for sibling history before accepting another answer (%s)',
    async outcome => {
      const [place, day, time] = siblingQuestions;
      const edited = { ...place, user_input: 'Library' };
      const history = createDeferred<{ elements: typeof siblingQuestions }>();
      mockGetLessonStudyRecord
        .mockResolvedValueOnce({
          elements: [
            { ...place, user_input: 'Park' },
            { ...day, user_input: 'Monday' },
            time,
          ],
        })
        .mockReturnValueOnce(history.promise);
      const params = buildBaseParams();
      const { result, rerender, unmount } = renderHook(
        ({ lessonId }) =>
          useLessonConversation({ ...params, lessonId, outlineBid: lessonId }),
        { wrapper, initialProps: { lessonId: params.lessonId } },
      );
      await waitFor(() => expect(result.current.isLoading).toBe(false));
      const send = (key: string, inputText: string) =>
        act(async () => {
          result.current.onSend({ variableName: key, inputText }, key);
        });
      await send('place', edited.user_input);
      let terminal: Promise<void> | void;
      if (outcome === 'timeout') jest.useFakeTimers();
      await act(async () => {
        result.current.reGenerateConfirm.onConfirm();
        await activeRun?.onMessage({
          type: SSE_OUTPUT_TYPE.ELEMENT,
          content: { ...day, element_bid: 'reissued-day' },
        });
        terminal = activeRun?.onMessage({
          type: SSE_OUTPUT_TYPE.TEXT_END,
          is_terminal: true,
          content: '',
        });
      });
      // The server is already idle, but the old Monday answer is still visible.
      await send('time', 'Noon');
      expect(mockGetRunMessage).toHaveBeenCalledTimes(1);
      expect(result.current.isOutputInProgress).toBe(true);
      expect(params.showOutputInProgressToast).toHaveBeenCalledTimes(1);
      const signal = mockGetLessonStudyRecord.mock.calls.at(-1)?.[0].signal;
      if (outcome === 'unmounted') {
        unmount();
        expect(signal?.aborted).toBe(true);
        expect(toast).not.toHaveBeenCalled();
        return;
      }
      if (outcome === 'timeout') {
        try {
          // Even a transport that ignores cancellation cannot keep the UI locked.
          await act(async () => {
            jest.advanceTimersByTime(15000);
          });
          expect(result.current.isOutputInProgress).toBe(false);
          expect(signal?.aborted).toBe(true);
        } finally {
          jest.useRealTimers();
        }
      }
      if (outcome === 'navigated') {
        mockGetLessonStudyRecord.mockResolvedValueOnce({
          elements: [{ ...day, user_input: 'Friday' }],
        });
        rerender({ lessonId: 'lesson-2' });
        await waitFor(() => expect(result.current.isLoading).toBe(false));
        expect(signal?.aborted).toBe(true);
      }
      const saved = { elements: [edited, day, time] };
      await act(async () => {
        if (outcome !== 'timeout')
          history.resolve(outcome === 'failed' ? { elements: [] } : saved);
        await terminal;
      });
      expect(result.current.isOutputInProgress).toBe(false);
      const dayAnswer = () =>
        result.current.items.find(item => item.element_bid === 'day')
          ?.user_input;
      if (outcome === 'navigated') {
        expect(dayAnswer()).toBe('Friday');
        return;
      }
      if (outcome === 'failed' || outcome === 'timeout') {
        expect(result.current.hasRunFailed).toBe(true);
        mockGetLessonStudyRecord.mockResolvedValueOnce(saved);
      } else {
        expect(dayAnswer()).toBe('');
      }
      await send('day', 'Monday');
      expect(mockGetRunMessage).toHaveBeenCalledTimes(2);
      expect(mockGetRunMessage.mock.calls.at(-1)?.[3]).toMatchObject({
        answer_element_bid: 'day',
        input: { day: ['Monday'] },
      });
      if (outcome === 'timeout') {
        // A late read must not confirm or cancel the newer submission.
        await act(async () => history.resolve(saved));
        expect(dayAnswer()).toBe('');
        expect(result.current.isOutputInProgress).toBe(true);
        await act(async () => {
          await activeRun?.onMessage({
            type: SSE_OUTPUT_TYPE.TEXT_END,
            is_terminal: true,
          });
        });
        expect(dayAnswer()).toBe('Monday');
      }
    },
  );

  it.each([
    'closed',
    'transport',
    'error',
    'error-without-end',
    'timeout',
    'navigated',
  ])(
    'recovers a reissued question after the edit stream is interrupted (%s)',
    async outcome => {
      const [place, day, time] = siblingQuestions;
      mockGetLessonStudyRecord.mockResolvedValueOnce({
        elements: [
          { ...place, user_input: 'Park' },
          { ...day, user_input: 'Monday' },
          time,
        ],
      });
      const params = buildBaseParams();
      const { result, rerender } = renderHook(
        ({ lessonId }) =>
          useLessonConversation({ ...params, lessonId, outlineBid: lessonId }),
        { wrapper, initialProps: { lessonId: params.lessonId } },
      );
      await waitFor(() => expect(result.current.isLoading).toBe(false));
      const initialReads = mockGetLessonStudyRecord.mock.calls.length;
      const send = (key: string, inputText: string) =>
        act(async () => {
          result.current.onSend({ variableName: key, inputText }, key);
        });
      await send('place', 'Library');
      if (outcome === 'timeout') jest.useFakeTimers();
      try {
        await act(async () => {
          result.current.reGenerateConfirm.onConfirm();
          await activeRun?.onMessage({
            type: SSE_OUTPUT_TYPE.ELEMENT,
            content: { ...day, element_bid: 'reissued-day' },
          });
          if (outcome === 'timeout') {
            jest.advanceTimersByTime(15000);
          } else if (outcome === 'transport') {
            activeRun?.onError(new Error('connection dropped'));
          } else if (outcome === 'error' || outcome === 'error-without-end') {
            await activeRun?.onMessage({
              type: SSE_OUTPUT_TYPE.ERROR,
              content: 'failed',
            });
            if (outcome === 'error')
              await activeRun?.onMessage({
                type: SSE_OUTPUT_TYPE.TEXT_END,
                is_terminal: true,
                content: '',
              });
          } else {
            activeRun?.source.close();
          }
        });
      } finally {
        if (outcome === 'timeout') jest.useRealTimers();
      }
      // Both automatic reads returned empty history. A subsequent submission
      // must retry the read and wait for it before deciding whether to rewind.
      expect(mockGetLessonStudyRecord).toHaveBeenCalledTimes(initialReads + 2);
      const history = createDeferred<{ elements: typeof siblingQuestions }>();
      mockGetLessonStudyRecord.mockReturnValue(history.promise);
      await send('day', 'Monday');
      expect(mockGetLessonStudyRecord).toHaveBeenCalledTimes(initialReads + 3);
      // A late transport callback must not unlock or replace the active read.
      act(() => activeRun?.onError(new Error('late close')));
      await send('time', 'Noon');
      expect(result.current.isOutputInProgress).toBe(true);
      expect(mockGetLessonStudyRecord).toHaveBeenCalledTimes(initialReads + 3);
      expect(mockGetRunMessage).toHaveBeenCalledTimes(1);
      if (outcome === 'navigated') {
        mockGetLessonStudyRecord.mockResolvedValueOnce({
          elements: [{ ...day, user_input: 'Friday' }],
        });
        rerender({ lessonId: 'lesson-2' });
        await waitFor(() => expect(result.current.isLoading).toBe(false));
      }
      await act(async () => {
        history.resolve({
          elements: [{ ...place, user_input: 'Library' }, day, time],
        });
      });
      if (outcome === 'navigated') {
        expect(mockGetRunMessage).toHaveBeenCalledTimes(1);
        expect(
          result.current.items.find(item => item.element_bid === 'day')
            ?.user_input,
        ).toBe('Friday');
        return;
      }
      expect(mockGetRunMessage).toHaveBeenCalledTimes(2);
      expect(mockGetRunMessage.mock.calls.at(-1)?.[3]).toMatchObject({
        answer_element_bid: 'day',
        input: { day: ['Monday'] },
      });
    },
  );

  it.each(['closed', 'transport', 'error', 'timeout'])(
    'restores an undone answer when an edit ends before any control (%s)',
    async outcome => {
      const [place, day, time] = siblingQuestions;
      mockGetLessonStudyRecord.mockResolvedValueOnce({
        elements: [
          { ...place, user_input: 'Park' },
          { ...day, user_input: 'Monday' },
          time,
        ],
      });
      const params = buildBaseParams();
      const { result } = renderHook(() => useLessonConversation(params), {
        wrapper,
      });
      await waitFor(() => expect(result.current.isLoading).toBe(false));
      const reads = mockGetLessonStudyRecord.mock.calls.length;
      await act(async () => {
        result.current.onSend(
          { variableName: 'place', inputText: 'Library' },
          'place',
        );
      });
      mockGetLessonStudyRecord.mockResolvedValueOnce({
        elements: [{ ...place, user_input: 'Library' }, day, time],
      });
      if (outcome === 'timeout') jest.useFakeTimers();
      try {
        await act(async () => {
          result.current.reGenerateConfirm.onConfirm();
          if (outcome === 'timeout') jest.advanceTimersByTime(15000);
          if (outcome === 'closed') activeRun?.source.close();
          if (outcome === 'transport')
            activeRun?.onError(new Error('disconnected'));
          if (outcome === 'error') {
            await activeRun?.onMessage({
              type: SSE_OUTPUT_TYPE.ERROR,
              content: 'failed',
            });
          }
        });
      } finally {
        if (outcome === 'timeout') jest.useRealTimers();
      }
      expect(
        result.current.items.find(item => item.element_bid === 'day')
          ?.user_input,
      ).toBe('');
      expect(mockGetLessonStudyRecord).toHaveBeenCalledTimes(reads + 1);
      await act(async () => {
        result.current.onSend(
          { variableName: 'day', inputText: 'Monday' },
          'day',
        );
      });
      expect(mockGetRunMessage.mock.calls.at(-1)?.[3]).toMatchObject({
        answer_element_bid: 'day',
        input: { day: ['Monday'] },
      });
    },
  );

  it.each(['empty', 'rejected', 'timeout'])(
    'recovers a new question after a transient history failure (%s)',
    async failure => {
      const answered = siblingQuestions.map(item => ({
        ...item,
        user_input: 'Monday',
      }));
      const next = {
        ...siblingQuestions[0],
        element_bid: 'new-question',
        generated_block_bid: 'next-turn',
      };
      mockGetLessonStudyRecord.mockResolvedValueOnce({ elements: answered });
      const params = buildBaseParams();
      const { result } = renderHook(() => useLessonConversation(params), {
        wrapper,
      });
      await waitFor(() => expect(result.current.isLoading).toBe(false));
      const reads = mockGetLessonStudyRecord.mock.calls.length;
      await act(async () => {
        result.current.onSend(
          { inputText: 'Tuesday', variableName: 'day' },
          'day',
        );
      });
      if (failure === 'timeout') {
        jest.useFakeTimers();
        mockGetLessonStudyRecord.mockReturnValueOnce(new Promise(() => {}));
      } else if (failure === 'rejected') {
        mockGetLessonStudyRecord.mockRejectedValueOnce(new Error('offline'));
      } else {
        mockGetLessonStudyRecord.mockResolvedValueOnce({ elements: [] });
      }
      mockGetLessonStudyRecord.mockResolvedValue({
        elements: [
          answered[0],
          { ...answered[1], user_input: 'Tuesday' },
          answered[2],
          next,
        ],
      });
      try {
        await act(async () => {
          result.current.reGenerateConfirm.onConfirm();
          await activeRun?.onMessage({
            type: SSE_OUTPUT_TYPE.ELEMENT,
            content: next,
          });
          const terminal = activeRun?.onMessage({
            type: SSE_OUTPUT_TYPE.TEXT_END,
            is_terminal: true,
            content: '',
          });
          if (failure === 'timeout') jest.advanceTimersByTime(15000);
          await terminal;
        });
        expect(
          result.current.items.filter(
            item => item.element_bid === next.element_bid,
          ),
        ).toHaveLength(1);
        expect(mockGetLessonStudyRecord).toHaveBeenCalledTimes(reads + 2);
        expect(mockGetRunMessage).toHaveBeenCalledTimes(1);
        expect(result.current.hasRunFailed).toBe(false);
        expect(result.current.isOutputInProgress).toBe(false);
        expect(toast).not.toHaveBeenCalled();
      } finally {
        if (failure === 'timeout') jest.useRealTimers();
      }
    },
  );

  it.each(['reissued', 'retargeted', 'new', 'unavailable'])(
    'keeps sibling identities after a multi-question edit (%s)',
    async outcome => {
      const answered = siblingQuestions.map(item => ({
        ...item,
        user_input: `old ${item.element_bid}`,
      }));
      mockGetLessonStudyRecord.mockResolvedValueOnce({ elements: answered });
      const params = buildBaseParams();
      const { result } = renderHook(() => useLessonConversation(params), {
        wrapper,
      });
      await waitFor(() => expect(result.current.isLoading).toBe(false));
      const initialReads = mockGetLessonStudyRecord.mock.calls.length;
      await act(async () => {
        result.current.onSend(
          { variableName: 'day', inputText: 'Tuesday' },
          'day',
        );
      });
      await act(async () => {
        result.current.reGenerateConfirm.onConfirm();
      });
      const prompt = {
        ...siblingQuestions[0],
        element_bid: 'streamed-control',
        generated_block_bid: 'next-turn',
        ...(outcome === 'retargeted'
          ? { target_element_bid: 'place', is_new: false }
          : {}),
      };
      const questions = () =>
        result.current.items.filter(
          item => item.type === ChatContentItemType.INTERACTION,
        );
      expect(questions().map(item => item.element_bid)).toEqual([
        'place',
        'day',
        'time',
      ]);
      // A rewind undoes answers by submission order, not by display order.
      const saved = [
        outcome === 'new' ? answered[0] : siblingQuestions[0],
        { ...siblingQuestions[1], user_input: 'Tuesday' },
        answered[2],
        ...(outcome === 'new' ? [prompt] : []),
      ];
      const records = [...saved];
      if (outcome === 'retargeted') {
        // Both the stream and history identify the original control explicitly.
        records[0] = { ...prompt, element_bid: 'saved-control' };
      }
      mockGetLessonStudyRecord.mockResolvedValueOnce({
        elements: outcome === 'unavailable' ? [] : records,
      });
      await act(async () => {
        if (outcome === 'new') {
          await activeRun?.onMessage({
            type: SSE_OUTPUT_TYPE.ELEMENT,
            content: {
              element_bid: 'next-intro',
              element_type: 'content',
              generated_block_bid: 'next-turn',
              content: 'A second plan',
            },
          });
        }
        await activeRun?.onMessage({
          type: SSE_OUTPUT_TYPE.ELEMENT,
          content: prompt,
        });
        await activeRun?.onMessage({
          type: SSE_OUTPUT_TYPE.TEXT_END,
          is_terminal: false,
          content: '',
        });
        expect(mockGetRunMessage).toHaveBeenCalledTimes(1);
        await activeRun?.onMessage({
          type: SSE_OUTPUT_TYPE.TEXT_END,
          is_terminal: true,
          content: '',
        });
      });
      expect(mockGetLessonStudyRecord).toHaveBeenCalledTimes(
        initialReads + (outcome === 'unavailable' ? 2 : 1),
      );
      expect(mockGetRunMessage).toHaveBeenCalledTimes(1);
      if (outcome === 'unavailable') {
        expect(questions().map(item => item.element_bid)).toEqual([
          'place',
          'day',
          'time',
        ]);
        expect(result.current.hasRunFailed).toBe(true);
      } else {
        expect(questions()).toMatchObject(
          saved.map(({ element_bid, user_input }) => ({
            element_bid,
            user_input,
          })),
        );
      }
      if (outcome === 'reissued' || outcome === 'retargeted') {
        await act(async () => {
          result.current.onSend(
            { variableName: 'place', inputText: 'Library' },
            'place',
          );
        });
        expect(mockGetRunMessage.mock.calls.at(-1)?.[3]).toMatchObject({
          answer_element_bid: 'place',
        });
      }
    },
  );

  it.each([
    {
      isListenMode: false,
      previewMode: false,
      order: ['place', 'day', 'time'],
    },
    { isListenMode: false, previewMode: true, order: ['time', 'day', 'place'] },
    { isListenMode: true, previewMode: false, order: ['day', 'time', 'place'] },
  ])(
    'targets first answers in one turn without rewinding (listen=$isListenMode, preview=$previewMode)',
    async ({ isListenMode, previewMode, order }) => {
      mockGetLessonStudyRecord.mockResolvedValueOnce({
        mdflow: '',
        elements: siblingQuestions,
        slides: [],
        records: [],
      });
      const params = { ...buildBaseParams(), previewMode, isListenMode };
      const { result } = renderHook(() => useLessonConversation(params), {
        wrapper,
      });
      await waitFor(() => expect(result.current.isLoading).toBe(false));
      const count = mockGetRunMessage.mock.calls.length;
      const questions = () =>
        result.current.items.filter(
          item => item.type === ChatContentItemType.INTERACTION,
        );

      for (const [index, key] of order.entries()) {
        const before = questions();
        const inputText = `my ${key}`;
        await act(async () => {
          result.current.onSend({ variableName: key, inputText }, key);
        });
        expect(result.current.reGenerateConfirm.open).toBe(false);
        expect(mockGetRunMessage).toHaveBeenCalledTimes(count + index + 1);
        const body = mockGetRunMessage.mock.calls.at(-1)?.[3];
        expect(body).toMatchObject({
          input: { [key]: [inputText] },
          answer_element_bid: key,
        });
        expect(body.reload_element_bid).toBeUndefined();
        expect(body.reload_generated_block_bid).toBeUndefined();
        await act(async () => {
          await activeRun?.onMessage({
            type: SSE_OUTPUT_TYPE.TEXT_END,
            is_terminal: true,
            content: '',
          });
        });
        expect(questions()).toEqual(
          before.map(item =>
            item.element_bid === key
              ? { ...item, user_input: inputText }
              : item,
          ),
        );
      }
      expect(params.trackEvent).not.toHaveBeenCalledWith(
        'teacher_preview_rewind_start',
        expect.anything(),
      );
      expect(
        (params.trackEvent as jest.Mock).mock.calls.filter(
          ([name]) => name === 'learner_run_start',
        ),
      ).toEqual(
        previewMode
          ? []
          : order.map(() => [
              'learner_run_start',
              {
                shifu_bid: 'shifu-1',
                outline_bid: 'lesson-1',
                learning_mode: isListenMode ? 'listen' : 'read',
              },
            ]),
      );

      await act(async () => {
        result.current.onSend(
          { variableName: 'day', inputText: 'new day' },
          'day',
        );
      });
      expect(result.current.reGenerateConfirm.open).toBe(true);
      await act(async () => {
        result.current.reGenerateConfirm.onConfirm();
      });
      const edit = mockGetRunMessage.mock.calls.at(-1)?.[3];
      expect(edit).toMatchObject({
        input: { day: ['new day'] },
        reload_element_bid: 'day',
        reload_generated_block_bid: 'planning-turn',
      });
      expect(edit.answer_element_bid).toBeUndefined();
    },
  );

  it.each([
    [false, 'A'],
    [false, 'B'],
    [true, 'A'],
    [true, 'B'],
  ])(
    'recovers a failed final answer edit (preview=%s, retry=%s)',
    async (previewMode, recoveryAnswer) => {
      mockGetLessonStudyRecord.mockResolvedValueOnce({
        mdflow: '',
        elements: [
          {
            block_type: 'interaction',
            element_type: 'interaction',
            content: '?[A | B]',
            generated_block_bid: 'question-turn',
            element_bid: 'last-question',
            like_status: 'none',
            user_input: JSON.stringify({
              selectedValues: ['A'],
              inputText: '',
              buttonText: 'A',
            }),
          },
        ],
        slides: [],
        records: [],
      });
      const trackEvent = jest.fn();
      const { result } = renderHook(
        () =>
          useLessonConversation({
            ...buildBaseParams(),
            previewMode,
            trackEvent,
          }),
        { wrapper },
      );
      await waitFor(() => expect(result.current.isLoading).toBe(false));
      const count = mockGetRunMessage.mock.calls.length;

      await act(async () => {
        result.current.onSend({ selectedValues: ['A'] }, 'last-question');
      });
      expect(mockGetRunMessage).toHaveBeenCalledTimes(count);
      expect(result.current.reGenerateConfirm.open).toBe(false);

      await act(async () => {
        result.current.onSend({ selectedValues: ['B'] }, 'last-question');
      });
      expect(result.current.reGenerateConfirm.open).toBe(true);
      await act(async () => {
        result.current.reGenerateConfirm.onConfirm();
      });
      expect(mockGetRunMessage).toHaveBeenCalledTimes(count + 1);
      expect(mockGetRunMessage.mock.calls.at(-1)?.[3]).toMatchObject({
        input: { input: ['B'] },
        reload_element_bid: 'last-question',
        reload_generated_block_bid: 'question-turn',
      });
      const previewEvent = 'teacher_preview_rewind_start';
      const attempts = trackEvent.mock.calls.filter(
        ([name]) => name === previewEvent,
      );
      expect(attempts).toEqual(
        previewMode
          ? [
              [
                previewEvent,
                {
                  shifu_bid: 'shifu-1',
                  outline_bid: 'lesson-1',
                  operation: 'answer_edit',
                  learning_mode: 'read',
                },
              ],
            ]
          : [],
      );

      // A failed edit can be retried or changed back to the original answer.
      await act(async () => {
        activeRun?.onError(new Error('network down'));
      });
      await act(async () => {
        result.current.onSend(
          { selectedValues: [recoveryAnswer] },
          'last-question',
        );
      });
      expect(result.current.reGenerateConfirm.open).toBe(true);
      expect(mockGetRunMessage).toHaveBeenCalledTimes(count + 1);
      await act(async () => {
        result.current.reGenerateConfirm.onConfirm();
      });
      expect(mockGetRunMessage).toHaveBeenCalledTimes(count + 2);
      expect(mockGetRunMessage.mock.calls.at(-1)?.[3]).toMatchObject({
        input: { input: [recoveryAnswer] },
        reload_element_bid: 'last-question',
        reload_generated_block_bid: 'question-turn',
      });
      expect(
        result.current.items.find(item => item.element_bid === 'last-question')
          ?.user_input,
      ).toBe(recoveryAnswer);
      await act(async () => {
        await activeRun?.onMessage({
          type: SSE_OUTPUT_TYPE.TEXT_END,
          is_terminal: true,
          content: '',
        });
      });
      const resultEvent = 'teacher_preview_rewind_result';
      const outcomes = trackEvent.mock.calls.filter(
        ([name]) => name === resultEvent,
      );
      expect(
        trackEvent.mock.calls.filter(([name]) => name === previewEvent),
      ).toEqual(previewMode ? [attempts[0], attempts[0]] : []);
      expect(outcomes).toEqual(
        previewMode
          ? ['failed', 'success'].map(outcome => [
              resultEvent,
              { ...attempts[0][1], result: outcome },
            ])
          : [],
      );
      await act(async () => {
        result.current.onSend(
          { selectedValues: [recoveryAnswer] },
          'last-question',
        );
      });
      expect(result.current.reGenerateConfirm.open).toBe(false);
      expect(mockGetRunMessage).toHaveBeenCalledTimes(count + 2);
    },
  );

  it('updates the submitted variable-free interaction by block id', async () => {
    mockGetLessonStudyRecord.mockResolvedValueOnce({
      mdflow: '',
      elements: [
        {
          block_type: 'content',
          element_type: 'content',
          content: 'intro',
          generated_block_bid: 'content-1',
          element_bid: 'content-1',
          like_status: 'none',
          user_input: '',
        },
        {
          block_type: 'interaction',
          element_type: 'interaction',
          content: '?[概念还含糊 | 会算但老错 | 几乎空白]',
          generated_block_bid: 'interaction-1',
          element_bid: 'interaction-1',
          like_status: 'none',
          user_input: '',
        },
        {
          block_type: 'interaction',
          element_type: 'interaction',
          content: '?[1945 年 | 1946 年 | 1947 年]',
          generated_block_bid: 'interaction-2',
          element_bid: 'interaction-2',
          like_status: 'none',
          user_input: '',
        },
      ],
      slides: [],
      records: [],
    });

    const { result } = renderHook(
      () => useLessonConversation(buildBaseParams()),
      {
        wrapper,
      },
    );

    await waitFor(() => expect(result.current.isLoading).toBe(false));

    act(() => {
      result.current.onSend(
        {
          variableName: '',
          selectedValues: ['1946 年'],
        },
        'interaction-2',
      );
    });

    await waitFor(() =>
      expect(
        result.current.items.find(item => item.element_bid === 'interaction-2')
          ?.user_input,
      ).toBe('1946 年'),
    );
    expect(
      result.current.items.find(item => item.element_bid === 'interaction-1')
        ?.user_input,
    ).toBe('');
  });

  it('attaches live answer feedback without payload to the submitted interaction', async () => {
    mockGetLessonStudyRecord.mockResolvedValueOnce({
      mdflow: '',
      elements: [
        {
          block_type: 'content',
          element_type: 'content',
          content: 'intro',
          generated_block_bid: 'content-1',
          element_bid: 'content-1',
          like_status: 'none',
          user_input: '',
        },
        {
          block_type: 'interaction',
          element_type: 'interaction',
          content: '?[1945 年 | 1946 年 | 1947 年]',
          generated_block_bid: 'interaction-1',
          element_bid: 'interaction-1',
          like_status: 'none',
          user_input: '',
        },
      ],
      slides: [],
      records: [],
    });

    const { result } = renderHook(
      () => useLessonConversation(buildBaseParams()),
      {
        wrapper,
      },
    );

    await waitFor(() => expect(result.current.isLoading).toBe(false));

    act(() => {
      result.current.onSend(
        {
          variableName: '',
          selectedValues: ['1946 年'],
        },
        'interaction-1',
      );
    });
    await waitFor(() => expect(activeRun).toBeDefined());

    await act(async () => {
      await activeRun?.onMessage({
        generated_block_bid: 'feedback-generated-1',
        type: SSE_OUTPUT_TYPE.ELEMENT,
        content: {
          element_bid: 'feedback-answer-1',
          generated_block_bid: 'feedback-generated-1',
          element_type: 'answer',
          content: '答对了，继续看下一个坑。',
        },
      });
    });

    await waitFor(() =>
      expect(
        result.current.items.find(
          item =>
            item.type === ChatContentItemType.ASK &&
            item.parent_element_bid === 'interaction-1',
        )?.ask_list,
      ).toEqual([
        expect.objectContaining({
          element_bid: 'feedback-answer-1',
          type: 'answer',
          content: '答对了，继续看下一个坑。',
        }),
      ]),
    );
  });

  it('drops orphan history questions whose anchor element is absent from records', async () => {
    mockGetLessonStudyRecord.mockResolvedValueOnce({
      mdflow: '',
      elements: [
        {
          element_type: 'ask',
          content: '接下来学什么',
          generated_block_bid: 'ask-block-1',
          element_bid: 'ask-element-1',
          payload: { anchor_element_bid: 'missing-anchor' },
        },
        {
          element_type: 'answer',
          content: '咱们已经学完了...',
          generated_block_bid: 'ask-block-1',
          element_bid: 'answer-element-1',
          payload: {
            anchor_element_bid: 'missing-anchor',
            ask_element_bid: 'ask-element-1',
          },
        },
      ],
      slides: [],
      records: [],
    });

    const { result } = renderHook(
      () => useLessonConversation(buildBaseParams()),
      {
        wrapper,
      },
    );

    await waitFor(() => expect(result.current.isLoading).toBe(false));

    expect(
      result.current.items.some(item => item.type === ChatContentItemType.ASK),
    ).toBe(false);
  });

  describe('regenerate during a running stream', () => {
    const HISTORY_WITH_TWO_INTERACTIONS = {
      mdflow: '',
      elements: [
        {
          element_type: 'content',
          content: 'intro',
          generated_block_bid: 'content-1',
          element_bid: 'content-1',
          like_status: 'none',
          user_input: '',
        },
        {
          element_type: 'interaction',
          content: '?[%{{var_old}} A | B]',
          generated_block_bid: 'interaction-old',
          element_bid: 'interaction-old',
          like_status: 'none',
          user_input: 'A',
        },
        {
          element_type: 'interaction',
          content: '?[%{{var_new}} X | Y]',
          generated_block_bid: 'interaction-new',
          element_bid: 'interaction-new',
          like_status: 'none',
          user_input: '',
        },
      ],
      slides: [],
      records: [],
    };

    const renderWithStreamingRun = async (options?: {
      isListenMode?: boolean;
      emitContent?: boolean;
      previewMode?: boolean;
      trackEvent?: jest.Mock;
      history?: typeof HISTORY_WITH_TWO_INTERACTIONS;
    }) => {
      mockGetLessonStudyRecord.mockResolvedValueOnce(
        options?.history ?? HISTORY_WITH_TWO_INTERACTIONS,
      );
      const renderResult = renderHook(
        () =>
          useLessonConversation({
            ...buildBaseParams(),
            isListenMode: options?.isListenMode ?? false,
            previewMode: options?.previewMode ?? false,
            trackEvent: options?.trackEvent ?? jest.fn(),
          }),
        { wrapper },
      );
      await waitFor(() =>
        expect(renderResult.result.current.isLoading).toBe(false),
      );

      act(() => {
        renderResult.result.current.onSend(
          { variableName: 'var_new', selectedValues: ['X'] },
          'interaction-new',
        );
      });
      await waitFor(() => expect(activeRun).toBeDefined());

      if (options?.emitContent !== false)
        await act(async () => {
          await activeRun?.onMessage({
            generated_block_bid: 'content-new',
            type: SSE_OUTPUT_TYPE.ELEMENT,
            content: {
              element_bid: 'content-new',
              generated_block_bid: 'content-new',
              element_type: 'content',
              content: 'streaming...',
              like_status: 'none',
            },
          });
        });
      await waitFor(() =>
        expect(renderResult.result.current.isOutputInProgress).toBe(true),
      );
      return renderResult;
    };

    it.each([false, true])(
      'keeps the current run before a learner checkpoint is durable (preview=%s)',
      async previewMode => {
        const { result } = await renderWithStreamingRun({
          emitContent: false,
          previewMode,
        });
        const originalRun = activeRun;
        const requestCount = mockGetRunMessage.mock.calls.length;
        mockCheckIsRunning.mockResolvedValue({
          is_running: true,
          running_time: 0,
        });
        await act(async () =>
          result.current.onSend(
            { variableName: 'var_new', selectedValues: ['Y'] },
            'interaction-new',
          ),
        );
        expect(result.current.reGenerateConfirm.open).toBe(false);
        expect(mockGetRunMessage).toHaveBeenCalledTimes(requestCount);
        expect(activeRun).toBe(originalRun);
        expect(originalRun?.source.close).not.toHaveBeenCalled();
        expect(
          result.current.items.find(
            item => item.element_bid === 'interaction-new',
          )?.user_input,
        ).toBe('X');
      },
    );

    it('keeps the selected question when only teaching mentions its variable name', async () => {
      const history = {
        ...HISTORY_WITH_TWO_INTERACTIONS,
        elements: HISTORY_WITH_TWO_INTERACTIONS.elements.map(item =>
          item.element_bid === 'content-1'
            ? { ...item, content: 'Teaching mentions var_old.' }
            : item.element_bid === 'interaction-old'
              ? {
                  ...item,
                  content: '?[A | B]',
                  generated_block_bid: 'content-1',
                }
              : item,
        ),
      };
      const { result } = await renderWithStreamingRun({
        previewMode: true,
        history,
      });
      act(() => {
        result.current.onSend(
          { variableName: 'var_old', selectedValues: ['B'] },
          'interaction-old',
        );
      });
      await act(async () => {
        result.current.reGenerateConfirm.onConfirm();
      });
      await waitFor(() =>
        expect(mockGetRunMessage.mock.calls.at(-1)?.[3]).toMatchObject({
          reload_element_bid: 'interaction-old',
          reload_generated_block_bid: 'content-1',
        }),
      );
      expect(
        result.current.items.find(
          item => item.element_bid === 'interaction-old',
        )?.user_input,
      ).toBe('B');
      expect(
        result.current.items.find(
          item => item.element_bid === history.elements[0].element_bid,
        )?.content,
      ).toBe('Teaching mentions var_old.');
    });

    it.each([true, false])(
      'tracks confirmed draft answer edits only (confirm=%s)',
      async confirm => {
        const trackEvent = jest.fn();
        const { result } = await renderWithStreamingRun({
          previewMode: true,
          trackEvent,
        });
        act(() => {
          result.current.onSend(
            { variableName: 'var_old', selectedValues: ['Private answer'] },
            'interaction-old',
          );
        });
        expect(result.current.reGenerateConfirm.open).toBe(true);
        expect(
          trackEvent.mock.calls.filter(([name]) =>
            name.startsWith('teacher_preview_rewind'),
          ),
        ).toHaveLength(0);
        await act(async () => {
          if (confirm) result.current.reGenerateConfirm.onConfirm();
          else result.current.reGenerateConfirm.onCancel();
        });
        if (!confirm) {
          expect(
            trackEvent.mock.calls.filter(([name]) =>
              name.startsWith('teacher_preview_rewind'),
            ),
          ).toHaveLength(0);
          return;
        }
        await waitFor(() =>
          expect(trackEvent).toHaveBeenCalledWith(
            'teacher_preview_rewind_start',
            {
              shifu_bid: 'shifu-1',
              outline_bid: 'lesson-1',
              operation: 'answer_edit',
              learning_mode: 'read',
            },
          ),
        );
        expect(mockGetRunMessage.mock.calls.at(-1)?.[3]).toMatchObject({
          reload_element_bid: 'interaction-old',
        });
        await act(async () => {
          await activeRun?.onMessage({
            type: SSE_OUTPUT_TYPE.TEXT_END,
            is_terminal: true,
            content: '',
          });
        });
        expect(trackEvent).toHaveBeenCalledWith(
          'teacher_preview_rewind_result',
          {
            shifu_bid: 'shifu-1',
            outline_bid: 'lesson-1',
            operation: 'answer_edit',
            learning_mode: 'read',
            result: 'success',
          },
        );
        expect(JSON.stringify(trackEvent.mock.calls)).not.toContain(
          'Private answer',
        );
        expect(JSON.stringify(trackEvent.mock.calls)).not.toContain('var_old');
      },
    );

    it('pops the regenerate confirm dialog instead of toasting while the stream is running', async () => {
      const { result } = await renderWithStreamingRun();
      const initialSource = activeRun?.source;
      const runCallCountBeforeRegen = mockGetRunMessage.mock.calls.length;
      (toast as jest.Mock).mockClear();

      act(() => {
        result.current.onSend(
          { variableName: 'var_old', selectedValues: ['B'] },
          'interaction-old',
        );
      });

      expect(result.current.reGenerateConfirm.open).toBe(true);
      expect(toast).not.toHaveBeenCalled();
      expect(initialSource?.close).not.toHaveBeenCalled();
      expect(mockGetRunMessage).toHaveBeenCalledTimes(runCallCountBeforeRegen);
    });

    it('aborts the running stream and submits the new variables when the user confirms regenerate', async () => {
      const { result } = await renderWithStreamingRun();
      act(() => {
        result.current.onSend(
          { variableName: 'var_old', selectedValues: ['B'] },
          'interaction-old',
        );
      });
      expect(result.current.reGenerateConfirm.open).toBe(true);

      const initialSource = activeRun?.source;
      const runCallCountBeforeConfirm = mockGetRunMessage.mock.calls.length;

      await act(async () => {
        result.current.reGenerateConfirm.onConfirm();
      });

      await waitFor(() =>
        expect(mockGetRunMessage).toHaveBeenCalledTimes(
          runCallCountBeforeConfirm + 1,
        ),
      );
      expect(initialSource?.close).toHaveBeenCalled();
      expect(result.current.reGenerateConfirm.open).toBe(false);

      const lastCall =
        mockGetRunMessage.mock.calls[mockGetRunMessage.mock.calls.length - 1];
      expect(lastCall[3]).toMatchObject({
        input: { var_old: expect.anything() },
        input_type: SSE_INPUT_TYPE.NORMAL,
        reload_element_bid: 'interaction-old',
      });
    });

    it('clears trailing listen history before re-requesting an earlier interaction', async () => {
      const { result } = await renderWithStreamingRun({ isListenMode: true });

      act(() => {
        result.current.onSend(
          { variableName: 'var_old', selectedValues: ['B'] },
          'interaction-old',
        );
      });
      expect(result.current.reGenerateConfirm.open).toBe(true);

      await act(async () => {
        result.current.reGenerateConfirm.onConfirm();
      });

      await waitFor(() =>
        expect(
          result.current.items.find(
            item => item.element_bid === 'interaction-new',
          ),
        ).toBeUndefined(),
      );
      expect(
        result.current.items.find(item => item.element_bid === 'content-new'),
      ).toBeUndefined();
      expect(
        result.current.items.find(
          item => item.element_bid === 'interaction-old',
        ),
      ).toMatchObject({
        user_input: 'B',
      });
    });

    it('keeps the running stream and discards the pending submit when the user cancels regenerate', async () => {
      const { result } = await renderWithStreamingRun();
      act(() => {
        result.current.onSend(
          { variableName: 'var_old', selectedValues: ['B'] },
          'interaction-old',
        );
      });
      expect(result.current.reGenerateConfirm.open).toBe(true);

      const initialSource = activeRun?.source;
      const runCallCountBeforeCancel = mockGetRunMessage.mock.calls.length;

      act(() => {
        result.current.reGenerateConfirm.onCancel();
      });

      expect(initialSource?.close).not.toHaveBeenCalled();
      expect(mockGetRunMessage).toHaveBeenCalledTimes(runCallCountBeforeCancel);
      expect(result.current.reGenerateConfirm.open).toBe(false);
    });
  });

  describe('lesson update notice', () => {
    const historyElements = [
      {
        element_type: 'interaction',
        element_bid: 'history-1',
        generated_block_bid: 'history-1',
        content: 'history content',
        like_status: 'none',
        user_input: '',
        is_marker: false,
        is_new: false,
        is_renderable: true,
        is_speakable: false,
      },
    ];

    it.each([false, true])(
      'uses the content comparison regardless of timestamps in preview mode %s',
      async previewMode => {
        mockGetLessonStudyRecord.mockResolvedValue({
          elements: historyElements,
          last_progress_updated_at: null,
          has_content_update_for_current_user: true,
        });
        const { result } = renderHook(
          () => useLessonConversation({ ...buildBaseParams(), previewMode }),
          { wrapper },
        );
        await waitFor(() => {
          expect(result.current.showLessonUpdateNotice).toBe(true);
        });
        expect(mockGetLessonStudyRecord).toHaveBeenCalledWith({
          shifu_bid: 'shifu-1',
          outline_bid: 'lesson-1',
          preview_mode: previewMode,
        });
        expect(mockGetShifuDraftMeta).not.toHaveBeenCalled();
      },
    );

    it.each([
      [false, false],
      [true, false],
      [false, undefined],
      [true, undefined],
    ])(
      'hides the notice for preview %s when the comparison is %s',
      async (previewMode, hasContentUpdate) => {
        mockGetLessonStudyRecord.mockResolvedValue({
          elements: historyElements,
          last_progress_updated_at: '2026-06-30T10:00:00Z',
          ...(hasContentUpdate === undefined
            ? {}
            : { has_content_update_for_current_user: hasContentUpdate }),
        });
        mockGetShifuDraftMeta.mockResolvedValue({
          updated_at: '2026-06-30T12:00:00Z',
        });
        const { result } = renderHook(
          () => useLessonConversation({ ...buildBaseParams(), previewMode }),
          { wrapper },
        );
        await waitFor(() => expect(result.current.isLoading).toBe(false));
        expect(result.current.showLessonUpdateNotice).toBe(false);
        expect(mockGetShifuDraftMeta).not.toHaveBeenCalled();
      },
    );

    it.each([
      [false, true],
      [true, true],
      [false, false],
      [true, false],
      [false, undefined],
      [true, undefined],
    ])(
      'uses the records flag for empty history in preview %s with comparison %s',
      async (previewMode, hasContentUpdate) => {
        mockGetLessonStudyRecord.mockResolvedValue({
          elements: [],
          ...(hasContentUpdate === undefined
            ? {}
            : { has_content_update_for_current_user: hasContentUpdate }),
        });
        const { result } = renderHook(
          () => useLessonConversation({ ...buildBaseParams(), previewMode }),
          { wrapper },
        );
        await waitFor(() => expect(result.current.isLoading).toBe(false));
        expect(result.current.showLessonUpdateNotice).toBe(
          hasContentUpdate === true,
        );
        expect(mockGetRunMessage).toHaveBeenCalledTimes(1);
        expect(mockGetShifuDraftMeta).not.toHaveBeenCalled();
      },
    );

    const outlineProgressUpdates = [
      {
        outline_bid: 'chapter-1',
        status: 'completed',
        title: 'Chapter',
        has_children: true,
      },
      {
        outline_bid: 'lesson-2',
        status: 'in_progress',
        title: 'Next lesson',
        has_children: false,
      },
    ];

    it('applies persisted outline statuses without selecting the successor', async () => {
      const lessonUpdate = jest.fn();
      const chapterUpdate = jest.fn();
      const onGoChapter = jest.fn();
      const updateSelectedLesson = jest.fn();
      mockGetLessonStudyRecord.mockResolvedValue({
        elements: historyElements,
        outline_progress_updates: outlineProgressUpdates,
      });
      const { result } = renderHook(
        () =>
          useLessonConversation({
            ...buildBaseParams(),
            chapterUpdate,
            lessonUpdate,
            onGoChapter,
            updateSelectedLesson,
          }),
        { wrapper },
      );
      await waitFor(() => expect(result.current.isLoading).toBe(false));
      expect(chapterUpdate.mock.calls).toEqual([
        [
          {
            id: 'chapter-1',
            status: 'completed',
            status_value: 'completed',
          },
        ],
      ]);
      expect(lessonUpdate.mock.calls).toEqual([
        [
          {
            id: 'lesson-2',
            status: 'in_progress',
            status_value: 'in_progress',
          },
          { refreshMissingLesson: true },
        ],
      ]);
      expect(onGoChapter).not.toHaveBeenCalled();
      expect(updateSelectedLesson).not.toHaveBeenCalled();
    });

    it.each([false, true])(
      'ignores stale update responses after lesson navigation in preview mode %s',
      async previewMode => {
        const lessonUpdate = jest.fn();
        const chapterUpdate = jest.fn();
        const staleRecord = createDeferred<{
          elements: Array<Record<string, unknown>>;
          has_content_update_for_current_user: boolean;
          outline_progress_updates: typeof outlineProgressUpdates;
        }>();
        mockGetLessonStudyRecord.mockImplementation(({ outline_bid }) => {
          if (outline_bid === 'lesson-1') return staleRecord.promise;
          return Promise.resolve({
            elements: [],
            has_content_update_for_current_user: false,
          });
        });
        const { result, rerender } = renderHook(
          ({ outlineBid, lessonId }) =>
            useLessonConversation({
              ...buildBaseParams(),
              outlineBid,
              lessonId,
              previewMode,
              lessonUpdate,
              chapterUpdate,
            }),
          {
            wrapper,
            initialProps: { outlineBid: 'lesson-1', lessonId: 'lesson-1' },
          },
        );
        rerender({ outlineBid: 'lesson-2', lessonId: 'lesson-2' });
        await waitFor(() => {
          expect(mockGetLessonStudyRecord).toHaveBeenCalledWith(
            expect.objectContaining({ outline_bid: 'lesson-2' }),
          );
        });
        await act(async () => {
          staleRecord.resolve({
            elements: historyElements,
            has_content_update_for_current_user: true,
            outline_progress_updates: outlineProgressUpdates,
          });
          await staleRecord.promise;
        });
        expect(result.current.showLessonUpdateNotice).toBe(false);
        expect(lessonUpdate).not.toHaveBeenCalled();
        expect(chapterUpdate).not.toHaveBeenCalled();
        expect(mockGetShifuDraftMeta).not.toHaveBeenCalled();
      },
    );

    it.each([false, true])(
      'keeps current history metadata after switching preview from %s',
      async initialPreviewMode => {
        const staleRecord = createDeferred<{
          elements: Array<Record<string, unknown>>;
          follow_up_mode: string;
          has_content_update_for_current_user: boolean;
        }>();
        mockGetLessonStudyRecord.mockImplementation(({ preview_mode }) => {
          if (preview_mode === initialPreviewMode) return staleRecord.promise;
          return Promise.resolve({
            elements: historyElements,
            follow_up_mode: 'live_voice',
            has_content_update_for_current_user: false,
          });
        });
        const { result, rerender } = renderHook(
          ({ previewMode }) =>
            useLessonConversation({ ...buildBaseParams(), previewMode }),
          { wrapper, initialProps: { previewMode: initialPreviewMode } },
        );
        rerender({ previewMode: !initialPreviewMode });
        await waitFor(() => {
          expect(mockGetLessonStudyRecord).toHaveBeenCalledWith({
            shifu_bid: 'shifu-1',
            outline_bid: 'lesson-1',
            preview_mode: !initialPreviewMode,
          });
        });
        await waitFor(() =>
          expect(result.current.attemptAskMode).toBe('live_voice'),
        );
        await act(async () => {
          staleRecord.resolve({
            elements: historyElements,
            follow_up_mode: 'disabled',
            has_content_update_for_current_user: true,
          });
          await staleRecord.promise;
        });
        expect(result.current.showLessonUpdateNotice).toBe(false);
        expect(result.current.attemptAskMode).toBe('live_voice');
      },
    );

    it.each([false, true])(
      'clears pinned history metadata when the open lesson is reset (draft=%s)',
      async previewMode => {
        const courseState = globalThis.__chatHookCourseState__!;
        courseState.resetedLessonId = null;
        mockGetLessonStudyRecord
          .mockResolvedValueOnce({
            elements: historyElements,
            follow_up_mode: 'disabled',
            has_content_update_for_current_user: true,
          })
          .mockResolvedValue({
            elements: [],
            has_content_update_for_current_user: false,
          });
        const params = { ...buildBaseParams(), previewMode };
        const { result, rerender } = renderHook(
          () => useLessonConversation(params),
          { wrapper },
        );
        await waitFor(() => {
          expect(result.current.showLessonUpdateNotice).toBe(true);
          expect(result.current.attemptAskMode).toBe('disabled');
        });
        try {
          courseState.resetedLessonId = 'lesson-1';
          await act(async () => {
            await Promise.all(
              [...globalThis.__chatHookCourseListeners__!].map(listener =>
                listener('lesson-1'),
              ),
            );
          });
          rerender();
          await waitFor(() => expect(result.current.isLoading).toBe(false));
          expect(result.current.showLessonUpdateNotice).toBe(false);
          expect(result.current.attemptAskMode).toBeUndefined();
          expect(mockGetShifuDraftMeta).not.toHaveBeenCalled();
        } finally {
          courseState.resetedLessonId = null;
        }
      },
    );
  });
});
