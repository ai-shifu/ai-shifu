import React from 'react';
import type { LearningPermission } from '@/api/learning';
import { act, renderHook } from '@testing-library/react';

const mockSaveMdflow = jest.fn();
const mockRecoverMdflow = jest.fn((...args: unknown[]) =>
  mockSaveMdflow(...args),
);
const mockGetMdflow = jest.fn();
const mockGetMdflowDraft = jest.fn();
const loadedDraft = (content = 'Saved lesson content', revision = 8) => ({
  content,
  revision,
});
const mockRestoreMdflowHistory = jest.fn();
const mockGetShifuDraftMeta = jest.fn();
const mockGetShifuDetail = jest.fn();
const mockGetShifuOutlineTree = jest.fn();
const mockCreateOutline = jest.fn();
const mockGetProfileItemDefinitions = jest.fn();
const mockGetProfileVariableUsage = jest.fn();
const mockTrackEvent = jest.fn();
let mockTrackingIdentityGeneration = 1;

jest.mock('@/api', () => ({
  __esModule: true,
  default: {
    getMdflow: (...args: unknown[]) => mockGetMdflow(...args),
    getMdflowDraft: (...args: unknown[]) => mockGetMdflowDraft(...args),
    restoreMdflowHistory: (...args: unknown[]) =>
      mockRestoreMdflowHistory(...args),
    saveMdflow: (...args: unknown[]) => mockSaveMdflow(...args),
    recoverMdflow: (...args: unknown[]) => mockRecoverMdflow(...args),
    getShifuDraftMeta: (...args: unknown[]) => mockGetShifuDraftMeta(...args),
    getShifuDetail: (...args: unknown[]) => mockGetShifuDetail(...args),
    getShifuOutlineTree: (...args: unknown[]) =>
      mockGetShifuOutlineTree(...args),
    createOutline: (...args: unknown[]) => mockCreateOutline(...args),
    getProfileItemDefinitions: (...args: unknown[]) =>
      mockGetProfileItemDefinitions(...args),
    getProfileVariableUsage: (...args: unknown[]) =>
      mockGetProfileVariableUsage(...args),
  },
}));

jest.mock('@/hooks/use-tracking', () => ({
  useTracking: () => ({
    trackEvent: mockTrackEvent,
  }),
}));

jest.mock('@/lib/tracking', () => ({
  ...jest.requireActual('@/lib/tracking'),
  getTrackingIdentityGeneration: () => mockTrackingIdentityGeneration,
}));

jest.mock('@/lib/browser-timezone', () => ({
  getBrowserTimeZone: jest.fn(() => 'Asia/Shanghai'),
}));

jest.mock('@/api/learning', () => ({
  LEARNING_PERMISSION: {
    GUEST: 'guest',
    TRIAL: 'trial',
  },
}));

import {
  ShifuProvider,
  UnresolvedLessonSavesError,
  useShifu,
} from './use-shifu';

const wrapper = ({ children }: { children: React.ReactNode }) => (
  <ShifuProvider>{children}</ShifuProvider>
);

const createDeferred = <T,>() => {
  let resolve!: (value: T) => void;
  let reject!: (reason?: unknown) => void;
  const promise = new Promise<T>((nextResolve, nextReject) => {
    resolve = nextResolve;
    reject = nextReject;
  });
  return { promise, resolve, reject };
};

const lesson = (bid: string) => ({
  id: bid,
  bid,
  parent_bid: 'chapter-1',
  name: bid,
  position: '',
  depth: 1,
});

