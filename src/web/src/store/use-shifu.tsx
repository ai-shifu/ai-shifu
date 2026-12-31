'use client';

import {
  Shifu,
  ShifuContextType,
  Outline,
  ProfileItem,
  SaveBlockListResult,
  ApiResponse,
  ReorderOutlineItemDto,
  BlockDTO,
  ModelOption,
  SaveMdflowPayload,
  LessonCreationSettings,
  DraftMeta,
  MdflowDraft,
  MdflowHistoryItem,
  MdflowHistoryListResult,
  MdflowHistoryVersionDetail,
  MdflowHistoryRestoreResult,
  LoadMdflowOptions,
  FailedLessonSave,
} from '../types/shifu';
import api from '@/api';
import { debounce } from 'lodash';
import { getBrowserTimeZone } from '@/lib/browser-timezone';
import { normalizeShifuDetail } from '@/lib/shifu-normalize';
import { normalizeModelOptions } from '@/lib/model-options';
import {
  createContext,
  ReactElement,
  ReactNode,
  useContext,
  useState,
  useCallback,
  useRef,
} from 'react';
import {
  readStoredDebugVariableValues,
  selectDebugVariableValues,
  mergeStoredDebugVariableValues,
} from '@/components/lesson-debug/debug-variable-storage';
import type {
  DebugSessionPreparation,
  StoredDebugVariableValues,
} from '@/types/debug-session';
import { useTracking } from '@/hooks/use-tracking';
import { getTrackingIdentityGeneration } from '@/lib/tracking';
import {
  buildOutlineCreateAnalytics,
  OUTLINE_CREATE_EVENT,
  COURSE_REMOTE_CHANGE_APPLIED_EVENT,
  buildCourseRemoteChangeAnalytics,
} from './shifu-analytics';

interface LessonDraft {
  shifuId: string;
  outlineId: string;
  lessonName: string;
  content: string;
  persisted: string | undefined;
  revision: number | null;
  recoveryGeneration: number;
  conflicted: boolean;
  loaded: boolean;
  loading: boolean;
  queuedSaveCleanups: Set<() => void>;
}

export class UnresolvedLessonSavesError extends Error {
  constructor(readonly failures: FailedLessonSave[]) {
    super('Some lesson edits have not been saved');
  }
}

const RESERVED_PROFILE_KEY_CODE = 4022;

const isDraftRevision = (value: unknown): value is number =>
  typeof value === 'number' && Number.isInteger(value) && value >= 0;

const updateLessonDraftConflict = (draft: LessonDraft, conflicted: boolean) => {
  draft.conflicted = conflicted;
  if (conflicted) {
    for (const cleanup of draft.queuedSaveCleanups) {
      cleanup();
    }
    draft.queuedSaveCleanups.clear();
  }
};

const ShifuContext = createContext<ShifuContextType | undefined>(undefined);
const PROFILE_CACHE_TTL = 5000; // 5s
const HIDDEN_STORAGE_PREFIX = 'hidden_profile_variables';
const HIDE_MODE_STORAGE_PREFIX = 'hidden_profile_variables_mode';

const buildHiddenStorageKey = (shifuId?: string) =>
  shifuId ? `${HIDDEN_STORAGE_PREFIX}:${shifuId}` : '';

const buildHideModeStorageKey = (shifuId?: string) =>
  shifuId ? `${HIDE_MODE_STORAGE_PREFIX}:${shifuId}` : '';

const readHiddenFromStorage = (shifuId?: string): string[] => {
  if (typeof window === 'undefined') {
    return [];
  }
  const key = buildHiddenStorageKey(shifuId);
  if (!key) return [];
  try {
    const raw = window.localStorage.getItem(key);
    if (!raw) return [];
    const parsed = JSON.parse(raw);
    if (!Array.isArray(parsed)) return [];
    return parsed.filter(item => typeof item === 'string');
  } catch (error) {
    console.warn('Failed to read hidden variables from storage', error);
    return [];
  }
};

const writeHiddenToStorage = (shifuId: string, hiddenKeys: string[]) => {
  if (typeof window === 'undefined') {
    return;
  }
  const key = buildHiddenStorageKey(shifuId);
  if (!key) return;
  try {
    window.localStorage.setItem(key, JSON.stringify(hiddenKeys));
  } catch (error) {
    console.warn('Failed to write hidden variables to storage', error);
  }
};

const readHideModeFromStorage = (shifuId?: string): boolean | null => {
  if (typeof window === 'undefined') {
    return null;
  }
  const key = buildHideModeStorageKey(shifuId);
  if (!key) return null;
  try {
    const raw = window.localStorage.getItem(key);
    if (raw === null) {
      return null;
    }
    return raw === '1';
  } catch (error) {
    console.warn('Failed to read hide mode from storage', error);
    return null;
  }
};

const writeHideModeToStorage = (shifuId: string, mode: boolean) => {
  if (typeof window === 'undefined') {
    return;
  }
  const key = buildHideModeStorageKey(shifuId);
  if (!key) return;
  try {
    window.localStorage.setItem(key, mode ? '1' : '0');
  } catch (error) {
    console.warn('Failed to write hide mode to storage', error);
  }
};

const logProfileAction = (
  action: 'hide_unused' | 'restore_hidden' | 'unhide_by_keys',
  shifuId: string,
  items?: ProfileItem[],
  extra?: Record<string, unknown>,
) => {
  if (process.env.NODE_ENV === 'production') return;
  const hiddenKeys =
    items
      ?.filter(item => item.is_hidden)
      .map(item => item.profile_key)
      .filter(Boolean) || [];
  // eslint-disable-next-line no-console
  console.debug('[shifu] profile_action', {
    action,
    shifuId,
    hiddenKeys,
    total: items?.length ?? 0,
    ...(extra || {}),
  });
};

const PLACEHOLDER_OUTLINE_IDS = new Set(['new_chapter', 'new_lesson']);

const hasPlaceholderOutline = (nodes: Outline[] = []): boolean =>
  nodes.some(
    node =>
      PLACEHOLDER_OUTLINE_IDS.has(node.id ?? '') ||
      hasPlaceholderOutline(node.children || []),
  );

// Which chapters are folded is local UI state the server knows nothing about.
const keepCollapsedState = (next: Outline[], previous: Outline[] = []) => {
  const previousByBid = new Map(previous.map(node => [node.bid, node]));
  next.forEach(node => {
    const old = previousByBid.get(node.bid);
    if (!old) {
      return;
    }
    if (old.collapsed !== undefined) {
      node.collapsed = old.collapsed;
    }
    keepCollapsedState(node.children || [], old.children || []);
  });
};

// Overlay the per-outline metadata map the sidebar renders from.
const withOutlineMetadata = (
  nodes: Outline[] = [],
  metadata: { [x: string]: Outline } = {},
): Outline[] =>
  nodes.map(node => {
    const meta = metadata[node.id];
    return {
      ...node,
      ...(meta && {
        name: meta.name,
        type: meta.type,
        is_hidden: meta.is_hidden,
      }),
      children: withOutlineMetadata(node.children || [], metadata),
    };
  });

type OutlineSignature = [string, string, unknown, boolean, OutlineSignature[]];

const toOutlineSignature = (nodes: Outline[] = []): OutlineSignature[] =>
  nodes.map(node => [
    node.bid ?? '',
    node.name ?? '',
    node.type ?? '',
    Boolean(node.is_hidden),
    toOutlineSignature(node.children || []),
  ]);

// The selected node also depends on where it sits: a move to another chapter
// or to the top level changes whether it is edited as a lesson.
const isSameOutlineNode = (a: Outline, b: Outline): boolean =>
  (a.depth ?? 0) === (b.depth ?? 0) &&
  (a.parent_bid ?? '') === (b.parent_bid ?? '') &&
  getOutlineTreeSignature([a]) === getOutlineTreeSignature([b]);

// Compare only fields the server owns so local UI-only fields never trigger a
// tree replacement.
const getOutlineTreeSignature = (nodes: Outline[] = []): string =>
  JSON.stringify(toOutlineSignature(nodes));

