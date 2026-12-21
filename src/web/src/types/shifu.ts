export type ModelIndex = '1' | '2' | '3' | '4' | '5' | '6' | '7' | '8' | '9';

import type { DebugSessionPreparation } from '@/types/debug-session';
import type { LearningPermission } from '@/api/learning';

export type BlockType =
  | 'content'
  | 'button'
  | 'login'
  | 'payment'
  | 'options'
  | 'goto'
  | 'input';

export interface ModelOption {
  value: string;
  label: string;
  creditMultiplier?: number | null;
  creditMultiplierLabel?: string;
  isDefault?: boolean;
  disabled?: boolean;
}

export interface CourseDictationSettings {
  dictation_model?: string;
  dictation_models?: string[];
  default_dictation_model?: string;
}

export interface Shifu extends CourseDictationSettings {
  bid: string;
  name?: string;
  description?: string;
  avatar?: string;
  preview_url?: string;
  url?: string;
  state?: number;
  is_favorite?: boolean;
  readonly?: boolean;
  archived?: boolean;
  created_user_bid?: string;
  can_manage_archive?: boolean;
  can_manage_permissions?: boolean;
  is_guide_course?: boolean;
  canPublish?: boolean;
  ask_enabled_status?: number;
  ask_model?: string;
  ask_system_prompt?: string;
  follow_up_mode?: 'text' | 'live_voice';
  ask_provider_config?: {
    provider?: string;
    mode?: string;
    config?: Record<string, any>;
  };
  tts_enabled?: boolean;
}

export interface Outline {
  id: string;
  bid: string;
  parent_bid?: string;
  parentId?: string;
  position?: string;
  name?: string;
  children?: Outline[];
  depth?: number;
  status?: 'new' | 'edit' | 'saving';
  shifu_bid?: string;
  is_hidden?: boolean;
  type?: LearningPermission;
  collapsed?: boolean;
}

export interface LessonCreationSettings {
  name: string;
  learningPermission?: LearningPermission;
  isHidden: boolean;
}

export interface Block {
  bid: string;
  properties: any;
  type: string;
  variable_bids: string[];
  resource_bids: string[];
}

export interface ColorSetting {
  color: string;
  text_color: string;
}

export interface ProfileItem {
  profile_id?: string;
  profile_key: string;
  color_setting: ColorSetting;
  profile_type: string;
  profile_scope?: string;
  profile_scope_str?: string;
  profile_remark?: string;
  is_hidden?: boolean;
}

export interface ProfileItemDefinition {
  profile_id: string;
  profile_key: string;
  value: string;
}

export interface DraftMeta {
  revision: number;
  updated_at?: string | null;
  deleted?: number;
  updated_user?: {
    user_bid?: string;
    phone?: string;
  } | null;
}

export interface MdflowHistoryItem {
  version_id: number;
  updated_at?: string | null;
  updated_user_bid?: string;
  updated_user_name?: string;
}

export interface MdflowHistoryListResult {
  items: MdflowHistoryItem[];
}

export interface MdflowHistoryVersionDetail {
  version_id: number;
  content: string;
  updated_at?: string | null;
  updated_user_bid?: string;
  updated_user_name?: string;
}

export interface MdflowHistoryRestoreResult {
  restored: boolean;
  new_revision?: number;
  lesson_deleted?: boolean;
}

export interface FailedLessonSave {
  shifuId: string;
  outlineId: string;
  lessonName: string;
  reason: 'failed' | 'conflict' | 'validation';
}

export interface ShifuState {
  currentShifu: Shifu | null;
  chapters: Outline[];
  isLoading: boolean;
  isSaving: boolean;
  lastSaveTime: Date | null;
  error: string | null;
  focusId: string | null;
  cataData: { [x: string]: Outline };
  blocks: Block[];
  currentNode: Outline | null;
  models: ModelOption[];
  mdflow: string;
  isMdflowLoaded: boolean;
  variables: string[];
  hiddenVariables: string[];
  systemVariables: Record<string, string>[];
  unusedVariables: string[];
  hideUnusedMode: boolean;
  baseRevision: number | null;
  latestDraftMeta: DraftMeta | null;
  hasDraftConflict: boolean;
  autosavePaused: boolean;
  failedLessonSaves: FailedLessonSave[];
}

export interface ApiResponse<T> {
  code: number;
  message: string;
  data: T;
}

export interface SaveBlockListResult {
  blocks: Block[];
  error_messages: Record<string, string>;
}

export interface ReorderOutlineItemDto {
  bid: string;
  children: ReorderOutlineItemDto[];
}

// Snapshot payload for mdflow saving to avoid relying on mutable state
export interface SaveMdflowPayload {
  shifu_bid?: string;
  outline_bid?: string;
  data?: string;
  base_revision?: number;
}

export interface LoadMdflowOptions {
  canApply?: () => boolean;
}