describe('useShifu lesson drafts', () => {
  beforeEach(() => {
    mockGetMdflow.mockReset().mockResolvedValue('Saved lesson content');
    mockGetMdflowDraft.mockReset().mockResolvedValue(loadedDraft());
    mockRestoreMdflowHistory.mockReset();
    mockSaveMdflow.mockReset().mockResolvedValue({ new_revision: 9 });
    mockRecoverMdflow.mockClear();
    mockTrackEvent.mockReset().mockResolvedValue(undefined);
    mockTrackingIdentityGeneration = 1;
    mockGetShifuDraftMeta.mockReset().mockResolvedValue({ revision: 9 });
    mockGetShifuDetail.mockReset().mockResolvedValue({ bid: 'shifu-1' });
    mockGetProfileItemDefinitions.mockReset().mockResolvedValue([]);
    mockGetProfileVariableUsage.mockReset().mockResolvedValue({});
  });

  const renderCourse = async () => {
    const hook = renderHook(() => useShifu(), { wrapper });
    await act(async () => {
      await hook.result.current.actions.loadShifu('shifu-1');
    });
    return hook.result;
  };

  it('skips unchanged content and persists edits, including clearing the lesson', async () => {
    const result = await renderCourse();
    await act(async () => {
      result.current.actions.setCurrentNode(lesson('lesson-1'));
      await result.current.actions.loadMdflow('lesson-1', 'shifu-1');
    });

    await act(async () => {
      await result.current.actions.saveMdflow();
    });
    expect(mockSaveMdflow).not.toHaveBeenCalled();
    expect(mockTrackEvent).not.toHaveBeenCalled();

    await act(async () => {
      result.current.actions.setCurrentMdflow('Updated lesson');
      await result.current.actions.saveMdflow();
      result.current.actions.setCurrentMdflow('');
      expect(result.current.actions.hasUnsavedMdflow('lesson-1')).toBe(true);
      await result.current.actions.saveMdflow();
    });
    expect(mockSaveMdflow.mock.calls).toEqual([
      [
        {
          shifu_bid: 'shifu-1',
          outline_bid: 'lesson-1',
          data: 'Updated lesson',
          base_revision: 8,
        },
      ],
      [
        {
          shifu_bid: 'shifu-1',
          outline_bid: 'lesson-1',
          data: '',
          base_revision: 9,
        },
      ],
    ]);
    expect(result.current.actions.hasUnsavedMdflow('lesson-1')).toBe(false);
    expect(result.current.latestDraftMeta?.revision).toBe(9);
  });

  it('ignores an earlier load even after switching away and back to the same lesson', async () => {
    const earlier = createDeferred<ReturnType<typeof loadedDraft>>();
    const latest = createDeferred<ReturnType<typeof loadedDraft>>();
    mockGetMdflowDraft
      .mockReturnValueOnce(earlier.promise)
      .mockResolvedValueOnce(loadedDraft('Another lesson', 4))
      .mockReturnValueOnce(latest.promise);

    const result = await renderCourse();
    let earlierLoad: Promise<boolean>;
    let latestLoad: Promise<boolean>;
    await act(async () => {
      result.current.actions.setCurrentNode(lesson('lesson-1'));
      earlierLoad = result.current.actions.loadMdflow('lesson-1', 'shifu-1');
      result.current.actions.setCurrentNode(lesson('lesson-2'));
      await result.current.actions.loadMdflow('lesson-2', 'shifu-1');
      result.current.actions.setCurrentNode(lesson('lesson-1'));
      latestLoad = result.current.actions.loadMdflow('lesson-1', 'shifu-1');
      expect(
        result.current.actions.retryMdflow('lesson-1', 'shifu-1'),
      ).toBeUndefined();
    });
    await act(async () => {
      earlier.resolve(loadedDraft('Stale body', 3));
      expect(await earlierLoad).toBe(false);
      await result.current.actions.saveMdflow();
    });
    expect(result.current.mdflow).toBe('');
    expect(result.current.baseRevision).toBeNull();
    expect(result.current.isMdflowLoaded).toBe(false);
    expect(mockSaveMdflow).not.toHaveBeenCalled();

    await act(async () => {
      latest.resolve(loadedDraft('Latest body', 12));
      expect(await latestLoad).toBe(true);
      expect(
        result.current.actions.retryMdflow('lesson-1', 'shifu-1'),
      ).toBeUndefined();
    });
    expect(result.current.mdflow).toBe('Latest body');
    expect(result.current.baseRevision).toBe(12);
  });

  it('uses the outgoing lesson revision for a flushed save and leaves the next lesson revision alone', async () => {
    const pending = createDeferred<{ new_revision: number }>();
    mockSaveMdflow.mockReturnValueOnce(pending.promise);
    const result = await renderCourse();
    await act(async () => {
      result.current.actions.setCurrentNode(lesson('lesson-1'));
      await result.current.actions.loadMdflow('lesson-1', 'shifu-1');
    });

    await act(async () => {
      result.current.actions.setCurrentMdflow('');
      const snapshot = {
        shifu_bid: 'shifu-1',
        outline_bid: 'lesson-1',
        data: '',
      };
      void result.current.actions.autoSaveBlocks(snapshot);
      result.current.actions.flushAutoSaveBlocks(snapshot);
      result.current.actions.setCurrentNode(lesson('lesson-2'));
      mockGetMdflowDraft.mockResolvedValueOnce(
        loadedDraft('Saved lesson content', 3),
      );
      await result.current.actions.loadMdflow('lesson-2', 'shifu-1');
    });
    expect(mockSaveMdflow).toHaveBeenCalledWith({
      shifu_bid: 'shifu-1',
      outline_bid: 'lesson-1',
      data: '',
      base_revision: 8,
    });

    await act(async () => {
      pending.resolve({ new_revision: 9 });
      await pending.promise;
    });
    expect(result.current.baseRevision).toBe(3);
    expect(result.current.mdflow).toBe('Saved lesson content');
  });

  it.each([
    ['saved', 'success'],
    ['failed', 'failed'],
    ['conflicted', 'conflict'],
  ])(
    'waits for an outgoing lesson write before course actions when it %s',
    async (outcome, eventOutcome) => {
      const pending = createDeferred<{ new_revision: number }>();
      mockSaveMdflow.mockReturnValueOnce(pending.promise);
      const consoleError = jest
        .spyOn(console, 'error')
        .mockImplementation(() => {});
      try {
        const result = await renderCourse();
        await act(async () => {
          result.current.actions.setCurrentNode(lesson('lesson-1'));
          await result.current.actions.loadMdflow('lesson-1', 'shifu-1');
        });
        act(() => {
          const { actions } = result.current;
          actions.setCurrentMdflow('Outgoing edit');
          actions.flushAutoSaveBlocks({
            shifu_bid: 'shifu-1',
            outline_bid: 'lesson-1',
            data: 'Outgoing edit',
          });
          actions.setCurrentNode({ ...lesson('chapter-1'), depth: 0 });
        });

        let courseSaveResult: 'ready' | 'blocked' | undefined;
        const courseSave = result.current.actions.saveMdflow().then(
          () => {
            courseSaveResult = 'ready';
          },
          () => {
            courseSaveResult = 'blocked';
          },
        );
        await act(async () => {});
        expect(courseSaveResult).toBeUndefined();
        await act(async () => {
          if (outcome === 'saved') {
            pending.resolve({ new_revision: 10 });
          } else {
            pending.reject(
              Object.assign(new Error('Save failed'), {
                code: outcome === 'conflicted' ? 4007 : 500,
              }),
            );
          }
          await courseSave;
        });
        expect(courseSaveResult).toBe(
          outcome === 'saved' ? 'ready' : 'blocked',
        );
        expect(mockSaveMdflow).toHaveBeenCalledTimes(1);
        expect(mockTrackEvent.mock.calls).toStrictEqual([
          ['creator_lesson_draft_save_result', { outcome: eventOutcome }],
        ]);
      } finally {
        consoleError.mockRestore();
      }
    },
  );

  it('shows lesson autosaves in the save status until each one settles', async () => {
    const outgoing = createDeferred<{ new_revision: number }>();
    const current = createDeferred<{ new_revision: number }>();
    mockSaveMdflow
      .mockReturnValueOnce(outgoing.promise)
      .mockReturnValueOnce(current.promise);
    const consoleError = jest
      .spyOn(console, 'error')
      .mockImplementation(() => {});
    try {
      const result = await renderCourse();
      await act(async () => {
        result.current.actions.setCurrentNode(lesson('lesson-1'));
        await result.current.actions.loadMdflow('lesson-1', 'shifu-1');
      });
      expect(result.current.isSaving).toBe(false);

      await act(async () => {
        const { actions } = result.current;
        actions.setCurrentMdflow('Outgoing edit');
        actions.flushAutoSaveBlocks({
          shifu_bid: 'shifu-1',
          outline_bid: 'lesson-1',
          data: 'Outgoing edit',
        });
        actions.setCurrentNode(lesson('lesson-2'));
        await actions.loadMdflow('lesson-2', 'shifu-1');
      });
      expect(result.current.isSaving).toBe(true);

      await act(async () => {
        const { actions } = result.current;
        actions.setCurrentMdflow('Current edit');
        actions.flushAutoSaveBlocks({
          shifu_bid: 'shifu-1',
          outline_bid: 'lesson-2',
          data: 'Current edit',
        });
      });
      expect(mockSaveMdflow).toHaveBeenCalledTimes(2);
      expect(mockTrackEvent).not.toHaveBeenCalled();

      await act(async () => {
        outgoing.reject(Object.assign(new Error('Save failed'), { code: 500 }));
        await outgoing.promise.catch(() => undefined);
      });
      expect(result.current.isSaving).toBe(true);
      expect(mockTrackEvent.mock.calls).toStrictEqual([
        ['creator_lesson_draft_save_result', { outcome: 'failed' }],
      ]);

      await act(async () => {
        current.resolve({ new_revision: 10 });
        await current.promise;
      });
      expect(result.current.isSaving).toBe(false);
      expect(mockTrackEvent.mock.calls).toStrictEqual([
        ['creator_lesson_draft_save_result', { outcome: 'failed' }],
        ['creator_lesson_draft_save_result', { outcome: 'success' }],
      ]);
      const payloads = JSON.stringify(mockTrackEvent.mock.calls);
      expect(payloads).not.toContain('Outgoing edit');
      expect(payloads).not.toContain('Current edit');
      expect(payloads).not.toContain('Save failed');
    } finally {
      consoleError.mockRestore();
    }
  });

  it('clears the save status when the write settles, before the draft metadata refresh', async () => {
    const write = createDeferred<{ new_revision: number }>();
    const meta = createDeferred<{ revision: number }>();
    mockSaveMdflow.mockReturnValueOnce(write.promise);
    const result = await renderCourse();
    await act(async () => {
      result.current.actions.setCurrentNode(lesson('lesson-1'));
      await result.current.actions.loadMdflow('lesson-1', 'shifu-1');
    });
    mockGetShifuDraftMeta.mockReturnValueOnce(meta.promise);

    await act(async () => {
      const { actions } = result.current;
      actions.setCurrentMdflow('Edited lesson');
      actions.flushAutoSaveBlocks({
        shifu_bid: 'shifu-1',
        outline_bid: 'lesson-1',
        data: 'Edited lesson',
      });
    });
    expect(result.current.isSaving).toBe(true);

    await act(async () => {
      write.resolve({ new_revision: 10 });
      await write.promise;
    });
    expect(result.current.baseRevision).toBe(10);
    expect(result.current.lastSaveTime).not.toBeNull();
    expect(result.current.isSaving).toBe(false);
    expect(mockTrackEvent.mock.calls).toStrictEqual([
      ['creator_lesson_draft_save_result', { outcome: 'success' }],
    ]);

    await act(async () => {
      meta.resolve({ revision: 10 });
      await meta.promise;
    });
    expect(result.current.isSaving).toBe(false);
    expect(mockTrackEvent).toHaveBeenCalledTimes(1);
  });

  it.each(['before', 'after'])(
    'keeps the status clear during metadata refresh when a duplicate is queued %s the write settles',
    async timing => {
      const pending = createDeferred<{ new_revision: number }>();
      const metadata = createDeferred<{ revision: number }>();
      mockSaveMdflow.mockReturnValueOnce(pending.promise);
      const result = await renderCourse();
      await act(async () => {
        result.current.actions.setCurrentNode(lesson('lesson-1'));
        await result.current.actions.loadMdflow('lesson-1', 'shifu-1');
      });
      mockGetShifuDraftMeta.mockReturnValueOnce(metadata.promise);

      let saving!: Promise<void>;
      act(() => {
        const { actions } = result.current;
        actions.setCurrentMdflow('Edited lesson');
        actions.flushAutoSaveBlocks({
          shifu_bid: 'shifu-1',
          outline_bid: 'lesson-1',
          data: 'Edited lesson',
        });
        if (timing === 'before') {
          saving = actions.saveMdflow();
        }
      });
      expect(result.current.isSaving).toBe(true);
      expect(mockTrackEvent).not.toHaveBeenCalled();

      await act(async () => {
        pending.resolve({ new_revision: 10 });
        await pending.promise;
      });
      if (timing === 'after') {
        act(() => {
          saving = result.current.actions.saveMdflow();
        });
      }
      expect(result.current.isSaving).toBe(false);
      expect(mockSaveMdflow).toHaveBeenCalledTimes(1);
      expect(mockTrackEvent.mock.calls).toStrictEqual([
        ['creator_lesson_draft_save_result', { outcome: 'success' }],
      ]);

      await act(async () => {
        metadata.resolve({ revision: 10 });
        await saving;
      });
      expect(result.current.isSaving).toBe(false);
      expect(mockSaveMdflow).toHaveBeenCalledTimes(1);
      expect(mockTrackEvent).toHaveBeenCalledTimes(1);
    },
  );

  it('clears queued write status on conflict while draft metadata is pending', async () => {
    const write = createDeferred<{ new_revision: number }>();
    const metadata = createDeferred<{ revision: number }>();
    mockSaveMdflow.mockReturnValueOnce(write.promise);
    const result = await renderCourse();
    await act(async () => {
      result.current.actions.setCurrentNode(lesson('lesson-1'));
      await result.current.actions.loadMdflow('lesson-1', 'shifu-1');
    });
    mockGetShifuDraftMeta.mockClear().mockReturnValueOnce(metadata.promise);

    const target = { shifu_bid: 'shifu-1', outline_bid: 'lesson-1' };
    let saving!: Promise<void>;
    act(() => {
      const { actions } = result.current;
      actions.setCurrentMdflow('First edit');
      actions.flushAutoSaveBlocks({ ...target, data: 'First edit' });
      actions.setCurrentMdflow('Second edit');
      actions.flushAutoSaveBlocks({ ...target, data: 'Second edit' });
      actions.setCurrentMdflow('Third edit');
      saving = actions.saveMdflow();
    });
    const saveFinished = jest.fn();
    const saveOutcome = saving
      .then(
        () => 'ready',
        () => 'blocked',
      )
      .then(outcome => {
        saveFinished();
        return outcome;
      });
    expect(result.current.isSaving).toBe(true);

    await act(async () => {
      write.reject(
        Object.assign(new Error('Revision conflict'), { code: 4007 }),
      );
      await write.promise.catch(() => undefined);
    });
    expect(result.current.hasDraftConflict).toBe(true);
    expect(mockGetShifuDraftMeta).toHaveBeenCalledWith(target);
    expect(result.current.isSaving).toBe(false);
    expect(mockSaveMdflow).toHaveBeenCalledTimes(1);
    expect(mockTrackEvent.mock.calls).toStrictEqual([
      ['creator_lesson_draft_save_result', { outcome: 'conflict' }],
    ]);

    const otherWrite = createDeferred<{ new_revision: number }>();
    mockSaveMdflow.mockReturnValueOnce(otherWrite.promise);
    await act(async () => {
      result.current.actions.setCurrentNode(lesson('lesson-2'));
      await result.current.actions.loadMdflow('lesson-2', 'shifu-1');
    });
    act(() => {
      const { actions } = result.current;
      actions.setAutosavePaused(false);
      actions.setDraftConflict(false);
    });
    act(() => {
      const { actions } = result.current;
      actions.setCurrentMdflow('Other lesson edit');
      actions.flushAutoSaveBlocks({
        shifu_bid: 'shifu-1',
        outline_bid: 'lesson-2',
        data: 'Other lesson edit',
      });
    });
    expect(result.current.isSaving).toBe(true);

    await act(async () => {
      metadata.resolve({ revision: 10 });
      await metadata.promise;
    });
    expect(saveFinished).not.toHaveBeenCalled();
    expect(result.current.isSaving).toBe(true);
    expect(mockSaveMdflow).toHaveBeenCalledTimes(2);
    expect(mockTrackEvent).toHaveBeenCalledTimes(1);

    await act(async () => {
      otherWrite.resolve({ new_revision: 11 });
      expect(await saveOutcome).toBe('blocked');
    });
    expect(result.current.isSaving).toBe(false);
  });

  it.each(['submitted', 'debounced'])(
    'includes a %s edit made while course preparation waits for another lesson',
    async timing => {
      const first = createDeferred<{ new_revision: number }>();
      const second = createDeferred<{ new_revision: number }>();
      mockSaveMdflow
        .mockReturnValueOnce(first.promise)
        .mockReturnValueOnce(second.promise);
      const consoleError = jest
        .spyOn(console, 'error')
        .mockImplementation(() => undefined);
      try {
        const result = await renderCourse();
        await act(async () => {
          const { actions } = result.current;
          actions.setCurrentNode(lesson('lesson-1'));
          await actions.loadMdflow('lesson-1', 'shifu-1');
        });
        let preparing!: Promise<unknown>;
        await act(async () => {
          const { actions } = result.current;
          actions.setCurrentMdflow('First lesson edit');
          await actions.autoSaveBlocks();
          actions.setCurrentNode({ ...lesson('chapter-1'), depth: 0 });
        });
        const prepared = jest.fn();
        act(() => {
          preparing = result.current.actions.saveMdflow().then(
            () => prepared(),
            error => {
              prepared(error);
              return error;
            },
          );
        });
        await act(async () => {
          const { actions } = result.current;
          actions.setCurrentNode(lesson('lesson-2'));
          await actions.loadMdflow('lesson-2', 'shifu-1');
        });
        act(() => {
          const { actions } = result.current;
          actions.setCurrentMdflow('Second lesson edit');
          void actions.autoSaveBlocks();
          if (timing === 'submitted') {
            actions.flushAutoSaveBlocks();
          }
        });
        expect(mockSaveMdflow).toHaveBeenCalledTimes(
          timing === 'submitted' ? 2 : 1,
        );
        await act(async () => {
          first.resolve({ new_revision: 10 });
          await first.promise;
        });
        expect(mockSaveMdflow).toHaveBeenCalledTimes(2);
        expect(prepared).not.toHaveBeenCalled();
        await act(async () => {
          second.reject(new Error('Connection lost'));
          expect(await preparing).toMatchObject({
            failures: [{ outlineId: 'lesson-2', reason: 'failed' }],
          });
        });
        await expect(
          result.current.actions.saveMdflow(),
        ).rejects.toBeInstanceOf(UnresolvedLessonSavesError);
      } finally {
        consoleError.mockRestore();
      }
    },
  );

  it('shows the saving status when a queued duplicate retries a failed write', async () => {
    const first = createDeferred<{ new_revision: number }>();
    const retry = createDeferred<{ new_revision: number }>();
    mockSaveMdflow
      .mockReturnValueOnce(first.promise)
      .mockReturnValueOnce(retry.promise);
    const consoleError = jest
      .spyOn(console, 'error')
      .mockImplementation(() => {});
    try {
      const result = await renderCourse();
      await act(async () => {
        result.current.actions.setCurrentNode(lesson('lesson-1'));
        await result.current.actions.loadMdflow('lesson-1', 'shifu-1');
      });

      let saving!: Promise<void>;
      act(() => {
        const { actions } = result.current;
        actions.setCurrentMdflow('Edited lesson');
        actions.flushAutoSaveBlocks({
          shifu_bid: 'shifu-1',
          outline_bid: 'lesson-1',
          data: 'Edited lesson',
        });
        saving = actions.saveMdflow();
      });

      await act(async () => {
        first.reject(new Error('Save failed'));
        await first.promise.catch(() => undefined);
      });
      expect(mockSaveMdflow).toHaveBeenCalledTimes(2);
      expect(result.current.isSaving).toBe(true);
      expect(mockTrackEvent.mock.calls).toStrictEqual([
        ['creator_lesson_draft_save_result', { outcome: 'failed' }],
      ]);

      await act(async () => {
        retry.resolve({ new_revision: 10 });
        await saving;
      });
      expect(result.current.isSaving).toBe(false);
      expect(mockTrackEvent.mock.calls).toStrictEqual([
        ['creator_lesson_draft_save_result', { outcome: 'failed' }],
        ['creator_lesson_draft_save_result', { outcome: 'success' }],
      ]);
    } finally {
      consoleError.mockRestore();
    }
  });

  it.each([
    [
      'throws',
      () => {
        throw new Error('Tracking unavailable');
      },
    ],
    ['rejects', () => Promise.reject(new Error('Tracking unavailable'))],
  ] as const)('still saves the lesson when tracking %s', async (_, track) => {
    mockTrackEvent.mockImplementationOnce(track);
    const result = await renderCourse();
    await act(async () => {
      result.current.actions.setCurrentNode(lesson('lesson-1'));
      await result.current.actions.loadMdflow('lesson-1', 'shifu-1');
    });

    await act(async () => {
      const { actions } = result.current;
      actions.setCurrentMdflow('Edited lesson');
      await actions.saveMdflow();
    });

    expect(mockSaveMdflow).toHaveBeenCalledTimes(1);
    expect(mockTrackEvent).toHaveBeenCalledTimes(1);
    expect(result.current.actions.hasUnsavedMdflow('lesson-1')).toBe(false);
    expect(result.current.isSaving).toBe(false);
  });

  it.each(['while queued', 'while writing'])(
    'drops autosave analytics when auth recovery replaces the identity %s',
    async timing => {
      const pending = createDeferred<{ new_revision: number }>();
      const authError = Object.assign(new Error('Login expired'), {
        code: 1004,
      });
      mockSaveMdflow.mockReturnValueOnce(pending.promise);
      const consoleError = jest
        .spyOn(console, 'error')
        .mockImplementation(() => {});
      try {
        const result = await renderCourse();
        await act(async () => {
          result.current.actions.setCurrentNode(lesson('lesson-1'));
          await result.current.actions.loadMdflow('lesson-1', 'shifu-1');
        });

        act(() => {
          const { actions } = result.current;
          actions.setCurrentMdflow('Edited lesson');
          void actions.autoSaveBlocks({
            shifu_bid: 'shifu-1',
            outline_bid: 'lesson-1',
            data: 'Edited lesson',
          });
        });
        expect(mockSaveMdflow).not.toHaveBeenCalled();
        if (timing === 'while queued') {
          mockTrackingIdentityGeneration += 1;
        }
        act(() => {
          result.current.actions.flushAutoSaveBlocks();
        });
        expect(result.current.isSaving).toBe(true);
        if (timing === 'while writing') {
          mockTrackingIdentityGeneration += 1;
        }

        await act(async () => {
          pending.reject(authError);
          await pending.promise.catch(() => undefined);
        });
        expect(consoleError).toHaveBeenCalledWith(
          'Failed to autosave lesson',
          authError,
        );
        expect(result.current.isSaving).toBe(false);
        expect(result.current.actions.hasUnsavedMdflow('lesson-1')).toBe(true);
        expect(mockTrackEvent).not.toHaveBeenCalled();

        await act(async () => {
          await result.current.actions.recoverLessonSave(
            result.current.failedLessonSaves[0],
            'retry',
          );
        });
        expect(mockTrackEvent.mock.calls).toStrictEqual([
          ['creator_lesson_draft_save_result', { outcome: 'success' }],
        ]);
      } finally {
        consoleError.mockRestore();
      }
    },
  );

  it('retains corrections to validation-rejected text until an explicit strict retry', async () => {
    const rejection = Object.assign(new Error('Reserved key'), { code: 4022 });
    mockSaveMdflow.mockRejectedValueOnce(rejection);
    const result = await renderCourse();
    const target = { shifu_bid: 'shifu-1', outline_bid: 'lesson-1' };
    const invalid = '?[{{ sys_custom }} ...Answer]';
    const corrected = '?[{{ learner_custom }} ...Answer]';
    await act(async () => {
      const { actions } = result.current;
      actions.setCurrentNode(lesson('lesson-1'));
      await actions.loadMdflow('lesson-1', 'shifu-1');
    });
    await act(async () => {
      const { actions } = result.current;
      actions.setCurrentMdflow(invalid);
      await expect(
        actions.saveMdflow({ ...target, data: invalid }),
      ).rejects.toBe(rejection);
    });
    const [rejected] = result.current.failedLessonSaves;
    expect(rejected.reason).toBe('validation');
    await act(async () => {
      const { actions } = result.current;
      actions.setCurrentMdflow(corrected);
      await actions.autoSaveBlocks({ ...target, data: corrected });
      actions.flushAutoSaveBlocks({ ...target, data: corrected });
      await expect(
        actions.saveMdflow(undefined, [rejected]),
      ).rejects.toBeInstanceOf(UnresolvedLessonSavesError);
      actions.setCurrentNode(lesson('lesson-2'));
      await actions.loadMdflow('lesson-2', 'shifu-1');
      actions.setCurrentNode(lesson('lesson-1'));
      await actions.loadMdflow('lesson-1', 'shifu-1');
    });
    expect(mockSaveMdflow).toHaveBeenCalledTimes(1);
    expect(mockRecoverMdflow).not.toHaveBeenCalled();
    expect(result.current.mdflow).toBe(corrected);
    expect(result.current.failedLessonSaves[0]).not.toBe(rejected);

    await act(async () => {
      await result.current.actions.recoverLessonSave(
        result.current.failedLessonSaves[0],
        'retry',
      );
    });
    expect(mockRecoverMdflow.mock.calls).toStrictEqual([
      [{ ...target, base_revision: 9, data: corrected }],
    ]);
    expect(result.current.failedLessonSaves).toEqual([]);
    expect(result.current.actions.hasUnsavedMdflow('lesson-1')).toBe(false);
  });

  it('can recover a rejected write after a background conflict check paused autosave', async () => {
    const write = createDeferred<{ new_revision: number }>();
    mockSaveMdflow.mockReturnValueOnce(write.promise);
    const result = await renderCourse();
    const target = { shifu_bid: 'shifu-1', outline_bid: 'lesson-1' };
    const data = 'Edit also accepted on the server';
    await act(async () => {
      const { actions } = result.current;
      actions.setCurrentNode(lesson('lesson-1'));
      await actions.loadMdflow('lesson-1', 'shifu-1');
    });
    let saving!: Promise<void>;
    act(() => {
      const { actions } = result.current;
      actions.setCurrentMdflow(data);
      saving = actions.saveMdflow({ ...target, data });
      actions.setDraftConflict(true);
      actions.setAutosavePaused(true);
    });
    const caught = saving.catch(error => error);
    await act(async () => {
      write.reject(new Error('Connection lost'));
      await caught;
    });
    expect(result.current.failedLessonSaves[0]?.reason).toBe('failed');
    expect(result.current.autosavePaused).toBe(false);
    mockGetMdflow.mockResolvedValueOnce(data);
    await act(async () => {
      await result.current.actions.recoverLessonSave(
        result.current.failedLessonSaves[0],
        'retry',
      );
    });
    expect(result.current.failedLessonSaves).toEqual([]);
    expect(mockRecoverMdflow).not.toHaveBeenCalled();
  });

  it('does not replay older queued snapshots after recovering the latest edit', async () => {
    const write = createDeferred<{ new_revision: number }>();
    mockSaveMdflow.mockReturnValueOnce(write.promise);
    const consoleError = jest
      .spyOn(console, 'error')
      .mockImplementation(() => {});
    try {
      const result = await renderCourse();
      const target = { shifu_bid: 'shifu-1', outline_bid: 'lesson-1' };
      await act(async () => {
        const { actions } = result.current;
        actions.setCurrentNode(lesson('lesson-1'));
        await actions.loadMdflow('lesson-1', 'shifu-1');
      });
      await act(async () => {
        const { actions } = result.current;
        for (const data of [
          'In-flight edit',
          'First queued edit',
          'Second queued edit',
        ]) {
          actions.setCurrentMdflow(data);
          actions.flushAutoSaveBlocks({ ...target, data });
        }
        actions.setCurrentMdflow('Latest edit');
        actions.setCurrentNode(lesson('lesson-2'));
        write.reject(new Error('Connection lost'));
        await actions.saveMdflow();
      });
      expect(mockSaveMdflow).toHaveBeenCalledTimes(2);
      expect(mockRecoverMdflow).toHaveBeenCalledWith({
        ...target,
        base_revision: 9,
        data: 'Latest edit',
      });
      expect(result.current.failedLessonSaves).toEqual([]);
    } finally {
      consoleError.mockRestore();
    }
  });

  it.each([
    { recovery: 'a strict retry', alreadySaved: false },
    { recovery: 'a readback of an already saved edit', alreadySaved: true },
  ])(
    'keeps a failed outgoing edit through reselection until $recovery',
    async ({ alreadySaved }) => {
      const pending = createDeferred<{ new_revision: number }>();
      mockSaveMdflow.mockReturnValueOnce(pending.promise);
      const result = await renderCourse();
      const target = { shifu_bid: 'shifu-1', outline_bid: 'lesson-1' };
      await act(async () => {
        const { actions } = result.current;
        actions.setCurrentNode(lesson('lesson-1'));
        await actions.loadMdflow('lesson-1', 'shifu-1');
      });

      const consoleError = jest
        .spyOn(console, 'error')
        .mockImplementation(() => {});
      try {
        await act(async () => {
          const { actions } = result.current;
          actions.setCurrentMdflow('Submitted edit');
          actions.flushAutoSaveBlocks({ ...target, data: 'Submitted edit' });
          actions.setCurrentMdflow('Latest local edit');
          actions.setCurrentNode(lesson('lesson-2'));
          await actions.loadMdflow('lesson-2', 'shifu-1');
        });
        await act(async () => {
          const { actions } = result.current;
          actions.setCurrentNode(lesson('lesson-1'));
          const selecting = actions.loadMdflow('lesson-1', 'shifu-1');
          pending.reject(new Error('Connection lost'));
          await selecting;
        });

        const [failure] = result.current.failedLessonSaves;
        expect(failure).toMatchObject({
          outlineId: 'lesson-1',
          reason: 'failed',
        });
        expect(result.current.isMdflowLoaded).toBe(true);
        expect(result.current.mdflow).toBe('Latest local edit');
        await act(async () => {
          const { actions } = result.current;
          await actions.loadMdflow('lesson-1', 'shifu-1');
          await expect(actions.saveMdflow()).rejects.toBeInstanceOf(
            UnresolvedLessonSavesError,
          );
          await expect(actions.saveMdflow()).rejects.toBeInstanceOf(
            UnresolvedLessonSavesError,
          );
          await actions.saveMdflow(undefined, [failure]);
        });
        expect(result.current.failedLessonSaves).toEqual([failure]);
        expect(mockSaveMdflow).toHaveBeenCalledTimes(1);

        if (alreadySaved) {
          mockGetMdflow.mockResolvedValue('Latest local edit');
          mockGetShifuDraftMeta
            .mockResolvedValueOnce({ revision: 9 })
            .mockResolvedValue({ revision: 10 });
          await act(async () => {
            await expect(
              result.current.actions.recoverLessonSave(failure, 'retry'),
            ).rejects.toThrow(
              'The saved revision changed while verifying the lesson',
            );
          });
          expect(result.current.failedLessonSaves).toEqual([failure]);
        }
        await act(async () => {
          await result.current.actions.recoverLessonSave(failure, 'retry');
        });
        if (alreadySaved) {
          expect(mockRecoverMdflow).not.toHaveBeenCalled();
          expect(result.current.baseRevision).toBe(10);
        } else {
          expect(mockRecoverMdflow).toHaveBeenCalledWith({
            ...target,
            data: 'Latest local edit',
            base_revision: 9,
          });
        }
        expect(result.current.failedLessonSaves).toEqual([]);
        expect(result.current.mdflow).toBe('Latest local edit');
        expect(result.current.actions.hasUnsavedMdflow('lesson-1')).toBe(false);
      } finally {
        consoleError.mockRestore();
      }
    },
  );

  it.each([
    'write conflict',
    'new server content',
    'new revision during retry',
  ])(
    'keeps a conflict recoverable until the teacher discards it after %s',
    async scenario => {
      const conflict = Object.assign(new Error('Revision conflict'), {
        code: 4007,
      });
      mockSaveMdflow.mockRejectedValueOnce(
        scenario === 'write conflict' ? conflict : new Error('Connection lost'),
      );
      const consoleError = jest
        .spyOn(console, 'error')
        .mockImplementation(() => {});
      try {
        const result = await renderCourse();
        await act(async () => {
          const { actions } = result.current;
          actions.setCurrentNode(lesson('lesson-1'));
          await actions.loadMdflow('lesson-1', 'shifu-1');
        });
        await act(async () => {
          const { actions } = result.current;
          actions.setCurrentMdflow('Retained edit');
          await actions.autoSaveBlocks();
          actions.setCurrentNode(lesson('lesson-2'));
          await actions.loadMdflow('lesson-2', 'shifu-1');
        });
        if (scenario !== 'write conflict') {
          if (scenario === 'new server content') {
            mockGetMdflow.mockResolvedValueOnce('Newer saved lesson');
          } else {
            mockSaveMdflow.mockRejectedValueOnce(conflict);
          }
          await act(async () => {
            await result.current.actions.recoverLessonSave(
              result.current.failedLessonSaves[0],
              'retry',
            );
          });
        }

        const [failure] = result.current.failedLessonSaves;
        expect(failure.reason).toBe('conflict');
        expect(result.current.actions.getRetainedLessonContent(failure)).toBe(
          'Retained edit',
        );
        expect(mockSaveMdflow).toHaveBeenCalledTimes(
          scenario === 'new revision during retry' ? 2 : 1,
        );

        await act(async () => {
          const { actions } = result.current;
          actions.setCurrentNode(lesson('lesson-1'));
          await actions.loadMdflow('lesson-1', 'shifu-1');
        });
        expect(result.current.mdflow).toBe('Retained edit');
        await act(async () => {
          mockGetMdflow.mockRejectedValueOnce(new Error('Still offline'));
          await expect(
            result.current.actions.recoverLessonSave(failure, 'discard'),
          ).rejects.toThrow('Still offline');
        });
        expect(result.current.mdflow).toBe('Retained edit');
        expect(result.current.failedLessonSaves).toEqual([failure]);

        await act(async () => {
          mockGetMdflow.mockResolvedValueOnce('Newer saved lesson');
          await result.current.actions.recoverLessonSave(failure, 'discard');
        });
        expect(result.current.mdflow).toBe('Newer saved lesson');
        expect(result.current.failedLessonSaves).toEqual([]);
        expect(result.current.actions.hasUnsavedMdflow('lesson-1')).toBe(false);
      } finally {
        consoleError.mockRestore();
      }
    },
  );

  it('keeps the retained edit when discard reads a body from a different revision', async () => {
    const conflict = Object.assign(new Error('Revision conflict'), {
      code: 4007,
    });
    mockSaveMdflow.mockRejectedValueOnce(conflict);
    const result = await renderCourse();
    const target = { shifu_bid: 'shifu-1', outline_bid: 'lesson-1' };
    await act(async () => {
      const { actions } = result.current;
      actions.setCurrentNode(lesson('lesson-1'));
      await actions.loadMdflow('lesson-1', 'shifu-1');
    });
    await act(async () => {
      const { actions } = result.current;
      actions.setCurrentMdflow('Retained local edit');
      await actions.saveMdflow({
        ...target,
        data: 'Retained local edit',
      });
    });
    const [failure] = result.current.failedLessonSaves;
    mockGetShifuDraftMeta
      .mockResolvedValueOnce({ revision: 9 })
      .mockResolvedValueOnce({ revision: 10 });
    mockGetMdflow.mockResolvedValueOnce('Draft changed during the read');
    await act(async () => {
      await expect(
        result.current.actions.recoverLessonSave(failure, 'discard'),
      ).rejects.toThrow('The saved revision changed while loading the lesson');
    });
    expect(result.current.failedLessonSaves).toEqual([failure]);
    expect(result.current.mdflow).toBe('Retained local edit');

    mockGetShifuDraftMeta.mockResolvedValue({ revision: 10 });
    mockGetMdflow.mockResolvedValueOnce('Stable saved body');
    await act(async () => {
      await result.current.actions.recoverLessonSave(failure, 'discard');
    });
    expect(result.current.mdflow).toBe('Stable saved body');
    expect(result.current.baseRevision).toBe(10);
    expect(result.current.failedLessonSaves).toEqual([]);

    await act(async () => {
      const { actions } = result.current;
      actions.setCurrentMdflow('New edit');
      await actions.saveMdflow({ ...target, data: 'New edit' });
    });
    expect(mockSaveMdflow).toHaveBeenLastCalledWith({
      ...target,
      data: 'New edit',
      base_revision: 10,
    });
  });

  it('waits for an in-flight autosave and saves a subsequent edit with the returned revision', async () => {
    const pending = createDeferred<{ new_revision: number }>();
    mockSaveMdflow.mockReturnValueOnce(pending.promise);
    const result = await renderCourse();
    await act(async () => {
      result.current.actions.setCurrentNode(lesson('lesson-1'));
      await result.current.actions.loadMdflow('lesson-1', 'shifu-1');
    });
    let save: Promise<void>;
    await act(async () => {
      result.current.actions.setCurrentMdflow('Autosaved edit');
      result.current.actions.flushAutoSaveBlocks({
        shifu_bid: 'shifu-1',
        outline_bid: 'lesson-1',
        data: 'Autosaved edit',
      });
      result.current.actions.setCurrentMdflow('Saved lesson content');
      save = result.current.actions.saveMdflow();
    });
    expect(mockSaveMdflow).toHaveBeenCalledTimes(1);
    await act(async () => {
      pending.resolve({ new_revision: 9 });
      await save;
    });
    expect(mockSaveMdflow).toHaveBeenLastCalledWith({
      shifu_bid: 'shifu-1',
      outline_bid: 'lesson-1',
      data: 'Saved lesson content',
      base_revision: 9,
    });
  });

  it('drains queued lesson saves before restoring and blocks saves until the restored body reloads', async () => {
    const first = createDeferred<{ new_revision: number }>();
    const second = createDeferred<{ new_revision: number }>();
    const restore = createDeferred<{
      restored: boolean;
      new_revision: number;
    }>();
    mockSaveMdflow
      .mockReturnValueOnce(first.promise)
      .mockReturnValueOnce(second.promise);
    mockRestoreMdflowHistory.mockReturnValueOnce(restore.promise);
    const result = await renderCourse();
    const snapshot = { shifu_bid: 'shifu-1', outline_bid: 'lesson-1' };
    await act(async () => {
      result.current.actions.setCurrentNode(lesson('lesson-1'));
      await result.current.actions.loadMdflow('lesson-1', 'shifu-1');
    });
    let restoring!: ReturnType<
      typeof result.current.actions.restoreMdflowHistory
    >;
    act(() => {
      const { actions } = result.current;
      actions.setCurrentMdflow('First edit');
      actions.flushAutoSaveBlocks({ ...snapshot, data: 'First edit' });
      actions.setCurrentMdflow('Queued edit');
      actions.flushAutoSaveBlocks({ ...snapshot, data: 'Queued edit' });
      restoring = actions.restoreMdflowHistory('shifu-1', 'lesson-1', 4);
    });
    expect(mockRestoreMdflowHistory).not.toHaveBeenCalled();
    await act(async () => {
      first.resolve({ new_revision: 10 });
    });
    expect(mockSaveMdflow).toHaveBeenCalledTimes(2);
    expect(mockRestoreMdflowHistory).not.toHaveBeenCalled();

    await act(async () => {
      second.resolve({ new_revision: 11 });
    });
    expect(mockRestoreMdflowHistory).toHaveBeenCalledWith({
      ...snapshot,
      version_id: 4,
      base_revision: 11,
    });
    await act(async () => {
      await result.current.actions.saveMdflow();
      restore.resolve({ restored: true, new_revision: 12 });
      await restoring;
      await result.current.actions.saveMdflow();
    });
    expect(mockSaveMdflow).toHaveBeenCalledTimes(2);
    expect(result.current.isMdflowLoaded).toBe(false);

    mockGetMdflowDraft.mockResolvedValueOnce(
      loadedDraft('Restored content', 12),
    );
    await act(async () => {
      await result.current.actions.loadMdflow('lesson-1', 'shifu-1');
    });
    expect(result.current.mdflow).toBe('Restored content');
    expect(result.current.baseRevision).toBe(12);
  });

  const loadLesson = async () => {
    const result = await renderCourse();
    await act(async () => {
      result.current.actions.setCurrentNode(lesson('lesson-1'));
      await result.current.actions.loadMdflow('lesson-1', 'shifu-1');
    });
    return result;
  };

  it('saves a cleared lesson against the loaded revision before a course action', async () => {
    const result = await loadLesson();
    await act(async () => {
      result.current.actions.setCurrentMdflow('');
    });
    await act(async () => {
      await result.current.actions.saveMdflow();
    });
    expect(mockSaveMdflow).toHaveBeenCalledWith({
      shifu_bid: 'shifu-1',
      outline_bid: 'lesson-1',
      data: '',
      base_revision: 8,
    });
  });

  it('keeps the loaded revision when later metadata reports a newer one', async () => {
    const result = await loadLesson();
    await act(async () => {
      await result.current.actions.loadDraftMeta('shifu-1', 'lesson-1');
    });
    expect(result.current.latestDraftMeta?.revision).toBe(9);
    await act(async () => {
      result.current.actions.setCurrentMdflow('My edit');
    });
    await act(async () => {
      await result.current.actions.saveMdflow();
    });
    expect(mockSaveMdflow).toHaveBeenCalledWith(
      expect.objectContaining({ base_revision: 8 }),
    );
  });

  it.each([
    ['missing', undefined],
    ['null', null],
    ['a string', '8'],
    ['fractional', 8.5],
    ['negative', -1],
  ])(
    'blocks saves and history restores when the draft revision is %s',
    async (_label, revision) => {
      mockGetMdflowDraft.mockResolvedValue({ content: 'Body', revision });
      const consoleError = jest
        .spyOn(console, 'error')
        .mockImplementation(() => {});
      try {
        const result = await loadLesson();
        await act(async () => {
          result.current.actions.setCurrentMdflow('My edit');
          await result.current.actions.saveMdflow();
          await result.current.actions.restoreMdflowHistory(
            'shifu-1',
            'lesson-1',
            4,
          );
        });
        expect(result.current.isMdflowLoaded).toBe(false);
        expect(result.current.mdflow).not.toBe('Body');
        expect(result.current.baseRevision).toBeNull();
        expect(result.current.error).toBe('Failed to load lesson content');
        expect(mockSaveMdflow).not.toHaveBeenCalled();
        expect(mockRestoreMdflowHistory).not.toHaveBeenCalled();
      } finally {
        consoleError.mockRestore();
      }
    },
  );

  it('only restores the loaded lesson and accepts revision zero', async () => {
    mockGetMdflowDraft.mockResolvedValue(loadedDraft('First draft', 0));
    const result = await loadLesson();
    await act(async () => {
      const { restoreMdflowHistory } = result.current.actions;
      await restoreMdflowHistory('shifu-1', 'lesson-2', 4);
      await restoreMdflowHistory('shifu-2', 'lesson-1', 4);
      await restoreMdflowHistory('shifu-1', 'lesson-1', 4);
    });
    expect(mockRestoreMdflowHistory).toHaveBeenCalledTimes(1);
    expect(mockRestoreMdflowHistory).toHaveBeenCalledWith({
      shifu_bid: 'shifu-1',
      outline_bid: 'lesson-1',
      version_id: 4,
      base_revision: 0,
    });
  });

  it('keeps the loaded revision when a restore changes nothing', async () => {
    mockRestoreMdflowHistory.mockResolvedValue({
      restored: false,
      new_revision: 12,
    });
    const result = await loadLesson();
    await act(async () => {
      await result.current.actions.restoreMdflowHistory(
        'shifu-1',
        'lesson-1',
        4,
      );
    });
    expect(result.current.baseRevision).toBe(8);
  });
});