export const ShifuProvider = ({
  children,
}: {
  children: ReactNode;
}): ReactElement => {
  const { trackEvent } = useTracking();
  const [currentShifu, setCurrentShifu] = useState<Shifu | null>(null);
  const [chapters, setChapters] = useState<Outline[]>([]);
  const [isSaving, setIsSaving] = useState(false);
  // Lesson writes can overlap and outlive a lesson switch, so they are counted.
  const [pendingLessonSaves, setPendingLessonSaves] = useState(0);
  const [lastSaveTime, setLastSaveTime] = useState<Date | null>(null);
  const [isLoading, setIsLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [focusId, setFocusId] = useState('');
  const [cataData, setCataData] = useState<{ [x: string]: Outline }>({});
  const [blocks, setBlocks] = useState<BlockDTO[]>([]);
  const [currentNode, setCurrentNode] = useState<Outline | null>(null);
  const [models, setModels] = useState<ModelOption[]>([]);
  const [mdflow, setMdflow] = useState<string>('');
  const [isMdflowLoaded, setIsMdflowLoadedState] = useState(false);
  const [variables, setVariables] = useState<string[]>([]);
  const [hiddenVariables, setHiddenVariables] = useState<string[]>([]);
  const [unusedVariables, setUnusedVariables] = useState<string[]>([]);
  const [hideUnusedMode, setHideUnusedMode] = useState(false);
  const [baseRevision, setBaseRevisionState] = useState<number | null>(null);
  const [latestDraftMeta, setLatestDraftMeta] = useState<DraftMeta | null>(
    null,
  );
  const [hasDraftConflict, setHasDraftConflict] = useState(false);
  const [autosavePaused, setAutosavePaused] = useState(false);
  const [failedLessonSaves, setFailedLessonSaves] = useState<
    FailedLessonSave[]
  >([]);
  const latestCourseStateRef = useRef({
    currentShifuBid: '',
    currentShifu: null as Shifu | null,
    chapters: [] as Outline[],
    currentNode: null as Outline | null,
    focusId: '',
    isSaving: false,
    isLoading: false,
    cataData: {} as { [x: string]: Outline },
  });
  latestCourseStateRef.current = {
    currentShifuBid: currentShifu?.bid ?? '',
    currentShifu,
    chapters,
    currentNode,
    focusId,
    isSaving,
    isLoading,
    cataData,
  };
  const courseSyncRef = useRef({ shifuId: '', revision: 0, inFlight: false });
  const lessonDraftRef = useRef<LessonDraft | null>(null);
  const setIsMdflowLoaded = useCallback((loaded: boolean) => {
    if (lessonDraftRef.current) {
      lessonDraftRef.current.loaded = loaded;
    }
    setIsMdflowLoadedState(loaded);
  }, []);
  const failedDraftsRef = useRef(
    new Map<
      string,
      { draft: LessonDraft; content: string; failure: FailedLessonSave }
    >(),
  );
  const recoveringLessonsRef = useRef(new Set<string>());
  const listFailedLessonSaves = (shifuId: string) =>
    [...failedDraftsRef.current.values()]
      .map(({ failure }) => failure)
      .filter(failure => failure.shifuId === shifuId);
  const publishFailedLessonSaves = () => {
    setFailedLessonSaves(
      [...failedDraftsRef.current.values()].map(({ failure }) => failure),
    );
  };
  const retainFailedSave = (
    draft: LessonDraft,
    reason: FailedLessonSave['reason'],
  ) => {
    const previous = failedDraftsRef.current.get(draft.outlineId);
    if (
      previous?.draft === draft &&
      previous.failure.reason === reason &&
      previous.content === draft.content
    ) {
      return;
    }
    failedDraftsRef.current.set(draft.outlineId, {
      draft,
      content: draft.content,
      failure: {
        shifuId: draft.shifuId,
        outlineId: draft.outlineId,
        lessonName: draft.lessonName,
        reason,
      },
    });
    publishFailedLessonSaves();
  };
  const clearFailedSave = (draft: LessonDraft) => {
    if (failedDraftsRef.current.get(draft.outlineId)?.draft === draft) {
      failedDraftsRef.current.delete(draft.outlineId);
      draft.recoveryGeneration += 1;
      publishFailedLessonSaves();
    }
  };
  const hasRetainedLessonSave = (outlineId: string) =>
    failedDraftsRef.current.get(outlineId)?.draft.shifuId ===
    latestCourseStateRef.current.currentShifuBid;
  const savesByOutlineRef = useRef(
    new Map<
      string,
      { draft: LessonDraft; data: string; promise: Promise<void> }
    >(),
  );
  const restoresByOutlineRef = useRef(
    new Map<string, Promise<MdflowHistoryRestoreResult | null>>(),
  );
  const mdflowRequestRef = useRef(0);
  const profileDefinitionCacheRef = useRef<
    Record<
      string,
      {
        list: ProfileItem[];
        systemVariableKeys: string[];
        unusedKeys?: string[];
        updatedAt: number;
      }
    >
  >({});
  const [systemVariables, setSystemVariables] = useState<
    Record<string, string>[]
  >([]);
  const setBaseRevision = useCallback((revision: number | null) => {
    if (lessonDraftRef.current) {
      lessonDraftRef.current.revision = revision;
    }
    setBaseRevisionState(revision);
  }, []);

  const setDraftConflict = (conflicted: boolean) => {
    if (lessonDraftRef.current) {
      updateLessonDraftConflict(lessonDraftRef.current, conflicted);
    }
    setHasDraftConflict(conflicted);
  };

  const internalSetCurrentNode = (
    node: Outline | null,
    shifuId = currentShifu?.bid ?? '',
  ) => {
    setCurrentNode(node);
    const draft = lessonDraftRef.current;
    if (draft && draft.outlineId === node?.bid && draft.shifuId === shifuId) {
      return;
    }
    // Submit pending edits for the outgoing lesson before changing identity.
    debouncedAutoSaveRef.current.flush();
    const outlineId = node?.bid ?? '';
    const retainedDraft = failedDraftsRef.current.get(outlineId)?.draft;
    const pendingDraft = savesByOutlineRef.current.get(outlineId)?.draft;
    const reusableDraft = retainedDraft ?? pendingDraft;
    lessonDraftRef.current =
      shifuId && node?.bid && node.bid !== 'new_lesson' && (node.depth ?? 0) > 0
        ? reusableDraft?.shifuId === shifuId
          ? reusableDraft
          : {
              shifuId,
              outlineId: node.bid,
              lessonName: node.name ?? '',
              content: '',
              persisted: undefined,
              revision: null,
              recoveryGeneration: 0,
              conflicted: false,
              loaded: false,
              loading: false,
              queuedSaveCleanups: new Set(),
            }
        : null;
    mdflowRequestRef.current += 1;
    setIsMdflowLoaded(false);
    setBaseRevisionState(lessonDraftRef.current?.revision ?? null);
    setLatestDraftMeta(null);
    setHasDraftConflict(false);
    setAutosavePaused(false);
    setMdflow('');
    setIsLoading(false);
  };

  const debouncedAutoSaveRef = useRef(
    debounce((save: () => Promise<void>) => {
      void save().catch(error =>
        console.error('Failed to autosave lesson', error),
      );
    }, 3000),
  );

  // Ensure UI types and content types are fetched only in the client environment
  // const UITypes = useUITypes()

  const loadShifu = async (
    shifuId: string,
    options?: {
      silent?: boolean;
    },
  ) => {
    const silent = options?.silent ?? false;

    try {
      if (!silent) {
        setIsLoading(true);
      }
      setError(null);
      const shifu = await api.getShifuDetail({
        shifu_bid: shifuId,
      });
      if (
        lessonDraftRef.current &&
        lessonDraftRef.current.shifuId !== shifuId
      ) {
        internalSetCurrentNode(null);
      }
      setCurrentShifu(normalizeShifuDetail(shifu) as Shifu | null);
    } catch (error) {
      console.error(error);
      setError('Failed to load shifu');
    } finally {
      if (!silent) {
        setIsLoading(false);
      }
    }
  };
  const recursiveCataData = (cataTree: Outline[]): any => {
    const result: any = {};
    const processItem = (item: any, parentId = '', depth = 0) => {
      result[item.id] = {
        ...cataData[item.id],
        parent_bid: parentId,
        parentId: parentId,
        name: item.name,
        type: item.type,
        is_hidden: item.is_hidden,
        depth: depth,
        status: 'edit',
      };

      if (item.children) {
        item.children.forEach((child: any) => {
          processItem(child, item.bid, depth + 1);
        });
      }
    };

    cataTree.forEach((child: any) => {
      processItem(child, '', 0);
    });
    return result;
  };
  const buildOutlineTree = (items: Outline[]) => {
    const treeData = recursiveCataData(items);
    setCataData(treeData);
    return treeData;
  };
  const findNode = (id: string) => {
    const find = (nodes: Outline[]): any => {
      for (const node of nodes) {
        if (node.id === id) {
          return node;
        }
        if (node.children) {
          const result = find(node.children || []);
          if (result) {
            return result;
          }
        }
      }
      return null;
    };
    return find(chapters);
  };

  // Helper function to find the best node to select after deletion
  const findBestNodeAfterDeletion = (
    deletedOutline: Outline,
  ): Outline | null => {
    // If it's a chapter (depth 0), don't auto-select anything
    if ((deletedOutline.depth || 0) === 0) {
      return null;
    }

    // Find the parent node using parent_bid first
    let parent = findNode(deletedOutline.parent_bid || '');

    // If parent_bid is undefined or parent not found, search through all chapters to find the actual parent
    if (!parent) {
      for (const chapter of chapters) {
        const searchInNode = (node: Outline): Outline | null => {
          if (node.children) {
            for (const child of node.children) {
              if (child.id === deletedOutline.id) {
                return node; // Found the parent
              }
              const result = searchInNode(child);
              if (result) return result;
            }
          }
          return null;
        };
        const foundParent = searchInNode(chapter);
        if (foundParent) {
          parent = foundParent;
          break;
        }
      }
    }

    if (!parent?.children) {
      return null;
    }

    // Find the index of the deleted node in parent's children
    const deletedIndex = parent.children.findIndex(
      (child: any) => child.id === deletedOutline.id,
    );

    if (deletedIndex > 0) {
      // Select the previous sibling (the node above)
      return parent.children[deletedIndex - 1];
    } else if (deletedIndex === 0) {
      // If it's the first child, select the parent (chapter)
      return parent;
    }

    return null;
  };
  // Helper function to remove outline from tree structure
  const removeOutlineFromTree = (outline: Outline) => {
    if (outline.parent_bid) {
      const parent = findNode(outline.parent_bid || '');
      if (parent) {
        parent.children = parent.children?.filter(
          (child: any) => child.id !== outline.id,
        );
      }
    } else {
      const list = chapters.filter((child: any) => child.id !== outline.id);
      setChapters([...list]);
      return;
    }
    setChapters([...chapters]);
  };

  // Helper function to clean up catalog data
  const cleanupCatalogData = (outline: Outline) => {
    delete cataData[outline.id];
    setCataData({ ...cataData });
  };

  // Helper function to handle API deletion
  const deleteOutlineAPI = async (outline: Outline) => {
    if (outline.id === 'new_chapter') {
      return;
    }
    await api.deleteOutline({
      shifu_bid: currentShifu?.bid || '',
      outline_bid: outline.id,
    });
  };

  // Helper function to handle cursor positioning after deletion
  const handleCursorPositioning = async (nextNode: Outline | null) => {
    if (nextNode) {
      internalSetCurrentNode(nextNode);
      if (nextNode.bid) {
        // await loadBlocks(nextNode.bid, currentShifu?.bid || '');
        await loadMdflow(nextNode.bid, currentShifu?.bid || '');
      } else {
        setBlocks([]);
      }
    } else {
      internalSetCurrentNode(null);
      setBlocks([]);
    }
    setFocusId('');
  };

  // Remove placeholder nodes locally without hitting APIs
  const removePlaceholderOutline = (outline: Outline) => {
    removeOutlineFromTree(outline);
    cleanupCatalogData(outline);
    setFocusId('');
  };

  const removeOutline = async (outline: Outline) => {
    setIsSaving(true);
    setError(null);

    const isCurrentNodeDeleted = currentNode?.id === outline.id;
    const nextNode = isCurrentNodeDeleted
      ? findBestNodeAfterDeletion(outline)
      : null;

    try {
      removeOutlineFromTree(outline);
      cleanupCatalogData(outline);
      await deleteOutlineAPI(outline);

      if (isCurrentNodeDeleted) {
        await handleCursorPositioning(nextNode);
      }

      setLastSaveTime(new Date());
    } catch (error) {
      console.error(error);
      setError('Failed to remove outline');
    } finally {
      setIsSaving(false);
    }
  };

  const remapOutlineTree = (
    items: any,
    parentBid = '',
    depth = 0,
  ): Outline[] => {
    return items.map((item: any) => {
      return {
        id: item.bid,
        type: item.type,
        is_hidden: item.is_hidden,
        name: item.name,
        bid: item.bid,
        depth,
        parent_bid: item.parent_bid ?? parentBid,
        position: item.position,
        children: remapOutlineTree(item.children || [], item.bid, depth + 1),
      };
    });
  };

  const findOutlineByBid = (
    nodes: Outline[],
    targetBid: string,
  ): Outline | null => {
    for (const node of nodes) {
      if (node.bid === targetBid) {
        return node;
      }
      const foundNode = findOutlineByBid(node.children || [], targetBid);
      if (foundNode) {
        return foundNode;
      }
    }

    return null;
  };

  const loadMdflow = async (
    outlineId: string,
    shifuId: string,
    options?: LoadMdflowOptions,
  ) => {
    const draft = lessonDraftRef.current;
    if (draft?.outlineId !== outlineId || draft.shifuId !== shifuId) {
      return false;
    }
    const requestId = ++mdflowRequestRef.current;
    const isLatest = () =>
      lessonDraftRef.current === draft &&
      mdflowRequestRef.current === requestId;
    draft.loading = true;
    setIsLoading(true);
    setError(null);

    try {
      // A lesson can be reselected while its outgoing save is still pending.
      const pending = savesByOutlineRef.current.get(outlineId);
      if (pending && !failedDraftsRef.current.has(outlineId)) {
        await pending.promise.catch(() => undefined);
      }
      const restore = restoresByOutlineRef.current.get(outlineId);
      if (restore) {
        await restore.catch(() => undefined);
      }
      if (!isLatest()) {
        return false;
      }
      if (failedDraftsRef.current.get(outlineId)?.draft === draft) {
        setMdflow(draft.content);
        setIsMdflowLoaded(true);
        return false;
      }
      const initialContent = draft.content;
      const initialPersisted = draft.persisted;
      const loaded: MdflowDraft = await api.getMdflowDraft({
        shifu_bid: shifuId,
        outline_bid: outlineId,
      });
      if (
        !isLatest() ||
        initialContent !== draft.content ||
        initialPersisted !== draft.persisted ||
        savesByOutlineRef.current.has(outlineId) ||
        restoresByOutlineRef.current.has(outlineId) ||
        failedDraftsRef.current.has(outlineId) ||
        (options?.canApply && !options.canApply())
      ) {
        return false;
      }
      // A body without its revision could overwrite a newer save.
      if (!isDraftRevision(loaded?.revision)) {
        throw new Error('The lesson content arrived without a revision');
      }
      // A scheduled autosave belongs to the body this load replaces.
      debouncedAutoSaveRef.current.cancel();
      const loadedContent = loaded.content ?? '';
      draft.persisted = loadedContent;
      draft.content = loadedContent;
      setBaseRevision(loaded.revision);
      setMdflow(loadedContent);
      setIsMdflowLoaded(true);
      await refreshProfileDefinitions(shifuId).catch(console.error);
      return isLatest();
    } catch (error) {
      if (isLatest()) {
        console.error(error);
        setError('Failed to load lesson content');
      }
      return false;
    } finally {
      if (isLatest()) {
        draft.loading = false;
        setIsLoading(false);
      }
    }
  };

  const retryMdflow = (outlineId: string, shifuId: string) => {
    const draft = lessonDraftRef.current;
    if (
      draft?.outlineId !== outlineId ||
      draft.shifuId !== shifuId ||
      draft.loading ||
      draft.loaded
    ) {
      return;
    }
    return loadMdflow(outlineId, shifuId);
  };

  const loadDraftMeta = useCallback(
    async (shifuId: string, outlineId?: string) => {
      if (!shifuId) {
        setLatestDraftMeta(null);
        return null;
      }
      const draft = lessonDraftRef.current;
      const isCurrentTarget = () =>
        !outlineId ||
        (lessonDraftRef.current === draft &&
          draft?.outlineId === outlineId &&
          draft.shifuId === shifuId);
      try {
        const payload: Record<string, string> = { shifu_bid: shifuId };
        if (outlineId) {
          payload.outline_bid = outlineId;
        }
        const meta = await api.getShifuDraftMeta(payload);
        if (!isCurrentTarget()) {
          return null;
        }
        setLatestDraftMeta(meta as DraftMeta);
        return meta as DraftMeta;
      } catch (error) {
        console.error('Failed to load draft meta', error);
        if (isCurrentTarget()) {
          setLatestDraftMeta(null);
        }
        return null;
      }
    },
    [],
  );

  const loadMdflowHistory = useCallback(
    async (shifuId: string, outlineId: string, limit = 100) => {
      if (!shifuId || !outlineId) {
        return [] as MdflowHistoryItem[];
      }
      const timezone = getBrowserTimeZone();
      try {
        const result = (await api.getMdflowHistory({
          shifu_bid: shifuId,
          outline_bid: outlineId,
          limit,
          ...(timezone ? { timezone } : {}),
        })) as MdflowHistoryListResult;
        return result?.items || [];
      } catch (error) {
        console.error('Failed to load mdflow history', error);
        return [] as MdflowHistoryItem[];
      }
    },
    [],
  );

  const loadMdflowHistoryVersionDetail = useCallback(
    async (shifuId: string, outlineId: string, versionId: number) => {
      if (!shifuId || !outlineId || versionId <= 0) {
        return null;
      }
      const timezone = getBrowserTimeZone();
      try {
        return (await api.getMdflowHistoryVersionDetail({
          shifu_bid: shifuId,
          outline_bid: outlineId,
          version_id: versionId,
          ...(timezone ? { timezone } : {}),
        })) as MdflowHistoryVersionDetail;
      } catch (error) {
        console.error('Failed to load mdflow history version detail', error);
        return null;
      }
    },
    [],
  );

  const restoreMdflowHistory = useCallback(
    async (
      shifuId: string,
      outlineId: string,
      versionId: number,
      revision?: number | null,
    ) => {
      const restores = restoresByOutlineRef.current;
      const draft = lessonDraftRef.current;
      if (
        !shifuId ||
        !outlineId ||
        versionId == null ||
        !draft?.loaded ||
        draft.shifuId !== shifuId ||
        draft.outlineId !== outlineId ||
        !isDraftRevision(draft.revision) ||
        (revision != null && revision !== draft.revision) ||
        restores.has(outlineId) ||
        failedDraftsRef.current.has(outlineId)
      ) {
        return null;
      }
      // Prevent pending debounced saves from overwriting restored content.
      debouncedAutoSaveRef.current.cancel();
      const isCurrentTarget = () => lessonDraftRef.current === draft;
      const restore = (async () => {
        // Let submitted writes finish before intentionally replacing the draft.
        const pending = savesByOutlineRef.current.get(outlineId);
        if (pending) {
          await pending.promise.catch(() => undefined);
        }
        // Without a valid base the server falls back to its latest revision.
        if (
          !isCurrentTarget() ||
          !draft.loaded ||
          failedDraftsRef.current.has(outlineId) ||
          !isDraftRevision(draft.revision)
        ) {
          return null;
        }
        const result = (await api.restoreMdflowHistory({
          shifu_bid: shifuId,
          outline_bid: outlineId,
          version_id: versionId,
          base_revision: draft.revision,
        })) as MdflowHistoryRestoreResult;
        if (isCurrentTarget() && result?.restored) {
          draft.persisted = undefined;
          setIsMdflowLoaded(false);
          if (typeof result.new_revision === 'number') {
            setBaseRevision(result.new_revision);
          }
        }
        return result;
      })();
      restores.set(outlineId, restore);
      try {
        return await restore;
      } catch (error: any) {
        if (error?.code === 4007) {
          await loadDraftMeta(shifuId, outlineId);
          if (isCurrentTarget()) {
            updateLessonDraftConflict(draft, true);
            setHasDraftConflict(true);
            setAutosavePaused(true);
          }
          return null;
        }
        console.error('Failed to restore mdflow history', error);
        throw error;
      } finally {
        restores.delete(outlineId);
      }
    },
    [loadDraftMeta, setBaseRevision, setIsMdflowLoaded],
  );

  const loadChapters = async (
    shifuId: string,
    options?: { autoSelectFirstLesson?: boolean; preferredLessonBid?: string },
  ) => {
    const autoSelectFirstLesson = options?.autoSelectFirstLesson ?? true;
    const preferredLessonBid = options?.preferredLessonBid?.trim() || '';
    try {
      setIsLoading(true);
      setError(null);
      const [shifuInfo, chaptersData] = await Promise.all([
        api.getShifuDetail({ shifu_bid: shifuId }),
        api.getShifuOutlineTree({ shifu_bid: shifuId }),
      ]);
      if (
        lessonDraftRef.current &&
        lessonDraftRef.current.shifuId !== shifuId
      ) {
        internalSetCurrentNode(null);
      }
      setCurrentShifu(normalizeShifuDetail(shifuInfo) as Shifu | null);
      const list = remapOutlineTree(chaptersData);
      const preferredLessonNode = preferredLessonBid
        ? findOutlineByBid(list, preferredLessonBid)
        : null;

      if (preferredLessonNode && (preferredLessonNode.depth || 0) > 0) {
        internalSetCurrentNode(preferredLessonNode, shifuId);
        await loadMdflow(preferredLessonNode.bid, shifuId);
      } else if (autoSelectFirstLesson && list.length > 0) {
        // Find the first lesson to select by default
        const firstLesson = list.find(
          chapter => chapter.children && chapter.children.length > 0,
        )?.children?.[0];

        if (firstLesson) {
          internalSetCurrentNode(firstLesson, shifuId);
          await loadMdflow(firstLesson.bid, shifuId);
          // await loadBlocks(firstLesson.bid, shifuId);
        }
      } else if (!autoSelectFirstLesson) {
        debouncedAutoSaveRef.current.cancel();
        internalSetCurrentNode(null);
        setLatestDraftMeta(null);
        setHasDraftConflict(false);
        setAutosavePaused(false);
      }
      setChapters(list);
      buildOutlineTree(list);
      await refreshVariableUsage(shifuId);
    } catch (error) {
      console.error(error);
      setError('Failed to load chapters');
    } finally {
      setIsLoading(false);
    }
  };

  /**
   * Reload course detail and the outline tree, replacing only what changed.
   * Returns null when skipped for local work or failed, so callers retry.
   */
  const applyRemoteCourse = async (shifuId: string) => {
    const isBusyLocally = () => {
      const state = latestCourseStateRef.current;
      return (
        state.currentShifuBid !== shifuId ||
        Boolean(state.focusId) ||
        state.isSaving ||
        state.isLoading ||
        hasPlaceholderOutline(state.chapters)
      );
    };
    if (!shifuId || isBusyLocally()) {
      return null;
    }
    try {
      const [shifuInfo, chaptersData] = await Promise.all([
        api.getShifuDetail({ shifu_bid: shifuId }),
        api.getShifuOutlineTree({ shifu_bid: shifuId }),
      ]);
      // Never replace state the teacher started changing during the fetch.
      if (isBusyLocally()) {
        return null;
      }
      const state = latestCourseStateRef.current;
      const nextShifu = normalizeShifuDetail(shifuInfo) as Shifu | null;
      const courseSettingsChanged =
        JSON.stringify(nextShifu) !== JSON.stringify(state.currentShifu);
      if (courseSettingsChanged) {
        setCurrentShifu(nextShifu);
      }
      const list = remapOutlineTree(chaptersData);
      // Compare with what the sidebar renders: local settings saves update
      // only the outline metadata map, not the tree.
      const outlineChanged =
        getOutlineTreeSignature(list) !==
        getOutlineTreeSignature(
          withOutlineMetadata(state.chapters, state.cataData),
        );
      if (outlineChanged) {
        keepCollapsedState(list, state.chapters);
        setChapters(list);
        buildOutlineTree(list);
      }
      let selectionCleared = false;
      const selected = state.currentNode;
      if (selected?.bid) {
        const refreshedNode = findOutlineByBid(list, selected.bid);
        if (refreshedNode) {
          if (!isSameOutlineNode(refreshedNode, selected)) {
            internalSetCurrentNode(refreshedNode, shifuId);
          }
        } else if (!hasUnsavedMdflow(selected.bid)) {
          // The selected outline was deleted elsewhere; keep unsaved text
          // visible instead of discarding it, otherwise leave the selection.
          internalSetCurrentNode(null, shifuId);
          selectionCleared = true;
        }
      }
      await refreshVariableUsage(shifuId);
      return { courseSettingsChanged, outlineChanged, selectionCleared };
    } catch (error) {
      console.error('Failed to refresh course from remote', error);
      return null;
    }
  };

  const syncCourseFromRemote = async (shifuId: string) => {
    if (!shifuId || courseSyncRef.current.inFlight) {
      return;
    }
    if (courseSyncRef.current.shifuId !== shifuId) {
      // Unknown baseline: the first fetched revision may already include a
      // write the initial load missed, so reconcile once before trusting it.
      courseSyncRef.current = { shifuId, revision: -1, inFlight: false };
    }
    const sync = courseSyncRef.current;
    sync.inFlight = true;
    try {
      // The course-level draft log gains a row on every course, outline, and
      // lesson write, including writes made outside this editor (CLI/skill).
      // Read it before the data, so a later write still moves it past us.
      const meta = (await api.getShifuDraftMeta({
        shifu_bid: shifuId,
      })) as DraftMeta | null;
      const revision = meta?.revision;
      if (typeof revision !== 'number' || revision <= sync.revision) {
        return;
      }
      const applied = await applyRemoteCourse(shifuId);
      // A skipped or failed apply keeps the old revision, so the next call
      // retries it.
      if (!applied || courseSyncRef.current !== sync) {
        return;
      }
      sync.revision = revision;
      if (applied.courseSettingsChanged || applied.outlineChanged) {
        trackEvent(
          COURSE_REMOTE_CHANGE_APPLIED_EVENT,
          buildCourseRemoteChangeAnalytics({ shifuBid: shifuId, ...applied }),
        );
      }
    } catch (error) {
      console.error('Failed to sync course from remote', error);
    } finally {
      sync.inFlight = false;
    }
  };

  const addSubOutline = async (
    parent: Outline,
    settings: LessonCreationSettings,
  ) => {
    const shifuBid = currentShifu?.bid;
    if (!shifuBid) {
      return;
    }
    setIsSaving(true);
    setError(null);
    try {
      const parentNode = findNode(parent.id);
      if (!parentNode) {
        throw new Error('Parent node not found');
      }
      const parentId = parentNode.id;
      const index = parentNode.children?.length || 0;
      const created = await api.createOutline({
        parent_bid: parentId,
        index,
        name: settings.name,
        description: settings.name,
        ...(settings.learningPermission && {
          type: settings.learningPermission,
        }),
        is_hidden: settings.isHidden,
        shifu_bid: shifuBid,
      });
      const depth = (parentNode.depth || parent.depth || 0) + 1;
      const newOutline: Outline = {
        id: created.bid,
        bid: created.bid,
        parent_bid: parentId,
        name: created.name,
        children: [],
        position: '',
        depth,
        type: created.type,
        is_hidden: created.is_hidden,
      };
      parentNode.children = [...(parentNode.children || []), newOutline];
      setChapters([...chapters]);
      setCataData({
        ...cataData,
        [newOutline.id]: {
          ...newOutline,
          parentId: parentId,
          status: 'edit',
        },
      });
      trackEvent(
        OUTLINE_CREATE_EVENT,
        buildOutlineCreateAnalytics({
          shifuBid,
          outlineBid: newOutline.bid,
          parentBid: parentId,
        }),
      );
      setLastSaveTime(new Date());
    } catch (error) {
      console.error(error);
      setError('Failed to create lesson');
      throw error;
    } finally {
      setIsSaving(false);
    }
  };

  const addRootOutline = async (settings: LessonCreationSettings) => {
    const shifuBid = currentShifu?.bid;
    if (!shifuBid) {
      return;
    }
    setIsSaving(true);
    setError(null);
    try {
      const index = chapters.length;
      const created = await api.createOutline({
        parent_bid: '',
        index,
        name: settings.name,
        description: settings.name,
        is_hidden: false,
        shifu_bid: shifuBid,
      });
      const newOutline: Outline = {
        id: created.bid,
        bid: created.bid,
        parent_bid: '',
        name: created.name,
        children: [],
        position: '',
        depth: 0,
        type: created.type,
        is_hidden: created.is_hidden,
      };
      setChapters([...chapters, newOutline]);
      setCataData({
        ...cataData,
        [newOutline.id]: {
          ...newOutline,
          status: 'edit',
        },
      });
      trackEvent(
        OUTLINE_CREATE_EVENT,
        buildOutlineCreateAnalytics({
          shifuBid,
          outlineBid: newOutline.bid,
          parentBid: '',
        }),
      );
      setLastSaveTime(new Date());
    } catch (error) {
      console.error(error);
      setError('Failed to create chapter');
      throw error;
    } finally {
      setIsSaving(false);
    }
  };

  const autoSaveBlocks = (
    payload?: SaveMdflowPayload,
  ): Promise<ApiResponse<SaveBlockListResult> | null> => {
    const save = getMdflowSave(payload);
    if (save) {
      debouncedAutoSaveRef.current(save);
    }
    return Promise.resolve(null);
  };

  const flushAutoSaveBlocks = (payload?: SaveMdflowPayload) => {
    if (autosavePaused || hasDraftConflict) {
      return;
    }
    if (payload) {
      const save = getMdflowSave(payload);
      if (save) {
        debouncedAutoSaveRef.current(save);
      }
    }
    debouncedAutoSaveRef.current.flush();
  };

  const cancelAutoSaveBlocks = () => {
    debouncedAutoSaveRef.current.cancel();
  };

  const addSiblingOutline = async (
    item: Outline,
    settings: LessonCreationSettings,
  ) => {
    const shifuBid = currentShifu?.bid;
    if (!shifuBid) {
      return;
    }
    setIsSaving(true);
    setError(null);
    try {
      const parentNode = findNode(item.parent_bid || '');
      if (!parentNode) {
        throw new Error('Parent node not found');
      }
      const parentId = parentNode.id;
      const currentIndex =
        parentNode.children?.findIndex(child => child.id === item.id) ?? -1;
      const insertIndex =
        currentIndex >= 0 ? currentIndex + 1 : parentNode.children?.length || 0;
      const created = await api.createOutline({
        parent_bid: parentId,
        index: insertIndex,
        name: settings.name,
        description: settings.name,
        ...(settings.learningPermission && {
          type: settings.learningPermission,
        }),
        is_hidden: settings.isHidden,
        shifu_bid: shifuBid,
      });
      const depth =
        item.depth !== undefined ? item.depth : (parentNode.depth || 0) + 1;
      const newOutline: Outline = {
        id: created.bid,
        bid: created.bid,
        parent_bid: parentId,
        name: created.name,
        children: [],
        position: '',
        depth,
        type: created.type,
        is_hidden: created.is_hidden,
      };
      const children = [...(parentNode.children || [])];
      children.splice(insertIndex, 0, newOutline);
      parentNode.children = children;
      setChapters([...chapters]);
      setCataData({
        ...cataData,
        [newOutline.id]: {
          ...newOutline,
          parentId: parentId,
          status: 'edit',
        },
      });
      trackEvent(
        OUTLINE_CREATE_EVENT,
        buildOutlineCreateAnalytics({
          shifuBid,
          outlineBid: newOutline.bid,
          parentBid: parentId,
        }),
      );
      setLastSaveTime(new Date());
    } catch (error) {
      console.error(error);
      setError('Failed to create lesson');
      throw error;
    } finally {
      setIsSaving(false);
    }
  };

  const createChapter = async (data: Outline) => {
    setIsSaving(true);
    setError(null);
    updateOutlineStatus(data.id, 'saving');
    const index = chapters.findIndex(child => child.id === data.id);

    try {
      if (data.id === 'new_chapter') {
        const newChapter = await api.createOutline({
          parent_bid: '',
          index: index,
          name: data.name,
          description: data.name,
          is_hidden: false,
          shifu_id: currentShifu?.bid || '',
        });
        replaceOutline('new_chapter', {
          id: newChapter.bid,
          bid: newChapter.bid,
          name: newChapter.name,
          type: newChapter.type,
          is_hidden: newChapter.is_hidden,
          position: '',
          children: [],
        });
        trackEvent(
          OUTLINE_CREATE_EVENT,
          buildOutlineCreateAnalytics({
            shifuBid: currentShifu?.bid,
            outlineBid: newChapter.bid,
            parentBid: data.parent_bid,
          }),
        );
        setFocusId('');
        setLastSaveTime(new Date());
      } else {
        await api.modifyOutline({
          outline_bid: data.id,
          index: index,
          description: data.name,
          name: data.name,
          shifu_id: currentShifu?.bid || '',
        });

        const currentChapter = chapters.find(chapter => chapter.id === data.id);

        replaceOutline(data.id, {
          id: data.id,
          bid: data.bid,
          name: data.name,
          position: '',
          children: currentChapter?.children || [],
        });
        setFocusId('');
        setLastSaveTime(new Date());
      }
    } catch (error) {
      console.error(error);
      setError(
        data.id === 'new_chapter'
          ? 'Failed to create chapter'
          : 'Failed to modify chapter',
      );
      updateOutlineStatus(data.id, data.id === 'new_chapter' ? 'new' : 'edit');
      setFocusId(data.id);
    } finally {
      setIsSaving(false);
      setIsLoading(false);
    }
  };

  const createOutline = async (data: Outline) => {
    setIsSaving(true);
    setError(null);
    updateOutlineStatus(data.bid, 'saving');

    const parent = findNode(data.parent_bid || '');
    const index =
      parent?.children?.findIndex((child: Outline) => child.bid === data.bid) ||
      0;

    const isNew = data.bid === 'new_chapter' || data.bid === 'new_lesson';
    const parentBid = data.parent_bid;
    try {
      if (isNew) {
        const newUnit = await api.createOutline({
          parent_bid: data.parent_bid,
          index,
          name: data.name,
          description: data.name,
          is_hidden: false,
          shifu_bid: currentShifu?.bid || '',
        });

        replaceOutline(data.bid, {
          id: newUnit.bid,
          bid: newUnit.bid,
          name: newUnit.name,
          type: newUnit.type,
          is_hidden: newUnit.is_hidden,
          position: '',
          children: [],
        });

        trackEvent(
          OUTLINE_CREATE_EVENT,
          buildOutlineCreateAnalytics({
            shifuBid: currentShifu?.bid,
            outlineBid: newUnit.bid,
            parentBid,
          }),
        );
        setFocusId('');
        setLastSaveTime(new Date());
      } else {
        await api.modifyOutline({
          outline_bid: data.id,
          index: index,
          description: data.name,
          name: data.name,
          shifu_bid: currentShifu?.bid || '',
        });
        replaceOutline(data.id, {
          id: data.id,
          bid: data.bid,
          name: data.name,
          position: data.position,
        });
        setFocusId('');
        setLastSaveTime(new Date());
      }
    } catch (error) {
      console.error(error);
      setError(
        data.id === 'new_chapter'
          ? 'Failed to create unit'
          : 'Failed to modify unit',
      );
      updateOutlineStatus(data.id, data.id === 'new_chapter' ? 'new' : 'edit');
      setFocusId(data.id);
    } finally {
      setIsSaving(false);
      setIsLoading(false);
    }
  };

  const createSiblingUnit = async (data: Outline) => {
    try {
      updateOutlineStatus(data.id, 'saving');
      setError(null);

      const parent = findNode(data.parent_bid || '');
      // get node index in children
      const index = parent.children.findIndex(
        (child: Outline) => child.id === data.id,
      );

      const newUnit = await api.createOutline({
        parent_bid: data.parent_bid,
        index: Math.max(0, index - 1),
        name: data.name,
        description: data.name,
        is_hidden: false,
        shifu_id: currentShifu?.bid || '',
      });

      replaceOutline('new_chapter', {
        id: newUnit.bid,
        parent_bid: parent.bid,
        bid: newUnit.bid,
        name: newUnit.name,
        type: newUnit.type,
        is_hidden: newUnit.is_hidden,
        position: '',
        children: [],
      });
    } catch (error) {
      console.error(error);
      setError('Failed to create chapter');
    } finally {
      setIsLoading(false);
    }
  };

  const updateOutlineStatus = (
    id: string,
    status: 'new' | 'edit' | 'saving',
  ) => {
    setCataData({
      ...cataData,
      [id]: {
        ...cataData[id],
        status,
      },
    });
  };

  const updateOutline = async (id: string, value: Outline) => {
    setCataData({
      ...cataData,
      [id]: {
        ...cataData[id],
        ...value,
      },
    });
    setLastSaveTime(new Date());
  };

  const replaceOutline = async (id: string, outline: Outline) => {
    const node = findNode(id);
    node.id = outline.id;
    node.name = outline.name;
    node.position = outline.position;
    node.parent_bid = outline.parent_bid;
    node.bid = outline.bid;
    if ('type' in outline) {
      node.type = outline.type;
    }
    if ('is_hidden' in outline) {
      node.is_hidden = outline.is_hidden;
    }
    if (outline.children && outline.children.length > 0) {
      node.children = outline.children;
    }
    setChapters([...chapters]);
    delete cataData[id];
    setCataData({
      ...cataData,
      [outline.id]: {
        ...outline,
        status: 'edit',
      },
    });
  };

  const updateChapterOrder = async (
    move_chapter_id: string,
    move_to_parent_id?: string,
    chapter_ids?: string[],
  ) => {
    setIsSaving(true);
    setError(null);
    try {
      await api.updateChapterOrder({
        move_chapter_id,
        move_to_parent_id,
        chapter_ids,
        shifu_id: currentShifu?.bid,
      });
      setLastSaveTime(new Date());
    } catch (error) {
      console.error(error);
      setError('Failed to update chapter order');
    } finally {
      setIsSaving(false);
    }
  };

  const loadModels = async () => {
    const list = await api.getModelList({});
    setModels(normalizeModelOptions(list));
  };

  const reorderOutlineTree = async (outlines: ReorderOutlineItemDto[]) => {
    await api.reorderOutlineTree({
      shifu_bid: currentShifu?.bid || '',
      outlines,
    });
  };

  const applyProfileDefinitionList = (
    list: ProfileItem[],
    shifuId?: string,
    options?: { updateCache?: boolean },
  ): { list: ProfileItem[]; systemVariableKeys: string[] } => {
    const shouldUpdateCache = options?.updateCache ?? true;
    const sysVariables =
      list
        ?.filter((item: ProfileItem) => item.profile_scope === 'system')
        .map((item: ProfileItem) => ({
          name: item.profile_key,
          label: item.profile_remark || '',
        })) || [];
    setSystemVariables(sysVariables);

    const customVariables =
      list
        ?.filter((item: ProfileItem) => item.profile_scope === 'user')
        .map((item: ProfileItem) => item.profile_key) || [];
    const hiddenVariableKeys =
      list
        ?.filter(
          (item: ProfileItem) =>
            item.profile_scope === 'user' && item.is_hidden,
        )
        .map((item: ProfileItem) => item.profile_key) || [];

    setVariables(customVariables);
    setHiddenVariables(hiddenVariableKeys);
    if (shifuId) {
      writeHiddenToStorage(shifuId, hiddenVariableKeys);
      const storedMode = readHideModeFromStorage(shifuId);
      setHideUnusedMode(storedMode ?? false);
    }

    const systemVariableKeys = sysVariables.map(variable => variable.name);
    if (shifuId && shouldUpdateCache) {
      profileDefinitionCacheRef.current[shifuId] = {
        list,
        systemVariableKeys,
        updatedAt: Date.now(),
      };
    }

    return {
      list: list || [],
      systemVariableKeys,
    };
  };

  const refreshProfileDefinitions = useCallback(
    async (shifuId: string, options?: { forceRefresh?: boolean }) => {
      const cached = profileDefinitionCacheRef.current[shifuId];
      const now = Date.now();
      if (
        !options?.forceRefresh &&
        cached &&
        now - cached.updatedAt < PROFILE_CACHE_TTL
      ) {
        applyProfileDefinitionList(cached.list, shifuId, {
          updateCache: false,
        });
        setUnusedVariables(cached.unusedKeys || []);
        return cached;
      }
      const storedHidden = readHiddenFromStorage(shifuId);
      if (!cached && storedHidden.length > 0) {
        setHiddenVariables(storedHidden);
      }
      try {
        const [list, usage] = await Promise.all([
          api.getProfileItemDefinitions({
            parent_id: shifuId,
          }),
          api.getProfileVariableUsage({ parent_id: shifuId }),
        ]);
        const { systemVariableKeys } =
          applyProfileDefinitionList(list || [], shifuId) || {};
        const unusedKeys = usage?.unused_keys || [];
        setUnusedVariables(unusedKeys);
        profileDefinitionCacheRef.current[shifuId] = {
          list: list || [],
          systemVariableKeys: systemVariableKeys || [],
          unusedKeys,
          updatedAt: Date.now(),
        };
        return {
          list: list || [],
          systemVariableKeys: systemVariableKeys || [],
          unusedKeys,
        };
      } catch (error) {
        console.error(error);
        setSystemVariables([]);
        setVariables([]);
        setUnusedVariables([]);
        throw error;
      }
    },
    [],
  );

  const refreshVariableUsage = useCallback(async (shifuId: string) => {
    try {
      const usage = await api.getProfileVariableUsage({
        parent_id: shifuId,
      });
      const unusedKeys = usage?.unused_keys || [];
      setUnusedVariables(unusedKeys);
      const cached = profileDefinitionCacheRef.current[shifuId];
      if (cached) {
        profileDefinitionCacheRef.current[shifuId] = {
          ...cached,
          unusedKeys,
        };
      }
      return usage;
    } catch (error) {
      console.error(error);
      setUnusedVariables([]);
      return null;
    }
  }, []);

  const parseMdflow = async (
    value: string,
    shifuId: string,
    outlineId: string,
  ) => {
    setIsLoading(true);
    try {
      await refreshProfileDefinitions(shifuId);
    } catch (error) {
      console.error(error);
      setSystemVariables([]);
      setVariables([]);
    } finally {
      setIsLoading(false);
    }
  };

  const prepareDebugSession = async (
    mdflow: string,
    shifuBid: string,
    outlineBid: string,
  ): Promise<DebugSessionPreparation> => {
    try {
      const resolvedShifuBid = shifuBid || currentShifu?.bid || '';
      const resolvedOutlineBid = outlineBid || currentNode?.bid || '';
      const { systemVariableKeys, unusedKeys } =
        (await refreshProfileDefinitions(resolvedShifuBid, {
          forceRefresh: true,
        })) || {};
      const result = await api.parseMdflow({
        shifu_bid: resolvedShifuBid,
        outline_bid: resolvedOutlineBid,
        data: mdflow,
      });
      const variableKeys = result?.variables || [];
      const resolvedSystemKeys =
        systemVariableKeys && systemVariableKeys.length
          ? systemVariableKeys
          : systemVariables?.map(variable => variable.name).filter(Boolean) ||
            [];
      const storedVariableValues: StoredDebugVariableValues =
        readStoredDebugVariableValues(resolvedShifuBid);
      const variableValues = selectDebugVariableValues(
        variableKeys,
        storedVariableValues,
        resolvedSystemKeys,
      );
      mergeStoredDebugVariableValues(
        resolvedShifuBid,
        variableValues,
        resolvedSystemKeys,
      );
      return {
        variableValues,
        blockCount: result?.blocks_count ?? 0,
        systemVariableKeys: resolvedSystemKeys,
        allVariableKeys: variableKeys,
        unusedVariableKeys: unusedKeys,
      };
    } catch (error) {
      console.error(error);
      return { variableValues: {}, blockCount: 0, systemVariableKeys: [] };
    }
  };

  const hideUnusedVariables = async (shifuId: string) => {
    try {
      const list = await api.hideUnusedProfileItems({
        parent_id: shifuId,
      });
      if (list) {
        applyProfileDefinitionList(list as ProfileItem[], shifuId);
        logProfileAction('hide_unused', shifuId, list as ProfileItem[]);
        await refreshVariableUsage(shifuId);
      } else {
        delete profileDefinitionCacheRef.current[shifuId];
        await Promise.all([
          refreshProfileDefinitions(shifuId),
          refreshVariableUsage(shifuId),
        ]);
      }
      setHideUnusedMode(true);
      writeHideModeToStorage(shifuId, true);
    } catch (error) {
      console.error(error);
    }
  };

  const hideVariableByKey = async (shifuId: string, key: string) => {
    if (!key) return;
    try {
      const list = await api.updateProfileHiddenState({
        parent_id: shifuId,
        profile_keys: [key],
        hidden: true,
      });
      if (list) {
        applyProfileDefinitionList(list as ProfileItem[], shifuId);
        await refreshVariableUsage(shifuId);
      } else {
        delete profileDefinitionCacheRef.current[shifuId];
        await Promise.all([
          refreshProfileDefinitions(shifuId),
          refreshVariableUsage(shifuId),
        ]);
      }
    } catch (error) {
      console.error(error);
    }
  };

  const restoreHiddenVariables = async (shifuId: string) => {
    try {
      if (!hiddenVariables.length) {
        setHideUnusedMode(false);
        writeHideModeToStorage(shifuId, false);
        return;
      }
      const list = await api.updateProfileHiddenState({
        parent_id: shifuId,
        profile_keys: hiddenVariables,
        hidden: false,
      });
      if (list) {
        applyProfileDefinitionList(list as ProfileItem[], shifuId);
        logProfileAction('restore_hidden', shifuId, list as ProfileItem[], {
          requestedKeys: hiddenVariables,
        });
        await refreshVariableUsage(shifuId);
      } else {
        delete profileDefinitionCacheRef.current[shifuId];
        await Promise.all([
          refreshProfileDefinitions(shifuId),
          refreshVariableUsage(shifuId),
        ]);
      }
      setHideUnusedMode(false);
      writeHideModeToStorage(shifuId, false);
    } catch (error) {
      console.error(error);
    }
  };

  const syncHiddenVariablesToUsage = useCallback(
    async (
      shifuId: string,
      options?: { unusedKeys?: string[]; hiddenKeys?: string[] },
    ) => {
      if (!shifuId || !hideUnusedMode) {
        return;
      }
      const storedHidden = readHiddenFromStorage(shifuId);
      const resolvedHiddenKeys =
        options?.hiddenKeys ??
        (storedHidden.length ? storedHidden : hiddenVariables);
      let resolvedUnusedKeys = options?.unusedKeys;
      if (!resolvedUnusedKeys) {
        const usage = await refreshVariableUsage(shifuId);
        if (!usage) {
          return;
        }
        resolvedUnusedKeys = usage?.unused_keys || [];
      }
      if (!resolvedUnusedKeys) {
        return;
      }

      const unusedSet = new Set(resolvedUnusedKeys);
      const keysToUnhide = resolvedHiddenKeys.filter(
        key => !unusedSet.has(key),
      );

      if (!keysToUnhide.length) {
        return;
      }

      let appliedList: ProfileItem[] | null = null;
      const applyUpdate = async (keys: string[], hidden: boolean) => {
        if (!keys.length) return;
        const list = await api.updateProfileHiddenState({
          parent_id: shifuId,
          profile_keys: keys,
          hidden,
        });
        if (list) {
          appliedList = list as ProfileItem[];
        }
      };

      try {
        // Only unhide keys that became used to keep manual hides stable.
        await applyUpdate(keysToUnhide, false);
        if (appliedList) {
          const existingCache = profileDefinitionCacheRef.current[shifuId];
          applyProfileDefinitionList(appliedList, shifuId);
          const updatedCache = profileDefinitionCacheRef.current[shifuId];
          if (updatedCache) {
            updatedCache.unusedKeys = resolvedUnusedKeys;
          }
        } else {
          delete profileDefinitionCacheRef.current[shifuId];
          await refreshProfileDefinitions(shifuId);
        }
      } catch (error) {
        console.error(error);
      }
    },
    [
      applyProfileDefinitionList,
      hideUnusedMode,
      hiddenVariables,
      refreshProfileDefinitions,
      refreshVariableUsage,
    ],
  );

  const getMdflowSave = (payload?: SaveMdflowPayload) => {
    const draft = lessonDraftRef.current;
    if (
      draft?.persisted === undefined ||
      !draft.loaded ||
      autosavePaused ||
      draft.conflicted ||
      failedDraftsRef.current.has(draft.outlineId) ||
      restoresByOutlineRef.current.has(draft.outlineId) ||
      (payload?.outline_bid ?? currentNode?.bid) !== draft.outlineId ||
      (payload?.shifu_bid ?? currentShifu?.bid) !== draft.shifuId
    ) {
      return;
    }
    const data = payload?.data ?? draft.content;
    if (data !== draft.content) {
      return;
    }
    const trackingIdentity = getTrackingIdentityGeneration();
    return () =>
      persistMdflow(draft, data, trackingIdentity, {
        revision: payload?.base_revision,
      });
  };

  const persistMdflow = async (
    draft: LessonDraft,
    data: string,
    trackingIdentity: number,
    {
      revision,
      explicitRetry = false,
    }: {
      revision?: number;
      explicitRetry?: boolean;
    } = {},
  ) => {
    const { shifuId, outlineId } = draft;
    const recoveryGeneration = draft.recoveryGeneration;
    const saves = savesByOutlineRef.current;
    const previousSave = saves.get(outlineId);
    if (
      draft.conflicted ||
      (!previousSave &&
        data === draft.persisted &&
        !failedDraftsRef.current.has(outlineId))
    ) {
      return;
    }
    let writeCounted = false;
    const countWrite = () => {
      if (!writeCounted) {
        writeCounted = true;
        setPendingLessonSaves(count => count + 1);
      }
    };
    const settleWrite = () => {
      if (writeCounted) {
        writeCounted = false;
        setPendingLessonSaves(count => count - 1);
      }
    };
    // A matching snapshot shares the previous write's status until it retries.
    if (previousSave?.draft !== draft || previousSave.data !== data) {
      countWrite();
    }
    const save = (async () => {
      if (previousSave) {
        draft.queuedSaveCleanups.add(settleWrite);
        await previousSave.promise.catch(() => undefined);
        draft.queuedSaveCleanups.delete(settleWrite);
      }
      const retained = failedDraftsRef.current.get(outlineId);
      if (
        draft.conflicted ||
        draft.recoveryGeneration !== recoveryGeneration ||
        retained?.failure.reason === 'conflict' ||
        (retained?.failure.reason === 'validation' && !explicitRetry) ||
        (!retained && data === draft.persisted)
      ) {
        return;
      }
      countWrite();
      const target = { shifu_bid: shifuId, outline_bid: outlineId };
      let recoveryRevision: number | undefined;
      if (retained) {
        // Read the revision before the body so a concurrent edit cannot give
        // an old body the authority to replace a newer revision.
        const meta: DraftMeta = await api.getShifuDraftMeta(target);
        if (meta?.deleted) {
          retainFailedSave(draft, 'conflict');
          return;
        }
        if (!Number.isInteger(meta?.revision) || meta.revision < 0) {
          throw new Error('Could not verify the saved lesson revision');
        }
        const serverContent: string = (await api.getMdflow(target)) ?? '';
        if (serverContent === draft.content) {
          const confirmedMeta: DraftMeta = await api.getShifuDraftMeta(target);
          if (
            confirmedMeta?.revision !== meta.revision ||
            confirmedMeta.deleted
          ) {
            throw new Error(
              'The saved revision changed while verifying the lesson',
            );
          }
          draft.persisted = serverContent;
          draft.revision = confirmedMeta.revision;
          if (lessonDraftRef.current === draft) {
            setBaseRevision(confirmedMeta.revision);
            setLatestDraftMeta(confirmedMeta);
          }
          if (serverContent === draft.content) {
            clearFailedSave(draft);
          }
          return;
        }
        if (serverContent !== draft.persisted) {
          retainFailedSave(draft, 'conflict');
          return;
        }
        recoveryRevision = meta.revision;
      }
      // A queued write may be older than the retained editor snapshot.
      const writeData = retained ? draft.content : data;
      let result;
      let outcome: 'success' | 'conflict' | 'failed' = 'failed';
      try {
        const write =
          recoveryRevision === undefined ? api.saveMdflow : api.recoverMdflow;
        result = await write({
          ...target,
          data: writeData,
          base_revision:
            recoveryRevision ?? revision ?? draft.revision ?? undefined,
        });
        outcome = 'success';
      } catch (error: any) {
        if (error?.code !== 4007) {
          const canCorrect =
            error?.code === RESERVED_PROFILE_KEY_CODE ||
            retained?.failure.reason === 'validation';
          retainFailedSave(draft, canCorrect ? 'validation' : 'failed');
          // Recovery owns the next revision check, even if a background
          // check paused this lesson while the rejected write was pending.
          updateLessonDraftConflict(draft, false);
          if (lessonDraftRef.current === draft) {
            setHasDraftConflict(false);
            setAutosavePaused(false);
            debouncedAutoSaveRef.current.cancel();
          }
          throw error;
        }
        outcome = 'conflict';
      } finally {
        // A following metadata read does not extend the write status.
        settleWrite();
        try {
          if (getTrackingIdentityGeneration() === trackingIdentity) {
            void trackEvent('creator_lesson_draft_save_result', {
              outcome,
            }).catch(() => undefined);
          }
        } catch {
          // Analytics failures must not interrupt saves or conflict handling.
        }
      }

      if (outcome === 'conflict') {
        retainFailedSave(draft, 'conflict');
        updateLessonDraftConflict(draft, true);
        if (lessonDraftRef.current === draft) {
          setHasDraftConflict(true);
          setAutosavePaused(true);
          debouncedAutoSaveRef.current.cancel();
          await loadDraftMeta(shifuId, outlineId);
        }
        return;
      }

      draft.persisted = writeData;
      if (typeof result?.new_revision === 'number') {
        draft.revision = result.new_revision;
        if (lessonDraftRef.current === draft) {
          setBaseRevision(draft.revision);
        }
      }
      setLastSaveTime(new Date());
      if (writeData === draft.content) {
        clearFailedSave(draft);
      }
      if (lessonDraftRef.current === draft) {
        await loadDraftMeta(shifuId, outlineId);
      }
    })();
    saves.set(outlineId, { draft, data, promise: save });
    try {
      await save;
    } finally {
      settleWrite();
      if (saves.get(outlineId)?.promise === save) {
        saves.delete(outlineId);
      }
    }
  };

  const saveMdflow = async (
    payload?: SaveMdflowPayload,
    acceptedFailures: readonly FailedLessonSave[] = [],
  ) => {
    const save = getMdflowSave(payload);
    if (save) {
      // This snapshot also covers edits waiting on the debounce timer.
      debouncedAutoSaveRef.current.cancel();
    }
    const savingCurrentLesson = save?.();
    if (payload) {
      await savingCurrentLesson;
      return;
    }

    // Course preview and publish consume saved drafts from every lesson.
    const shifuId = currentShifu?.bid ?? '';
    const assertSameCourse = () => {
      if (latestCourseStateRef.current.currentShifuBid !== shifuId) {
        throw new Error('The course changed while preparing its draft');
      }
    };
    const getPendingCourseSaves = () =>
      [...savesByOutlineRef.current.values()]
        .filter(({ draft }) => draft.shifuId === shifuId)
        .map(({ promise }) => promise);
    assertSameCourse();
    let pending = getPendingCourseSaves();
    if (savingCurrentLesson) {
      pending.push(savingCurrentLesson);
    }
    const waitedFor = new Set<Promise<void>>();
    while (pending.length) {
      pending.forEach(promise => waitedFor.add(promise));
      // Failed writes remain represented by their retained snapshots.
      await Promise.allSettled(pending);
      assertSameCourse();
      debouncedAutoSaveRef.current.flush();
      pending = getPendingCourseSaves().filter(
        promise => !waitedFor.has(promise),
      );
    }
    const failures = listFailedLessonSaves(shifuId);
    if (failures.some(failure => !acceptedFailures.includes(failure))) {
      throw new UnresolvedLessonSavesError(failures);
    }
  };

  const recoverLessonSave = async (
    failure: FailedLessonSave,
    action: 'retry' | 'discard',
  ) => {
    const retained = failedDraftsRef.current.get(failure.outlineId);
    if (
      !retained ||
      retained.failure !== failure ||
      failure.shifuId !== latestCourseStateRef.current.currentShifuBid ||
      recoveringLessonsRef.current.has(failure.outlineId)
    ) {
      return;
    }
    const { draft } = retained;
    const { shifuId, outlineId } = draft;
    recoveringLessonsRef.current.add(outlineId);
    try {
      if (action === 'retry') {
        await persistMdflow(
          draft,
          draft.content,
          getTrackingIdentityGeneration(),
          { explicitRetry: true },
        );
        return;
      }

      // Keep the local snapshot until the saved draft can be loaded.
      const pending = savesByOutlineRef.current.get(outlineId);
      await pending?.promise.catch(() => undefined);
      if (failedDraftsRef.current.get(outlineId) !== retained) {
        return;
      }
      const target = { shifu_bid: shifuId, outline_bid: outlineId };
      const before: DraftMeta = await api.getShifuDraftMeta(target);
      const serverContent: string | undefined = before?.deleted
        ? undefined
        : ((await api.getMdflow(target)) ?? '');
      const meta: DraftMeta = await api.getShifuDraftMeta(target);
      if (failedDraftsRef.current.get(outlineId) !== retained) {
        return;
      }
      if (
        !Number.isInteger(meta?.revision) ||
        meta.revision !== before?.revision ||
        Boolean(meta.deleted) !== Boolean(before?.deleted)
      ) {
        throw new Error('The saved revision changed while loading the lesson');
      }
      draft.persisted = serverContent;
      draft.content = serverContent ?? '';
      draft.revision = meta.revision;
      updateLessonDraftConflict(draft, false);
      if (lessonDraftRef.current === draft) {
        setMdflow(draft.content);
        setIsMdflowLoaded(serverContent !== undefined);
        setBaseRevision(draft.revision);
        setLatestDraftMeta(meta);
        setHasDraftConflict(false);
        setAutosavePaused(false);
      }
      clearFailedSave(draft);
    } finally {
      recoveringLessonsRef.current.delete(outlineId);
    }
  };

  const getRetainedLessonContent = (failure: FailedLessonSave) => {
    const retained = failedDraftsRef.current.get(failure.outlineId);
    if (
      retained?.failure === failure &&
      failure.shifuId === latestCourseStateRef.current.currentShifuBid
    ) {
      return retained.content;
    }
  };

  const setCurrentMdflow = (value: string) => {
    const draft = lessonDraftRef.current;
    const retained = draft && failedDraftsRef.current.get(draft.outlineId);
    if (
      draft?.persisted === undefined ||
      !draft.loaded ||
      (retained && retained.failure.reason !== 'validation') ||
      draft.outlineId !== currentNode?.bid ||
      draft.shifuId !== currentShifu?.bid
    ) {
      return;
    }
    draft.content = value;
    if (retained) {
      retainFailedSave(draft, 'validation');
    }
    setMdflow(value);
  };

  const getCurrentMdflow = () => lessonDraftRef.current?.content ?? '';

  const hasUnsavedMdflow = (outlineId?: string, value?: string) => {
    const draft = lessonDraftRef.current;
    if (
      draft?.persisted === undefined ||
      (outlineId && outlineId !== draft.outlineId)
    ) {
      return false;
    }
    const latest = value ?? draft.content;
    const pending = savesByOutlineRef.current.get(draft.outlineId);
    return (
      latest !== draft.persisted || Boolean(pending && pending.data !== latest)
    );
  };

  const removePlaceholderLessons = (nodes: Outline[] = []): Outline[] => {
    return nodes
      .filter(node => node.id !== 'new_lesson')
      .map(node => ({
        ...node,
        children: removePlaceholderLessons(node.children || []),
      }));
  };

  const findNodeInList = (nodes: Outline[], id: string): Outline | null => {
    for (const node of nodes) {
      if (node.id === id) return node;
      const found = findNodeInList(node.children || [], id);
      if (found) return found;
    }
    return null;
  };

  const insertPlaceholderChapter = () => {
    if (chapters.some(ch => ch.id === 'new_chapter')) return;

    const placeholder: Outline = {
      id: 'new_chapter',
      bid: 'new_chapter',
      name: '',
      parent_bid: '',
      children: [],
      depth: 0,
      position: '',
      is_hidden: false,
    };

    setChapters([...chapters, placeholder]);

    setCataData({
      ...cataData,
      ['new_chapter']: {
        ...placeholder,
        parentId: '',
        status: 'new',
      },
    });

    setFocusId('new_chapter');
  };

  const insertPlaceholderLesson = (parent: Outline) => {
    if (!parent) return;

    let addedPlaceholder: Outline | null = null;
    let placeholderParentId: string | null = null;

    setChapters(prev => {
      const cleaned = removePlaceholderLessons(prev);
      const parentNode = findNodeInList(cleaned, parent.id);
      if (!parentNode) {
        return cleaned;
      }

      if (parentNode.children?.some(ch => ch.id === 'new_lesson')) {
        return cleaned;
      }

      const placeholder: Outline = {
        id: 'new_lesson',
        bid: 'new_lesson',
        name: '',
        parent_bid: parentNode.id,
        children: [],
        depth: (parentNode.depth || parent.depth || 0) + 1,
        position: '',
        is_hidden: false,
      };

      parentNode.children = [...(parentNode.children || []), placeholder];
      parentNode.collapsed = false;
      addedPlaceholder = placeholder;
      placeholderParentId = parentNode.id;
      return cleaned;
    });

    // prevent duplicate placeholder lesson
    setCataData(prev => {
      const next = { ...prev };
      delete next['new_lesson'];
      if (addedPlaceholder && placeholderParentId) {
        next['new_lesson'] = {
          ...addedPlaceholder,
          parentId: placeholderParentId,
          status: 'new',
        };
      }
      return next;
    });

    if (addedPlaceholder) {
      setFocusId('new_lesson');
    }
  };

  const value: ShifuContextType = {
    currentShifu,
    chapters,
    isLoading,
    isSaving: isSaving || pendingLessonSaves > 0,
    error,
    lastSaveTime,
    focusId,
    cataData,
    blocks,
    currentNode,
    models,
    mdflow,
    isMdflowLoaded,
    variables,
    hiddenVariables,
    systemVariables,
    unusedVariables,
    hideUnusedMode,
    baseRevision,
    latestDraftMeta,
    hasDraftConflict,
    autosavePaused,
    failedLessonSaves: failedLessonSaves.filter(
      failure => failure.shifuId === currentShifu?.bid,
    ),
    actions: {
      setFocusId,
      addRootOutline,
      setChapters,
      loadShifu,
      loadChapters,
      syncCourseFromRemote,
      createChapter,
      updateOutline,
      addSubOutline,
      addSiblingOutline,
      removeOutline,
      createSiblingUnit,
      createOutline,
      updateChapterOrder,
      setBlocks,
      autoSaveBlocks,
      setCurrentNode: internalSetCurrentNode,
      loadModels,
      reorderOutlineTree,
      loadMdflow,
      retryMdflow,
      saveMdflow,
      recoverLessonSave,
      getRetainedLessonContent,
      hasRetainedLessonSave,
      loadDraftMeta,
      loadMdflowHistory,
      loadMdflowHistoryVersionDetail,
      restoreMdflowHistory,
      setLatestDraftMeta,
      setDraftConflict,
      setAutosavePaused,
      parseMdflow,
      prepareDebugSession,
      hideUnusedVariables,
      restoreHiddenVariables,
      hideVariableByKey,
      syncHiddenVariablesToUsage,
      unhideVariablesByKeys: async (shifuId: string, keys: string[]) => {
        if (!keys.length) return;
        try {
          const list = await api.updateProfileHiddenState({
            parent_id: shifuId,
            profile_keys: keys,
            hidden: false,
          });
          if (list) {
            applyProfileDefinitionList(list as ProfileItem[], shifuId);
            logProfileAction('unhide_by_keys', shifuId, list as ProfileItem[], {
              requestedKeys: keys,
            });
            await refreshVariableUsage(shifuId);
          } else {
            delete profileDefinitionCacheRef.current[shifuId];
            await Promise.all([
              refreshProfileDefinitions(shifuId),
              refreshVariableUsage(shifuId),
            ]);
          }
        } catch (error) {
          console.error(error);
        }
      },
      refreshProfileDefinitions,
      refreshVariableUsage,
      setCurrentMdflow,
      getCurrentMdflow,
      hasUnsavedMdflow,
      flushAutoSaveBlocks,
      cancelAutoSaveBlocks,
      insertPlaceholderChapter,
      insertPlaceholderLesson,
      removePlaceholderOutline,
    },
  };

  return (
    <ShifuContext.Provider value={value}>{children}</ShifuContext.Provider>
  );
};

export const useShifu = (): ShifuContextType => {
  const context = useContext(ShifuContext);
  if (context === undefined) {
    throw new Error('useShifu must be used within a ShifuProvider');
  }
  return context;
};