export interface ShifuActions {
  addRootOutline: (settings: LessonCreationSettings) => Promise<void>;
  loadShifu: (shifuId: string, options?: { silent?: boolean }) => Promise<void>;
  loadChapters: (
    shifuId: string,
    options?: {
      autoSelectFirstLesson?: boolean;
      preferredLessonBid?: string;
    },
  ) => Promise<void>;
  /**
   * Apply course, outline, and prompt changes written outside this editor
   * (another tab or the course-creator skill). Cheap when nothing changed, and
   * skipped while an outline is being edited locally.
   */
  syncCourseFromRemote: (shifuId: string) => Promise<void>;
  createChapter: (chapter: Omit<Outline, 'chapter_id'>) => Promise<void>;
  setChapters: (chapters: Outline[]) => void;
  setFocusId: (id: string) => void;
  updateOutline: (id: string, chapter: Outline) => Promise<void>;
  addSubOutline: (
    parent: Outline,
    settings: LessonCreationSettings,
  ) => Promise<void>;
  addSiblingOutline: (
    item: Outline,
    settings: LessonCreationSettings,
  ) => Promise<void>;
  removeOutline: (item: Outline) => Promise<void>;
  createOutline: (outline: Outline) => Promise<void>;
  createSiblingUnit: (chapter: Outline) => Promise<void>;
  updateChapterOrder: (
    move_chapter_id: string,
    move_to_parent_id?: string,
    chapterIds?: string[],
  ) => Promise<void>;
  setBlocks: (blocks: Block[]) => void;
  autoSaveBlocks: (
    payload?: SaveMdflowPayload,
  ) => Promise<ApiResponse<SaveBlockListResult> | null>;
  flushAutoSaveBlocks: (payload?: SaveMdflowPayload) => void;
  cancelAutoSaveBlocks: () => void;
  setCurrentNode: (node: Outline) => void;
  loadModels: () => Promise<void>;
  reorderOutlineTree: (outlines: ReorderOutlineItemDto[]) => Promise<void>;
  loadMdflow: (
    outlineId: string,
    shifuId: string,
    options?: LoadMdflowOptions,
  ) => Promise<boolean>;
  retryMdflow: (
    outlineId: string,
    shifuId: string,
  ) => Promise<boolean> | undefined;
  saveMdflow: (
    payload?: SaveMdflowPayload,
    acceptedFailures?: readonly FailedLessonSave[],
  ) => Promise<void>;
  recoverLessonSave: (
    failure: FailedLessonSave,
    action: 'retry' | 'discard',
  ) => Promise<void>;
  getRetainedLessonContent: (failure: FailedLessonSave) => string | undefined;
  hasRetainedLessonSave: (outlineId: string) => boolean;
  loadDraftMeta: (
    shifuId: string,
    outlineId?: string,
  ) => Promise<DraftMeta | null>;
  loadMdflowHistory: (
    shifuId: string,
    outlineId: string,
    limit?: number,
  ) => Promise<MdflowHistoryItem[]>;
  loadMdflowHistoryVersionDetail: (
    shifuId: string,
    outlineId: string,
    versionId: number,
  ) => Promise<MdflowHistoryVersionDetail | null>;
  restoreMdflowHistory: (
    shifuId: string,
    outlineId: string,
    versionId: number,
    baseRevision?: number | null,
  ) => Promise<MdflowHistoryRestoreResult | null>;
  setBaseRevision: (revision: number | null) => void;
  setLatestDraftMeta: (meta: DraftMeta | null) => void;
  setDraftConflict: (value: boolean) => void;
  setAutosavePaused: (value: boolean) => void;
  setCurrentMdflow: (value: string) => void;
  getCurrentMdflow: () => string;
  hasUnsavedMdflow: (outlineId?: string, value?: string) => boolean;
  parseMdflow: (
    value: string,
    shifuId: string,
    outlineId: string,
  ) => Promise<void>;
  prepareDebugSession: (
    mdflow: string,
    shifuBid: string,
    outlineBid: string,
  ) => Promise<DebugSessionPreparation>;
  hideUnusedVariables: (shifuId: string) => Promise<void>;
  restoreHiddenVariables: (shifuId: string) => Promise<void>;
  hideVariableByKey: (shifuId: string, key: string) => Promise<void>;
  unhideVariablesByKeys: (shifuId: string, keys: string[]) => Promise<void>;
  refreshProfileDefinitions: (
    shifuId: string,
    options?: { forceRefresh?: boolean },
  ) => Promise<{
    list: ProfileItem[];
    systemVariableKeys: string[];
    unusedKeys?: string[];
  }>;
  refreshVariableUsage: (shifuId: string) => Promise<{
    used_keys?: string[];
    unused_keys?: string[];
  } | null>;
  syncHiddenVariablesToUsage: (
    shifuId: string,
    options?: { unusedKeys?: string[]; hiddenKeys?: string[] },
  ) => Promise<void>;
  insertPlaceholderChapter: () => void;
  insertPlaceholderLesson: (parent: Outline) => void;
  removePlaceholderOutline: (outline: Outline) => void;
}

export interface ShifuContextType extends ShifuState {
  actions: ShifuActions;
}

export interface AIBlockProperties {
  prompt: string;
  profiles?: string[];
  other_conf?: string;
}

export interface SolidContentBlockProperties {
  content: string;
  profiles?: string[];
}

export interface LabelDTO {
  lang: Record<string, string>;
}

export interface ContentDTO {
  content: string;
  llm_enabled: boolean;
}

export interface ButtonDTO {
  label: LabelDTO;
}

export interface InputDTO {
  placeholder: LabelDTO;
  prompt: string;
  result_variable_bids: string[];
}

export interface OptionItemDTO {
  label: LabelDTO;
  value: string;
}

export interface OptionsDTO {
  result_variable_bid: string;
  options: OptionItemDTO[];
}

export interface GotoConditionDTO {
  destination_type: string;
  destination_bid: string;
  value: string;
}

export interface GotoDTO {
  conditions: GotoConditionDTO[];
}

export interface BlockDTO {
  bid: string;
  type: string;
  properties: ContentDTO | ButtonDTO | InputDTO | OptionsDTO | GotoDTO;
  variable_bids: string[];
  resource_bids: string[];
}

export interface UIBlockDTO {
  data: BlockDTO;
  id: string;
  onPropertiesChange: (properties: BlockDTO) => void;
  onChanged: (changed: boolean) => void;
  onEditChange: (isEdit: boolean) => void;
  isEdit: boolean;
  isChanged: boolean;
}