describe('useShifu draft meta handling', () => {
  beforeEach(() => {
    mockSaveMdflow.mockReset();
    mockGetShifuDraftMeta.mockReset();
    mockGetShifuDetail.mockReset().mockResolvedValue({ bid: 'shifu-1' });
    mockCreateOutline.mockReset();
    mockTrackEvent.mockReset();
  });

  it('loads draft meta without browser timezone', async () => {
    mockGetShifuDraftMeta.mockResolvedValue({
      revision: 2,
      updated_at: '2026-06-30T05:37:42Z',
      updated_user: null,
    });

    const { result } = renderHook(() => useShifu(), { wrapper });
    await act(async () => {
      await result.current.actions.loadShifu('shifu-1');
    });

    await act(async () => {
      result.current.actions.setCurrentNode({
        bid: 'lesson-1',
        depth: 1,
      } as any);
      await result.current.actions.loadDraftMeta('shifu-1', 'lesson-1');
    });

    expect(mockGetShifuDraftMeta).toHaveBeenCalledWith({
      shifu_bid: 'shifu-1',
      outline_bid: 'lesson-1',
    });
    expect(result.current.latestDraftMeta?.updated_at).toBe(
      '2026-06-30T05:37:42Z',
    );
  });

  it('does not clear current draft meta when a stale outline request fails', async () => {
    const consoleErrorSpy = jest
      .spyOn(console, 'error')
      .mockImplementation(() => undefined);
    const lessonOneDraftMeta = createDeferred<unknown>();
    mockGetShifuDraftMeta.mockImplementation(({ outline_bid }) => {
      if (outline_bid === 'lesson-1') {
        return lessonOneDraftMeta.promise;
      }
      return Promise.resolve({
        revision: 3,
        updated_at: '2026-06-30T06:37:42Z',
        updated_user: null,
      });
    });

    const { result } = renderHook(() => useShifu(), { wrapper });
    await act(async () => {
      await result.current.actions.loadShifu('shifu-1');
    });

    let lessonOnePromise: Promise<unknown> | null = null;
    await act(async () => {
      result.current.actions.setCurrentNode({
        bid: 'lesson-1',
        depth: 1,
      } as any);
      lessonOnePromise = result.current.actions.loadDraftMeta(
        'shifu-1',
        'lesson-1',
      );
    });

    await act(async () => {
      result.current.actions.setCurrentNode({
        bid: 'lesson-2',
        depth: 1,
      } as any);
      await result.current.actions.loadDraftMeta('shifu-1', 'lesson-2');
    });

    expect(result.current.latestDraftMeta?.revision).toBe(3);

    await act(async () => {
      lessonOneDraftMeta.reject(new Error('stale failure'));
      await lessonOnePromise;
    });

    expect(result.current.latestDraftMeta?.revision).toBe(3);
    expect(consoleErrorSpy).toHaveBeenCalledWith(
      'Failed to load draft meta',
      expect.any(Error),
    );
    consoleErrorSpy.mockRestore();
  });
});

describe('useShifu outline-create analytics producers', () => {
  const creatorPaths = [
    'addRootOutline',
    'addSubOutline',
    'addSiblingOutline',
    'createChapter',
    'createOutline',
  ] as const;

  beforeEach(() => {
    jest.clearAllMocks();
    mockGetShifuDetail.mockResolvedValue({
      bid: 'course-1',
      name: 'Private course name',
      readonly: false,
    });
  });

  afterEach(() => {
    jest.restoreAllMocks();
  });

  const prepareCreatorPath = async (
    path: (typeof creatorPaths)[number],
    result: { current: ReturnType<typeof useShifu> },
    learningPermission?: LearningPermission,
  ) => {
    const settings = {
      name: 'Private outline name',
      ...(learningPermission && { learningPermission }),
      isHidden: false,
      // A legacy caller's extra prompt field must never reach the API.
      systemPrompt: 'Private legacy system prompt',
    } as const;

    if (path === 'addRootOutline') {
      return {
        parentBid: '',
        invoke: () => result.current.actions.addRootOutline(settings),
      };
    }

    if (path === 'createChapter') {
      const placeholder = {
        id: 'new_chapter',
        bid: 'new_chapter',
        parent_bid: '',
        name: 'Private outline name',
        position: '',
        depth: 0,
        children: [],
      };
      act(() => result.current.actions.setChapters([placeholder]));
      return {
        parentBid: '',
        invoke: () => result.current.actions.createChapter(placeholder),
      };
    }

    const lesson = {
      id: path === 'createOutline' ? 'new_lesson' : 'lesson-1',
      bid: path === 'createOutline' ? 'new_lesson' : 'lesson-1',
      parent_bid: 'chapter-1',
      name: 'Private outline name',
      position: '',
      depth: 1,
      children: [],
    };
    const parent = {
      id: 'chapter-1',
      bid: 'chapter-1',
      parent_bid: '',
      name: 'Private chapter name',
      position: '',
      depth: 0,
      children: [lesson],
    };
    act(() => result.current.actions.setChapters([parent]));

    if (path === 'addSubOutline') {
      return {
        parentBid: 'chapter-1',
        invoke: () => result.current.actions.addSubOutline(parent, settings),
      };
    }
    if (path === 'addSiblingOutline') {
      return {
        parentBid: 'chapter-1',
        invoke: () =>
          result.current.actions.addSiblingOutline(lesson, settings),
      };
    }
    return {
      parentBid: 'chapter-1',
      invoke: () => result.current.actions.createOutline(lesson),
    };
  };

  it.each(creatorPaths)(
    '%s emits only after success with the server-issued outline BID',
    async path => {
      const createdOutline = createDeferred<{
        bid: string;
        name: string;
        type: LearningPermission;
        is_hidden: boolean;
      }>();
      mockCreateOutline.mockReturnValue(createdOutline.promise);
      const { result } = renderHook(() => useShifu(), { wrapper });

      await act(async () => {
        await result.current.actions.loadShifu('course-1');
      });
      const { invoke, parentBid } = await prepareCreatorPath(path, result);

      let operation!: Promise<unknown>;
      act(() => {
        operation = invoke();
      });

      expect(mockCreateOutline).toHaveBeenCalledTimes(1);
      expect(mockCreateOutline.mock.calls[0][0]).not.toHaveProperty('type');
      expect(mockCreateOutline.mock.calls[0][0]).not.toHaveProperty(
        'system_prompt',
      );
      expect(mockTrackEvent).not.toHaveBeenCalled();

      await act(async () => {
        createdOutline.resolve({
          bid: 'server-outline-1',
          name: 'Private outline name',
          type: 'normal',
          is_hidden: true,
        });
        await operation;
      });

      expect(result.current.cataData['server-outline-1']).toEqual(
        expect.objectContaining({ type: 'normal', is_hidden: true }),
      );
      const createdNode = result.current.chapters
        .flatMap(chapter => [chapter, ...(chapter.children || [])])
        .find(outline => outline.bid === 'server-outline-1');
      expect(createdNode).toEqual(
        expect.objectContaining({ type: 'normal', is_hidden: true }),
      );
      expect(mockTrackEvent).toHaveBeenCalledTimes(1);
      expect(mockTrackEvent).toHaveBeenCalledWith('creator_outline_create', {
        shifu_bid: 'course-1',
        outline_bid: 'server-outline-1',
        parent_bid: parentBid,
      });
      expect(mockTrackEvent.mock.calls[0][1]).not.toHaveProperty('name');
      expect(mockTrackEvent.mock.calls[0][1]).not.toHaveProperty('description');
      expect(mockTrackEvent.mock.calls[0][1]).not.toHaveProperty(
        'system_prompt',
      );
    },
  );

  it.each(creatorPaths)(
    '%s emits nothing when outline creation fails',
    async path => {
      const consoleErrorSpy = jest
        .spyOn(console, 'error')
        .mockImplementation(() => undefined);
      const createdOutline = createDeferred<{
        bid: string;
        name: string;
      }>();
      mockCreateOutline.mockReturnValue(createdOutline.promise);
      const { result } = renderHook(() => useShifu(), { wrapper });

      await act(async () => {
        await result.current.actions.loadShifu('course-1');
      });
      const { invoke } = await prepareCreatorPath(path, result);

      let operation!: Promise<unknown>;
      act(() => {
        operation = invoke();
      });
      const observedOperation = operation.catch(() => undefined);

      await act(async () => {
        createdOutline.reject(new Error('Private API error'));
        await observedOperation;
      });

      expect(mockCreateOutline).toHaveBeenCalledTimes(1);
      expect(mockTrackEvent).not.toHaveBeenCalled();
      expect(consoleErrorSpy).toHaveBeenCalled();
    },
  );
  it.each(
    (['addSubOutline', 'addSiblingOutline'] as const).flatMap(path =>
      (['guest', 'trial', 'normal'] as const).map(permission => ({
        path,
        permission,
      })),
    ),
  )(
    'preserves an explicit $permission selection in $path',
    async ({ path, permission }) => {
      mockCreateOutline.mockResolvedValue({
        bid: 'server-outline-1',
        name: 'Private outline name',
        type: permission,
        is_hidden: false,
      });
      const { result } = renderHook(() => useShifu(), { wrapper });
      await act(async () => {
        await result.current.actions.loadShifu('course-1');
      });
      const { invoke } = await prepareCreatorPath(path, result, permission);

      await act(async () => {
        await invoke();
      });

      expect(mockCreateOutline).toHaveBeenCalledWith(
        expect.objectContaining({ type: permission }),
      );
      expect(result.current.cataData['server-outline-1'].type).toBe(permission);
    },
  );

  it('keeps new chapter and lesson placeholders without an assigned permission', () => {
    const { result } = renderHook(() => useShifu(), { wrapper });
    act(() => result.current.actions.insertPlaceholderChapter());
    expect(result.current.chapters[0]).not.toHaveProperty('type');
    expect(result.current.cataData.new_chapter).not.toHaveProperty('type');

    const chapter = {
      id: 'chapter-1',
      bid: 'chapter-1',
      children: [],
      depth: 0,
    };
    act(() => result.current.actions.setChapters([chapter]));
    act(() => result.current.actions.insertPlaceholderLesson(chapter));
    expect(result.current.chapters[0].children?.[0]).not.toHaveProperty('type');
    expect(result.current.cataData.new_lesson).not.toHaveProperty('type');
  });
  it('lets the backend default a legacy sibling creation and uses its returned settings', async () => {
    mockCreateOutline.mockResolvedValue({
      bid: 'server-outline-1',
      name: 'Private outline name',
      type: 'trial',
      is_hidden: true,
    });
    const { result } = renderHook(() => useShifu(), { wrapper });
    await act(async () => {
      await result.current.actions.loadShifu('course-1');
    });
    const placeholder = {
      id: 'new_chapter',
      bid: 'new_chapter',
      name: 'Private outline name',
      parent_bid: 'chapter-1',
      children: [],
      depth: 1,
    };
    const chapter = {
      id: 'chapter-1',
      bid: 'chapter-1',
      children: [placeholder],
      depth: 0,
    };
    act(() => result.current.actions.setChapters([chapter]));
    await act(async () => {
      await result.current.actions.createSiblingUnit(placeholder);
    });

    expect(mockCreateOutline.mock.calls[0][0]).not.toHaveProperty('type');
    expect(result.current.chapters[0].children?.[0]).toEqual(
      expect.objectContaining({
        bid: 'server-outline-1',
        type: 'trial',
        is_hidden: true,
      }),
    );
    expect(result.current.cataData['server-outline-1']).toEqual(
      expect.objectContaining({ type: 'trial', is_hidden: true }),
    );
  });
});

describe('useShifu memory definition requests', () => {
  beforeEach(() => {
    localStorage.clear();
    mockGetProfileItemDefinitions.mockReset();
    mockGetProfileVariableUsage.mockReset();
  });

  it('omits the retired type filter while preserving scope, visibility and caching', async () => {
    mockGetProfileItemDefinitions.mockResolvedValue([
      {
        profile_id: 'system-1',
        profile_key: 'sys_user_nickname',
        profile_scope: 'system',
        profile_remark: 'Nickname',
        profile_type: 'text',
      },
      {
        profile_id: 'question-1',
        profile_key: 'What would you like to learn?',
        profile_scope: 'user',
        profile_type: 'text',
        is_hidden: false,
      },
      {
        profile_id: 'legacy-1',
        profile_key: 'legacy_key',
        profile_scope: 'user',
        profile_type: 'text',
        is_hidden: true,
      },
    ]);
    mockGetProfileVariableUsage.mockResolvedValue({
      used_keys: ['What would you like to learn?'],
      unused_keys: ['legacy_key'],
    });
    const { result } = renderHook(() => useShifu(), { wrapper });

    await act(async () => {
      await result.current.actions.refreshProfileDefinitions('course-memory');
    });

    expect(mockGetProfileItemDefinitions).toHaveBeenCalledWith({
      parent_id: 'course-memory',
    });
    expect(result.current.variables).toEqual([
      'What would you like to learn?',
      'legacy_key',
    ]);
    expect(result.current.systemVariables).toEqual([
      { name: 'sys_user_nickname', label: 'Nickname' },
    ]);
    expect(result.current.hiddenVariables).toEqual(['legacy_key']);
    expect(result.current.unusedVariables).toEqual(['legacy_key']);

    await act(async () => {
      await result.current.actions.refreshProfileDefinitions('course-memory');
    });

    expect(mockGetProfileItemDefinitions).toHaveBeenCalledTimes(1);
    expect(mockGetProfileVariableUsage).toHaveBeenCalledTimes(1);
  });
});

describe('useShifu remote course sync', () => {
  const remoteLesson = (bid: string, name = bid) => ({
    bid,
    name,
    type: 'trial',
    is_hidden: false,
    children: [],
  });
  const remoteTree = (lessons = [remoteLesson('lesson-1', 'Intro')]) => [
    {
      bid: 'chapter-1',
      name: 'Chapter 1',
      type: 'trial',
      is_hidden: false,
      children: lessons,
    },
  ];
  let revision = 21;

  beforeEach(() => {
    revision = 21;
    mockTrackEvent.mockReset();
    mockGetMdflowDraft.mockReset().mockResolvedValue(loadedDraft());
    mockGetShifuDraftMeta
      .mockReset()
      .mockImplementation(async () => ({ revision }));
    mockGetShifuDetail
      .mockReset()
      .mockResolvedValue({ bid: 'shifu-1', name: 'Course' });
    mockGetShifuOutlineTree.mockReset().mockResolvedValue(remoteTree());
    mockGetProfileItemDefinitions.mockReset().mockResolvedValue([]);
    mockGetProfileVariableUsage.mockReset().mockResolvedValue({});
  });

  // Load the course and let the first sync record the on-screen baseline.
  const renderSyncedCourse = async () => {
    const hook = renderHook(() => useShifu(), { wrapper });
    await act(async () => {
      await hook.result.current.actions.loadChapters('shifu-1');
    });
    await act(async () => {
      await hook.result.current.actions.syncCourseFromRemote('shifu-1');
    });
    mockGetShifuDetail.mockClear();
    mockGetShifuOutlineTree.mockClear();
    mockTrackEvent.mockClear();
    return hook.result;
  };

  const syncRemoteWrite = async (
    result: Awaited<ReturnType<typeof renderSyncedCourse>>,
  ) => {
    revision += 1;
    await act(async () => {
      await result.current.actions.syncCourseFromRemote('shifu-1');
    });
  };

  it('only reads the course-level revision while nothing changed', async () => {
    const result = await renderSyncedCourse();

    await act(async () => {
      await result.current.actions.syncCourseFromRemote('shifu-1');
    });

    expect(mockGetShifuDraftMeta).toHaveBeenLastCalledWith({
      shifu_bid: 'shifu-1',
    });
    expect(mockGetShifuDetail).not.toHaveBeenCalled();
    expect(mockGetShifuOutlineTree).not.toHaveBeenCalled();
    expect(result.current.latestDraftMeta).toBeNull();
  });

  it('applies remote course settings and outline changes while keeping the lesson draft', async () => {
    const result = await renderSyncedCourse();
    expect(result.current.currentNode?.bid).toBe('lesson-1');
    const loadsBefore = mockGetMdflowDraft.mock.calls.length;
    mockGetShifuDetail.mockResolvedValue({
      bid: 'shifu-1',
      name: 'Renamed course',
      system_prompt: 'New course prompt',
    });
    mockGetShifuOutlineTree.mockResolvedValue(
      remoteTree([
        remoteLesson('lesson-1', 'Intro renamed'),
        remoteLesson('lesson-2'),
      ]),
    );

    await syncRemoteWrite(result);

    expect(result.current.currentShifu).toMatchObject({
      name: 'Renamed course',
      system_prompt: 'New course prompt',
    });
    expect(
      result.current.chapters[0].children?.map(child => child.name),
    ).toEqual(['Intro renamed', 'lesson-2']);
    expect(result.current.cataData['lesson-2']?.name).toBe('lesson-2');
    expect(result.current.currentNode?.name).toBe('Intro renamed');
    expect(result.current.mdflow).toBe('Saved lesson content');
    expect(mockGetMdflowDraft.mock.calls.length).toBe(loadsBefore);
  });

  it('keeps folded chapters folded when the tree is replaced', async () => {
    const result = await renderSyncedCourse();
    act(() => {
      result.current.actions.setChapters([
        { ...result.current.chapters[0], collapsed: true },
      ]);
    });
    mockGetShifuOutlineTree.mockResolvedValue(
      remoteTree([remoteLesson('lesson-1', 'Intro'), remoteLesson('lesson-2')]),
    );

    await syncRemoteWrite(result);

    expect(result.current.chapters[0].children).toHaveLength(2);
    expect(result.current.chapters[0].collapsed).toBe(true);
  });

  it('keeps object identity when the write changed nothing on screen', async () => {
    const result = await renderSyncedCourse();
    const chapters = result.current.chapters;
    const shifu = result.current.currentShifu;

    await syncRemoteWrite(result);

    expect(mockGetShifuOutlineTree).toHaveBeenCalledTimes(1);
    expect(result.current.chapters).toBe(chapters);
    expect(result.current.currentShifu).toBe(shifu);
  });

  it('waits for an inline outline edit to finish, then applies the change', async () => {
    const result = await renderSyncedCourse();
    mockGetShifuOutlineTree.mockResolvedValue(
      remoteTree([remoteLesson('lesson-1', 'Intro renamed')]),
    );
    act(() => {
      result.current.actions.setFocusId('lesson-1');
    });

    await syncRemoteWrite(result);
    expect(mockGetShifuOutlineTree).not.toHaveBeenCalled();

    act(() => {
      result.current.actions.setFocusId('');
    });
    await act(async () => {
      await result.current.actions.syncCourseFromRemote('shifu-1');
    });
    expect(result.current.chapters[0].children?.[0].name).toBe('Intro renamed');
  });

  it('clears the selection when the selected lesson was deleted elsewhere', async () => {
    const result = await renderSyncedCourse();
    mockGetShifuOutlineTree.mockResolvedValue(remoteTree([]));

    await syncRemoteWrite(result);

    expect(result.current.currentNode).toBeNull();
    expect(result.current.chapters[0].children).toEqual([]);
  });

  it('keeps unsaved text visible when the selected lesson was deleted elsewhere', async () => {
    const result = await renderSyncedCourse();
    act(() => {
      result.current.actions.setCurrentMdflow('Unsaved edit');
    });
    result.current.actions.cancelAutoSaveBlocks();
    mockGetShifuOutlineTree.mockResolvedValue(remoteTree([]));

    await syncRemoteWrite(result);

    expect(result.current.currentNode?.bid).toBe('lesson-1');
    expect(result.current.mdflow).toBe('Unsaved edit');
  });
  it('applies a write that landed between the initial load and the first sync', async () => {
    const hook = renderHook(() => useShifu(), { wrapper });
    await act(async () => {
      await hook.result.current.actions.loadChapters('shifu-1');
    });
    // The skill writes after the editor loaded but before its first check.
    revision += 1;
    mockGetShifuOutlineTree.mockResolvedValue(
      remoteTree([remoteLesson('lesson-1', 'Written during load')]),
    );

    await act(async () => {
      await hook.result.current.actions.syncCourseFromRemote('shifu-1');
    });

    expect(hook.result.current.chapters[0].children?.[0].name).toBe(
      'Written during load',
    );
  });

  it('retries the first reconciliation when the initial load is still running', async () => {
    const hook = renderHook(() => useShifu(), { wrapper });
    const tree = createDeferred<unknown>();
    mockGetShifuOutlineTree.mockReturnValueOnce(tree.promise);
    let loading!: Promise<void>;
    act(() => {
      loading = hook.result.current.actions.loadChapters('shifu-1');
    });
    await act(async () => {
      await hook.result.current.actions.syncCourseFromRemote('shifu-1');
    });
    expect(mockGetShifuDetail).toHaveBeenCalledTimes(1);

    await act(async () => {
      tree.resolve(remoteTree());
      await loading;
    });
    mockGetShifuOutlineTree.mockResolvedValue(
      remoteTree([remoteLesson('lesson-1', 'Intro renamed')]),
    );
    await act(async () => {
      await hook.result.current.actions.syncCourseFromRemote('shifu-1');
    });
    expect(hook.result.current.chapters[0].children?.[0].name).toBe(
      'Intro renamed',
    );
  });

  it('applies a remote revert of a lesson renamed in local settings', async () => {
    const result = await renderSyncedCourse();
    // Lesson settings saves update only the sidebar metadata map.
    await act(async () => {
      await result.current.actions.updateOutline('lesson-1', {
        ...result.current.chapters[0].children![0],
        name: 'Welcome',
      });
    });
    expect(result.current.cataData['lesson-1']?.name).toBe('Welcome');

    // Another tab restores the original name the tree still holds.
    await syncRemoteWrite(result);

    expect(mockGetShifuOutlineTree).toHaveBeenCalledTimes(1);
    expect(result.current.cataData['lesson-1']?.name).toBe('Intro');
  });

  it('refreshes the selected outline when it moves without other changes', async () => {
    const result = await renderSyncedCourse();
    expect(result.current.currentNode).toMatchObject({
      bid: 'lesson-1',
      depth: 1,
    });
    // Another editor moves the lesson to the top level, unchanged otherwise.
    mockGetShifuOutlineTree.mockResolvedValue([
      ...remoteTree([]),
      remoteLesson('lesson-1', 'Intro'),
    ]);

    await syncRemoteWrite(result);

    expect(result.current.currentNode).toMatchObject({
      bid: 'lesson-1',
      depth: 0,
      parent_bid: '',
    });
  });

  describe('creator_course_remote_change_applied', () => {
    it('reports which areas changed with only allowlisted fields', async () => {
      const result = await renderSyncedCourse();
      mockGetShifuDetail.mockResolvedValue({
        bid: 'shifu-1',
        name: 'Renamed course',
        system_prompt: 'Secret prompt text',
      });

      await syncRemoteWrite(result);

      expect(mockTrackEvent).toHaveBeenCalledTimes(1);
      expect(mockTrackEvent).toHaveBeenCalledWith(
        'creator_course_remote_change_applied',
        {
          shifu_bid: 'shifu-1',
          course_settings_changed: true,
          outline_changed: false,
          selection_cleared: false,
        },
      );
      const payload = JSON.stringify(mockTrackEvent.mock.calls[0][1]);
      expect(payload).not.toContain('Renamed course');
      expect(payload).not.toContain('Secret prompt text');
      expect(payload).not.toContain('Intro');
    });

    it('marks a cleared selection when the open lesson was deleted', async () => {
      const result = await renderSyncedCourse();
      mockGetShifuOutlineTree.mockResolvedValue(remoteTree([]));

      await syncRemoteWrite(result);

      expect(mockTrackEvent).toHaveBeenCalledWith(
        'creator_course_remote_change_applied',
        expect.objectContaining({
          outline_changed: true,
          selection_cleared: true,
        }),
      );
    });

    it('is not sent for the baseline, an unchanged revision, or a write that changed nothing on screen', async () => {
      const result = await renderSyncedCourse();
      await act(async () => {
        await result.current.actions.syncCourseFromRemote('shifu-1');
      });
      await syncRemoteWrite(result);

      expect(mockTrackEvent).not.toHaveBeenCalled();
    });

    it('is sent once for a revision applied after a skipped attempt', async () => {
      const result = await renderSyncedCourse();
      mockGetShifuOutlineTree.mockResolvedValue(
        remoteTree([remoteLesson('lesson-1', 'Intro renamed')]),
      );
      act(() => {
        result.current.actions.setFocusId('lesson-1');
      });
      await syncRemoteWrite(result);
      expect(mockTrackEvent).not.toHaveBeenCalled();

      act(() => {
        result.current.actions.setFocusId('');
      });
      for (let i = 0; i < 2; i += 1) {
        await act(async () => {
          await result.current.actions.syncCourseFromRemote('shifu-1');
        });
      }
      expect(mockTrackEvent).toHaveBeenCalledTimes(1);
    });

    it('still applies the change when tracking throws', async () => {
      const result = await renderSyncedCourse();
      mockTrackEvent.mockImplementation(() => {
        throw new Error('tracking unavailable');
      });
      mockGetShifuOutlineTree.mockResolvedValue(
        remoteTree([remoteLesson('lesson-1', 'Intro renamed')]),
      );

      await syncRemoteWrite(result);

      expect(result.current.chapters[0].children?.[0].name).toBe(
        'Intro renamed',
      );
    });
  });
});
