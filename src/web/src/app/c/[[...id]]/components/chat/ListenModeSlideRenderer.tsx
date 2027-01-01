import {
  memo,
  useCallback,
  useEffect,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
} from 'react';
import { useTranslation } from 'react-i18next';
import Image from 'next/image';
import { createPortal } from 'react-dom';
import { Maximize2 } from 'lucide-react';
import { getDocumentFullscreenElement } from '@/lib/browser-fullscreen';
import { resolveSiblingBlockBid } from '@/lib/chat-interaction-rewind';
import { cn } from '@/lib/utils';
import { Avatar, AvatarImage } from '@/components/ui/Avatar';
import { LoadingDots } from '@/components/loading';
import {
  Popover,
  PopoverContent,
  PopoverTrigger,
} from '@/components/ui/Popover';
import { lessonFeedbackInteractionDefaultValueOptions } from '@/lib/lesson-feedback-interaction-defaults';
import { resolveInteractionSubmission } from '@/lib/interaction-user-input';
import { DictationInputAction } from '@/components/dictation/DictationInputAction';
import { useLearnerImages } from '@/hooks/use-learner-images';
import {
  serializeLearnerImageSubmission,
  toMarkdownFlowImageUserInput,
  splitInteractionImages,
} from '@/lib/learner-images';

import { isLessonFeedbackInteractionContent } from '@/lib/lesson-feedback-interaction';
import {
  isSystemInteractionContent,
  localizeSystemInteractionContent,
} from '@/lib/system-interaction';
import { type OnSendContentParams } from 'markdown-flow-ui/renderer';
import {
  Slide,
  type Element as SlideElement,
  type ElementSubtitleCue,
  type MobileViewMode,
  type SlidePlayerCustomActionContext,
} from 'markdown-flow-ui/slide';
import {
  ChatContentItemType,
  type ChatContentItem,
} from './use-lesson-conversation';
import {
  hasPlayableListenAudioForItem,
  resolveListenSlideAudioSource,
  resolveListenSlideElementType,
  resolveListenSlideSubtitleCues,
} from './listen-mode-utils';
import {
  buildListenMarkerSequenceKey,
  getListenMarkerIdentityKey,
  reconcileListenPlaybackStepCount,
  resetListenPlaybackStateForSequence,
  resolveCurrentStepAudioCompletion,
  type ListenPlaybackState,
} from './listen-playback-state';
import {
  applyListenPlaybackSpeedToAudioElement,
  LISTEN_PLAYBACK_SPEED_OPTIONS,
  readListenPlaybackSpeedFromStorage,
  type ListenPlaybackSpeed,
  writeListenPlaybackSpeedToStorage,
} from './listen-playback-speed';
import {
  clearListenPlaybackCheckpoint,
  readListenPlaybackCheckpoint,
  writeListenPlaybackCheckpoint,
} from './listen-playback-checkpoint';
import { useTracking } from '@/hooks/use-tracking';
import { usePlaceholderAcceptedTracking } from '@/hooks/use-placeholder-accepted-tracking';
import AskBlock from './AskBlock';
import type { AskMessage } from './AskBlock';
import AskIcon from '@/assets/learner/light/icon-ask.svg';
import './listen-mode-renderer.scss';
import { useListenContentData } from './use-listen-mode';
import { buildAskListByAnchorElementBid } from './ask-state';
import { useAskStateStore } from './use-ask-state-store';
import { DEFAULT_LISTEN_MOBILE_VIEW_MODE } from './listen-mode-types';
import {
  isListenLessonFeedbackPromptReady,
  LESSON_FEEDBACK_TAIL_INTERACTION_SETTLE_DELAY_MS,
  shouldDelayListenFeedbackPromptForTailInteraction,
} from './lesson-feedback-prompt-state';
import { requestClassroomBrowserFullscreen } from '../learning-mode-url';
import LearnerCourseShareButton from '../LearnerCourseShareButton';
import { resolveMarkdownFlowLocale } from '@/lib/markdown-flow-locale';
import type { AskPresentationMode } from './live-voice-ask-mode';
import type { LiveVoiceAskController } from '@/components/live-ask/use-live-voice-ask';

type ListenSlideElement = SlideElement & {
  blockBid?: string;
  interaction_question?: string;
  page?: number;
  is_audio_streaming?: boolean;
  isAudioStreaming?: boolean;
  ask_list?: AskMessage[];
  subtitle_cues?: ElementSubtitleCue[];
  // Identity seed for elements whose `content` is a React node rather than a
  // string. The reuse fingerprint cannot inspect a node, so such elements must
  // declare what makes them distinct or they all collapse into one cache entry.
  fingerprintSeed?: string;
};

type ListenSlideElementCacheEntry = {
  element: ListenSlideElement;
  fingerprint: string;
};

const SYSTEM_PROFILE_VARIABLE_NAMES = new Set([
  'sys_user_nickname',
  'sys_user_language',
  'sys_user_background',
]);

const CLASSROOM_PAGE_SHORTCUT_KEY_MAP: Record<
  string,
  'ArrowLeft' | 'ArrowRight'
> = {
  ArrowUp: 'ArrowLeft',
  PageUp: 'ArrowLeft',
  ArrowDown: 'ArrowRight',
  PageDown: 'ArrowRight',
};

const SLIDE_SHORTCUT_IGNORE_SELECTOR = [
  'input',
  'textarea',
  'select',
  '[contenteditable]:not([contenteditable="false"])',
  '[role="textbox"]',
  '[role="slider"]',
  '[role="listbox"]',
  '[role="combobox"]',
  '[role="tablist"]',
  '[role="menu"]',
  '[role="tree"]',
  '[role="grid"]',
  '[data-player-keyboard-shortcuts-ignore="true"]',
].join(', ');

const CLASSROOM_SPACE_NATIVE_ACTION_SELECTOR = "button, [role='button']";

const isClassroomSpaceShortcutEvent = (event: KeyboardEvent) => {
  const normalizedKey = event.key.toLowerCase();
  return (
    event.code === 'Space' || event.key === ' ' || normalizedKey === 'spacebar'
  );
};

const resolveClassroomPageShortcutKey = (
  event: KeyboardEvent,
): 'ArrowLeft' | 'ArrowRight' | null => {
  const mappedKey = CLASSROOM_PAGE_SHORTCUT_KEY_MAP[event.key];
  if (mappedKey) {
    return mappedKey;
  }

  if (isClassroomSpaceShortcutEvent(event)) {
    return 'ArrowRight';
  }

  return null;
};

const shouldIgnoreSlideShortcutEvent = (event: KeyboardEvent) => {
  if (
    event.defaultPrevented ||
    event.altKey ||
    event.ctrlKey ||
    event.metaKey ||
    event.shiftKey
  ) {
    return true;
  }

  const target = event.target;
  if (!(target instanceof Element)) {
    return false;
  }

  return Boolean(
    target.closest(SLIDE_SHORTCUT_IGNORE_SELECTOR) ||
    (isClassroomSpaceShortcutEvent(event) &&
      target.closest(CLASSROOM_SPACE_NATIVE_ACTION_SELECTOR)),
  );
};

type ListenSlidePresentationVariant = 'listen' | 'classroom';
const EMPTY_PENDING_AUDIO_BACKFILL_ELEMENT_BIDS: ReadonlySet<string> =
  new Set();
const trackedSlideTimelineExposureScopes = new Set<string>();

interface ListenModeSlideRendererProps {
  items: ChatContentItem[];
  mobileStyle: boolean;
  chatRef: React.RefObject<HTMLDivElement>;
  variant?: ListenSlidePresentationVariant;
  isLoading?: boolean;
  isGenerating?: boolean;
  sectionTitle?: string;
  titleLanguage?: string;
  contentLanguage?: string;
  courseName?: string;
  courseAvatar?: string;
  lessonId?: string;
  shifuBid?: string;
  previewMode?: boolean;
  lessonStatus?: string;
  onSend?: (content: OnSendContentParams, blockBid: string) => void;
  onPlayerVisibilityChange?: (visible: boolean) => void;
  onPlaybackStateChange?: (state: {
    isAudioPlaying: boolean;
    isAudioSequenceActive: boolean;
  }) => void;
  onLessonFeedbackPromptStateChange?: (ready: boolean) => void;
  onMobileViewModeChange?: (viewMode: MobileViewMode) => void;
  pausePlaybackWhen?: boolean;
  liveVoice?: LiveVoiceAskController;
  disableInteractionEdits?: boolean;
  askMode?: AskPresentationMode;
  pendingAudioBackfillElementBids?: ReadonlySet<string>;
  isNavOpen?: boolean;
}

interface ListenSlidePresentationProfile {
  includeAudio: boolean;
  showLeadingTextPlaceholder: boolean;
  trackBrowserFullscreen: boolean;
  enablePageShortcutBridge: boolean;
  enableCustomActions: boolean;
  pausePlayerCustomActionOnActive: boolean;
  showMobileAskEntry: boolean;
  showAskOverlays: boolean;
  showManualFullscreenButton: boolean;
  disableLoadingOverlay: boolean;
  playerClassName?: string;
}

// Centralize presentation capabilities so listen/classroom differences do not
// spread through the renderer as one-off mode checks.
const LISTEN_SLIDE_PRESENTATION_PROFILES: Record<
  ListenSlidePresentationVariant,
  ListenSlidePresentationProfile
> = {
  listen: {
    includeAudio: true,
    showLeadingTextPlaceholder: true,
    trackBrowserFullscreen: false,
    enablePageShortcutBridge: false,
    enableCustomActions: true,
    pausePlayerCustomActionOnActive: true,
    showMobileAskEntry: true,
    showAskOverlays: true,
    showManualFullscreenButton: false,
    disableLoadingOverlay: false,
  },
  classroom: {
    includeAudio: false,
    showLeadingTextPlaceholder: false,
    trackBrowserFullscreen: true,
    enablePageShortcutBridge: true,
    enableCustomActions: false,
    pausePlayerCustomActionOnActive: false,
    showMobileAskEntry: false,
    showAskOverlays: false,
    showManualFullscreenButton: true,
    disableLoadingOverlay: true,
    playerClassName: 'classroom-slide-player',
  },
};

const resolveListenSlidePresentationProfile = (
  variant: ListenSlidePresentationVariant,
) => LISTEN_SLIDE_PRESENTATION_PROFILES[variant];

type ResolveRenderSequence = (params: {
  item: ChatContentItem;
  itemType: 'content' | 'interaction';
  fallbackSequence: number;
}) => number;

type PlayerCustomActionState = {
  currentElement?: ListenSlideElement;
  isActive: boolean;
};

type PlayerCustomActionContextSnapshot = PlayerCustomActionState & {
  setActive: (active: boolean) => void;
};

interface ListenSlideAskPlayerActionProps {
  actionRef?: React.MutableRefObject<HTMLButtonElement | null>;
  context: SlidePlayerCustomActionContext;
  label: string;
  onContextChange: (snapshot: PlayerCustomActionContextSnapshot) => void;
  disabled?: boolean;
  renderButton?: boolean;
  onActivate?: (element?: ListenSlideElement) => void;
}

const ListenSlideAskPlayerAction = memo(
  ({
    actionRef,
    context,
    label,
    onContextChange,
    disabled = false,
    renderButton = true,
    onActivate,
  }: ListenSlideAskPlayerActionProps) => {
    const { currentElement, isActive, setActive, toggleActive } = context;

    useEffect(() => {
      onContextChange({
        currentElement: currentElement as ListenSlideElement | undefined,
        isActive,
        setActive,
      });
    }, [currentElement, isActive, onContextChange, setActive]);

    const handleClick = useCallback(() => {
      if (disabled) {
        return;
      }

      if (onActivate) {
        onActivate(currentElement as ListenSlideElement | undefined);
        return;
      }

      toggleActive();
    }, [currentElement, disabled, onActivate, toggleActive]);

    if (!renderButton) {
      return null;
    }

    return (
      <button
        aria-label={label}
        aria-pressed={isActive}
        className={cn(
          'slide-player__action',
          isActive && 'slide-player__action--active',
        )}
        onClick={handleClick}
        ref={actionRef}
        type='button'
        disabled={disabled}
      >
        <svg
          xmlns='http://www.w3.org/2000/svg'
          width='32'
          height='32'
          viewBox='0 0 32 32'
          fill='none'
          className='slide-player__icon'
        >
          <path
            d='M26.3445 4.74414C26.4675 5.09781 26.6652 5.42133 26.9246 5.69141C27.184 5.96145 27.499 6.17239 27.8474 6.30957L29.8621 7.10254L27.8474 7.89648C27.499 8.03368 27.184 8.24459 26.9246 8.51465C26.6652 8.78475 26.4675 9.10822 26.3445 9.46191L25.6257 11.5264L24.908 9.46191C24.7849 9.10813 24.5864 8.78479 24.3269 8.51465C24.0674 8.24451 23.7526 8.03368 23.4041 7.89648L21.3894 7.10254L23.4041 6.30957C23.7526 6.17238 24.0674 5.96155 24.3269 5.69141C24.5864 5.42126 24.7849 5.09794 24.908 4.74414L25.6257 2.67871L26.3445 4.74414Z'
            fill='currentColor'
            stroke='currentColor'
            strokeWidth='2'
          />
          <path
            d='M16 3.70312C16.1784 3.70312 16.3558 3.70749 16.5322 3.71484L17.0586 3.74707C17.1746 3.75677 17.2657 3.82138 17.3213 3.95996C17.3818 4.11086 17.3772 4.31265 17.2832 4.4834C17.1747 4.68036 16.9667 4.79221 16.7686 4.7793C16.5128 4.76236 16.2563 4.75294 16 4.75293C9.84302 4.75293 4.81741 9.6034 4.53711 15.6904L4.5332 15.7549L4.5293 15.7959L4.52539 15.8311V27.7031H14.7822L14.834 27.6943L15.0098 27.6631L15.2109 27.6768C15.4715 27.6944 15.7346 27.7031 16 27.7031C22.3375 27.7031 27.4745 22.566 27.4746 16.2285C27.4746 16.0954 27.5582 15.9612 27.6973 15.9004C27.7337 15.8846 27.7698 15.8698 27.8037 15.8545V15.8535C27.9815 15.7729 28.1848 15.7842 28.332 15.8564C28.4673 15.9228 28.5235 16.0181 28.5244 16.1328C28.5247 16.1646 28.5254 16.1966 28.5254 16.2285C28.5253 23.1458 22.9173 28.7529 16 28.7529C15.7108 28.7529 15.4238 28.7438 15.1396 28.7246L15.0674 28.7197L14.9951 28.7324C14.9163 28.7463 14.8343 28.7529 14.75 28.7529H4.875C4.10179 28.7529 3.47468 28.1267 3.47461 27.3535V15.8535C3.47461 15.7964 3.47888 15.7407 3.48535 15.6865L3.4873 15.6641L3.48828 15.6426C3.79411 8.99765 9.27913 3.70312 16 3.70312Z'
            fill='currentColor'
            stroke='currentColor'
            strokeWidth='2'
          />
          <path
            d='M16 11.3262C16.1392 11.3262 16.2726 11.382 16.3711 11.4805C16.4695 11.5789 16.5254 11.7123 16.5254 11.8516V21.9766C16.5254 22.1158 16.4695 22.2492 16.3711 22.3477C16.2726 22.4461 16.1392 22.502 16 22.502C15.8608 22.502 15.7274 22.4461 15.6289 22.3477C15.5304 22.2492 15.4746 22.1158 15.4746 21.9766V11.8516C15.4746 11.7123 15.5304 11.5789 15.6289 11.4805C15.7274 11.382 15.8608 11.3262 16 11.3262ZM11 13.7012C11.1392 13.7012 11.2726 13.757 11.3711 13.8555C11.4696 13.9539 11.5254 14.0873 11.5254 14.2266V19.4766C11.5254 19.6158 11.4696 19.7492 11.3711 19.8477C11.2726 19.9461 11.1392 20.002 11 20.002C10.8608 20.002 10.7274 19.9461 10.6289 19.8477C10.5304 19.7492 10.4746 19.6158 10.4746 19.4766V14.2266L10.4854 14.124C10.5055 14.023 10.555 13.9294 10.6289 13.8555C10.7274 13.757 10.8608 13.7012 11 13.7012ZM21 13.7012C21.1392 13.7012 21.2726 13.757 21.3711 13.8555C21.4695 13.9539 21.5254 14.0873 21.5254 14.2266V19.4766C21.5254 19.6158 21.4695 19.7492 21.3711 19.8477C21.2726 19.9461 21.1392 20.002 21 20.002C20.8608 20.002 20.7274 19.9461 20.6289 19.8477C20.5305 19.7492 20.4746 19.6158 20.4746 19.4766V14.2266C20.4746 14.0873 20.5305 13.9539 20.6289 13.8555C20.7274 13.757 20.8608 13.7012 21 13.7012Z'
            fill='currentColor'
            stroke='currentColor'
            strokeWidth='2'
          />
        </svg>
      </button>
    );
  },
);

ListenSlideAskPlayerAction.displayName = 'ListenSlideAskPlayerAction';

interface ListenPlaybackSpeedPlayerActionProps {
  ariaLabel: string;
  label: string;
  playbackSpeed: ListenPlaybackSpeed;
  portalContainer?: HTMLElement | null;
  onPlaybackSpeedChange: (playbackSpeed: ListenPlaybackSpeed) => void;
}

const ListenPlaybackSpeedPlayerAction = memo(
  ({
    ariaLabel,
    label,
    playbackSpeed,
    portalContainer,
    onPlaybackSpeedChange,
  }: ListenPlaybackSpeedPlayerActionProps) => {
    const { t } = useTranslation();
    const [isOpen, setIsOpen] = useState(false);
    const currentPlaybackSpeedLabel = t(
      'module.chat.listenPlaybackSpeedValue',
      {
        speed: playbackSpeed,
      },
    );

    const handlePlaybackSpeedChange = useCallback(
      (nextPlaybackSpeed: ListenPlaybackSpeed) => {
        onPlaybackSpeedChange(nextPlaybackSpeed);
        setIsOpen(false);
      },
      [onPlaybackSpeedChange],
    );

    return (
      <Popover
        open={isOpen}
        onOpenChange={setIsOpen}
      >
        <PopoverTrigger asChild>
          <button
            aria-label={ariaLabel}
            className='slide-player__action listen-playback-speed-action'
            title={ariaLabel}
            type='button'
          >
            <span className='listen-playback-speed-action__label'>
              {currentPlaybackSpeedLabel}
            </span>
          </button>
        </PopoverTrigger>
        <PopoverContent
          align='center'
          className='listen-playback-speed-popover'
          container={portalContainer}
          side='top'
          sideOffset={8}
        >
          <div
            aria-label={label}
            className='listen-playback-speed-menu'
            role='radiogroup'
          >
            <div className='listen-playback-speed-menu__title'>{label}</div>
            {LISTEN_PLAYBACK_SPEED_OPTIONS.map(option => {
              const isSelected = option === playbackSpeed;
              const optionLabel = t('module.chat.listenPlaybackSpeedValue', {
                speed: option,
              });
              return (
                <button
                  aria-checked={isSelected}
                  aria-label={optionLabel}
                  className={cn(
                    'listen-playback-speed-option',
                    isSelected && 'listen-playback-speed-option--active',
                  )}
                  key={option}
                  onClick={() => handlePlaybackSpeedChange(option)}
                  role='radio'
                  title={optionLabel}
                  type='button'
                >
                  <span className='listen-playback-speed-option__label'>
                    {optionLabel}
                  </span>
                </button>
              );
            })}
          </div>
        </PopoverContent>
      </Popover>
    );
  },
);

ListenPlaybackSpeedPlayerAction.displayName = 'ListenPlaybackSpeedPlayerAction';

const hasListenStepAudio = (element?: SlideElement) => {
  const listenElement = element as ListenSlideElement | undefined;

  return Boolean(
    listenElement?.audio_url ||
    listenElement?.audio_segments?.length ||
    listenElement?.is_audio_streaming ||
    listenElement?.isAudioStreaming,
  );
};

const hasBlockingListenInteraction = (element?: SlideElement) => {
  if (element?.type !== 'interaction') {
    return false;
  }

  const interactionElement = element as ListenSlideElement | undefined;
  const hasUserInput = Boolean(interactionElement?.user_input?.trim());
  const interactionContent =
    typeof interactionElement?.content === 'string'
      ? interactionElement.content
      : '';

  return (
    !Boolean(interactionElement?.readonly) &&
    !hasUserInput &&
    !isLessonFeedbackInteractionContent(interactionContent) &&
    !isSystemInteractionContent(interactionContent)
  );
};

const buildListenSlideElementCacheKey = (
  element: ListenSlideElement,
  index: number,
) =>
  getListenMarkerIdentityKey(
    element,
    typeof element.content === 'string' && element.content
      ? `${index}:${element.content}`
      : index,
  );

const buildListenSlideElementFingerprint = (element: ListenSlideElement) =>
  JSON.stringify({
    type: element.type,
    sequence_number: element.sequence_number,
    content:
      typeof element.content === 'string'
        ? element.content
        : // A React node cannot be fingerprinted, and `blockBid` is a constant
          // for the placeholder slide, so without the seed every lesson would
          // reuse the first lesson's rendered title.
          (element.fingerprintSeed ?? element.blockBid),
    is_marker: element.is_marker,
    is_renderable: element.is_renderable,
    is_speakable: element.is_speakable,
    blockBid: element.blockBid,
    page: element.page,
    user_input: element.user_input,
    interaction_question: element.interaction_question,
    readonly: element.readonly,
    audio_url: element.audio_url,
    audio_segments: element.audio_segments,
    is_audio_streaming: element.is_audio_streaming,
    isAudioStreaming: element.isAudioStreaming,
    subtitle_cues: element.subtitle_cues,
  });

const stabilizeListenSlideElements = (
  elements: ListenSlideElement[],
  cache: Map<string, ListenSlideElementCacheEntry>,
) => {
  const activeKeys = new Set<string>();

  const stableElements = elements.map((element, index) => {
    const cacheKey = buildListenSlideElementCacheKey(element, index);
    const fingerprint = buildListenSlideElementFingerprint(element);
    activeKeys.add(cacheKey);

    const cachedEntry = cache.get(cacheKey);
    if (cachedEntry?.fingerprint === fingerprint) {
      return cachedEntry.element;
    }

    cache.set(cacheKey, {
      element,
      fingerprint,
    });
    return element;
  });

  for (const cacheKey of Array.from(cache.keys())) {
    if (!activeKeys.has(cacheKey)) {
      cache.delete(cacheKey);
    }
  }

  return stableElements;
};

const getListenPlaybackSequenceActive = ({
  currentStepIndex,
  totalStepCount,
  currentStepHasAudio,
  currentStepHasBlockingInteraction,
  hasCompletedCurrentStepAudio,
  isAudioPlaying,
  isAudioWaiting,
}: ListenPlaybackState) => {
  if (totalStepCount > 0 && currentStepIndex < 0) {
    return true;
  }

  const hasFutureSteps =
    currentStepIndex >= 0 && currentStepIndex < totalStepCount - 1;
  const hasPendingCurrentStepAudio =
    currentStepHasAudio && !hasCompletedCurrentStepAudio;

  return (
    hasFutureSteps ||
    hasPendingCurrentStepAudio ||
    currentStepHasBlockingInteraction ||
    isAudioPlaying ||
    isAudioWaiting
  );
};

const createEmptyStateElement = (
  sectionTitle: string | undefined,
  sectionPlaceholderTips?: string,
): ListenSlideElement => ({
  sequence_number: 1,
  type: 'slot',
  content: (
    <div className='flex h-full w-full flex-col items-center justify-center text-center text-primary'>
      <div className='text-[40px] font-bold leading-[1.3] max-lg:text-balance max-lg:px-4'>
        {sectionTitle}
      </div>
      {sectionPlaceholderTips ? (
        <div className='mt-4 text-[18px] font-normal leading-7 text-primary/65 max-lg:px-4'>
          {sectionPlaceholderTips}
        </div>
      ) : null}
    </div>
  ),
  is_marker: true,
  is_renderable: true,
  is_new: true,
  blockBid: 'empty-ppt',
  page: 0,
  fingerprintSeed: JSON.stringify([sectionTitle, sectionPlaceholderTips]),
});

const buildSlideElementList = ({
  items,
  askListByAnchorElementBid,
  sectionTitle,
  sectionPlaceholderTips,
  interactionInputMap,
  lastInteractionBid,
  lastItemIsInteraction,
  includeAudio,
  showLeadingTextPlaceholder,
  resolveRenderSequence,
  localizeSystemContent,
}: {
  items: ChatContentItem[];
  askListByAnchorElementBid: Map<string, AskMessage[]>;
  sectionTitle?: string;
  sectionPlaceholderTips?: string;
  interactionInputMap: Record<string, string>;
  lastInteractionBid: string | null;
  lastItemIsInteraction: boolean;
  includeAudio: boolean;
  showLeadingTextPlaceholder: boolean;
  resolveRenderSequence: ResolveRenderSequence;
  localizeSystemContent: (content: string) => string;
}) => {
  let pageCursor = 0;
  let sequenceNumber = 0;
  let hasResolvedFirstContentType = false;
  let hasLeadingTextContentElement = false;
  const elementList: ListenSlideElement[] = [];
  const siblingBlockBid = resolveSiblingBlockBid(items);

  items.forEach(item => {
    if (item.type === ChatContentItemType.CONTENT) {
      const { audioSegments, audioUrl, isAudioStreaming } = includeAudio
        ? resolveListenSlideAudioSource(item)
        : {};
      const contentType = resolveListenSlideElementType(item);
      const subtitleCues = includeAudio
        ? resolveListenSlideSubtitleCues(item)
        : undefined;
      const askList = askListByAnchorElementBid.get(item.element_bid);

      if (!hasResolvedFirstContentType) {
        hasResolvedFirstContentType = true;
        hasLeadingTextContentElement = contentType === 'text';
      }

      sequenceNumber += 1;
      elementList.push({
        sequence_number: resolveRenderSequence({
          item,
          itemType: 'content',
          fallbackSequence: sequenceNumber,
        }),
        type: contentType,
        content: item.content || '',
        is_marker: item.is_marker ?? true,
        is_renderable: item.is_renderable ?? true,
        is_new: item.is_new ?? true,
        is_speakable: includeAudio
          ? (item.is_speakable ?? Boolean(audioUrl || audioSegments?.length))
          : true,
        ...(includeAudio
          ? {
              audio_url: audioUrl,
              is_audio_streaming: isAudioStreaming,
              isAudioStreaming,
              audio_segments: audioSegments,
              subtitle_cues: subtitleCues,
            }
          : {}),
        ask_list: askList,
        blockBid: item.element_bid,
        page: pageCursor,
      });

      pageCursor += 1;
      return;
    }

    if (item.type !== ChatContentItemType.INTERACTION) {
      return;
    }

    if (isLessonFeedbackInteractionContent(item.content)) {
      return;
    }

    // Prefer in-memory interaction state, then fall back to persisted user_input.
    const currentUserInput =
      interactionInputMap[item.element_bid] ?? item.user_input ?? '';
    const hasResolvedUserInput = Boolean(currentUserInput.trim());
    const isSystemInteraction = isSystemInteractionContent(item.content);
    const question = item.payload?.interaction_question;
    const trimmedQuestion = typeof question === 'string' ? question.trim() : '';
    const isLatestEditable =
      lastItemIsInteraction &&
      (item.element_bid === lastInteractionBid ||
        (siblingBlockBid && item.generated_block_bid === siblingBlockBid));
    const askList = askListByAnchorElementBid.get(item.element_bid);

    sequenceNumber += 1;
    const localizedContent = localizeSystemContent(item.content || '');
    elementList.push({
      sequence_number: resolveRenderSequence({
        item,
        itemType: 'interaction',
        fallbackSequence: sequenceNumber,
      }),
      type: 'interaction',
      content: localizedContent,
      interaction_question:
        !isSystemInteraction &&
        trimmedQuestion &&
        !SYSTEM_PROFILE_VARIABLE_NAMES.has(trimmedQuestion)
          ? question
          : undefined,
      is_marker: item.is_marker ?? true,
      is_renderable: item.is_renderable ?? true,
      is_new: item.is_new ?? true,
      blockBid: item.element_bid,
      page: Math.max(pageCursor - 1, 0),
      user_input: isSystemInteraction
        ? ''
        : (toMarkdownFlowImageUserInput(currentUserInput) ?? ''),
      ask_list: askList,
      readonly:
        !isSystemInteraction &&
        !hasResolvedUserInput &&
        (Boolean(item.readonly) || !isLatestEditable),
    });
  });

  if (!elementList.length) {
    return [createEmptyStateElement(sectionTitle, sectionPlaceholderTips)];
  }

  // Keep a leading placeholder when the first content payload is text.
  if (showLeadingTextPlaceholder && hasLeadingTextContentElement) {
    const firstSequenceNumber = Number(elementList[0]?.sequence_number ?? 1);
    elementList.unshift({
      ...createEmptyStateElement(sectionTitle),
      sequence_number: Math.max(firstSequenceNumber - 1, 0),
    });
  }

  return elementList;
};

const ListenModeSlideRenderer = ({
  items,
  mobileStyle,
  chatRef,
  variant = 'listen',
  isLoading = false,
  isGenerating = false,
  sectionTitle,
  titleLanguage,
  contentLanguage,
  courseName = '',
  courseAvatar = '',
  lessonId = '',
  shifuBid = '',
  previewMode = false,
  onSend,
  onPlayerVisibilityChange,
  onPlaybackStateChange,
  onLessonFeedbackPromptStateChange,
  onMobileViewModeChange,
  pausePlaybackWhen = false,
  liveVoice,
  disableInteractionEdits = false,
  askMode = 'text',
  pendingAudioBackfillElementBids = EMPTY_PENDING_AUDIO_BACKFILL_ELEMENT_BIDS,
  isNavOpen = false,
}: ListenModeSlideRendererProps) => {
  const { t, i18n } = useTranslation();
  const { trackEvent } = useTracking();
  const observedStepIndexRef = useRef(-1);
  const pendingKeyboardNavigationRef = useRef<{
    event: KeyboardEvent;
    targetIndex: number;
    direction: 'previous' | 'next';
  } | null>(null);
  const handlePlaceholderAccepted = usePlaceholderAcceptedTracking(
    'course_listen',
    variant === 'listen' && !previewMode,
  );
  const hostLanguage = i18n.resolvedLanguage ?? i18n.language;
  const markdownFlowLocale = resolveMarkdownFlowLocale(hostLanguage);
  const presentationProfile = resolveListenSlidePresentationProfile(variant);
  const {
    includeAudio,
    showLeadingTextPlaceholder,
    trackBrowserFullscreen,
    enablePageShortcutBridge,
    enableCustomActions,
    pausePlayerCustomActionOnActive,
    showMobileAskEntry,
    showAskOverlays,
    showManualFullscreenButton,
    disableLoadingOverlay,
    playerClassName,
  } = presentationProfile;
  const sectionPlaceholderTips =
    variant === 'classroom'
      ? t('module.chat.classroomTitlePlaceholderTips')
      : undefined;
  const renderSequenceByStreamKeyRef = useRef<Map<string, number>>(new Map());
  const audioListenerCleanupMapRef = useRef<Map<HTMLAudioElement, () => void>>(
    new Map(),
  );
  const audioWaitingStateMapRef = useRef<Map<HTMLAudioElement, boolean>>(
    new Map(),
  );
  const [playbackSpeed, setPlaybackSpeed] = useState<ListenPlaybackSpeed>(() =>
    readListenPlaybackSpeedFromStorage(shifuBid),
  );
  const initialChatContainerRef = useRef<HTMLDivElement | null>(
    chatRef.current,
  );
  const playbackSpeedRef = useRef<ListenPlaybackSpeed>(playbackSpeed);
  const [interactionInputMap, setInteractionInputMap] = useState<
    Record<string, string>
  >({});
  const [playbackState, setPlaybackState] = useState<ListenPlaybackState>({
    currentStepIndex: -1,
    totalStepCount: 0,
    currentStepHasAudio: false,
    currentStepHasBlockingInteraction: false,
    hasCompletedCurrentStepAudio: false,
    isAudioPlaying: false,
    isAudioWaiting: false,
  });
  const restoredPlaybackScopeRef = useRef('');
  const trackedPlaybackRestoreScopeRef = useRef('');
  const nextPlaybackRestoreRequestIdRef = useRef(0);
  const [resolvedPlaybackRestoreScope, setResolvedPlaybackRestoreScope] =
    useState('');
  const [playbackRestoreRequest, setPlaybackRestoreRequest] = useState<{
    audioKey: string;
    id: number;
    timeMs: number;
  } | null>(null);
  const [hasSettledTailInteraction, setHasSettledTailInteraction] =
    useState(false);
  const [isMobileAskOpen, setIsMobileAskOpen] = useState(false);
  const [isMobileAskPanelMounted, setIsMobileAskPanelMounted] = useState(false);
  const [mobileAskPanelElementBid, setMobileAskPanelElementBid] = useState('');
  const [isClassroomFullscreenActive, setIsClassroomFullscreenActive] =
    useState(false);
  const [mobileViewMode, setMobileViewMode] = useState<MobileViewMode>(
    DEFAULT_LISTEN_MOBILE_VIEW_MODE,
  );
  const [slideInteractionResetKey, setSlideInteractionResetKey] = useState(0);
  const [fullscreenPortalContainer, setFullscreenPortalContainer] =
    useState<HTMLElement | null>(null);
  const [currentStepBlockBid, setCurrentStepBlockBid] = useState('');
  const [playerCustomActionState, setPlayerCustomActionState] =
    useState<PlayerCustomActionState>({
      currentElement: undefined,
      isActive: false,
    });
  const [isDesktopAskPanelMounted, setIsDesktopAskPanelMounted] =
    useState(false);
  const [desktopAskPanelElementBid, setDesktopAskPanelElementBid] =
    useState('');
  const mobileAskActionRef = useRef<HTMLButtonElement | null>(null);
  const desktopAskActionRef = useRef<HTMLButtonElement | null>(null);
  const mobileViewModeRef = useRef<MobileViewMode>(mobileViewMode);
  const mobileViewportOrientationRef = useRef('');
  const playerCustomActionSetActiveRef = useRef<(active: boolean) => void>(
    () => {},
  );
  const listenSlideElementCacheRef = useRef<
    Map<string, ListenSlideElementCacheEntry>
  >(new Map());
  const customAskOverlayRef = useRef<HTMLDivElement | null>(null);
  const slideShellRef = useRef<HTMLDivElement | null>(null);
  const ensureLessonScope = useAskStateStore(state => state.ensureLessonScope);
  const hydrateAskListMap = useAskStateStore(state => state.hydrateAskListMap);
  const lessonScopeKey = useAskStateStore(state => state.lessonScopeKey);
  const storedAskListByAnchorElementBid = useAskStateStore(
    state => state.askListByAnchorElementBid,
  );

  useEffect(() => {
    const storedPlaybackSpeed = readListenPlaybackSpeedFromStorage(shifuBid);
    playbackSpeedRef.current = storedPlaybackSpeed;
    setPlaybackSpeed(storedPlaybackSpeed);
  }, [shifuBid]);

  useEffect(() => {
    playbackSpeedRef.current = playbackSpeed;
  }, [playbackSpeed]);

  const handleListenPlaybackSpeedChange = useCallback(
    (nextPlaybackSpeed: ListenPlaybackSpeed) => {
      playbackSpeedRef.current = nextPlaybackSpeed;
      setPlaybackSpeed(nextPlaybackSpeed);
      writeListenPlaybackSpeedToStorage(shifuBid, nextPlaybackSpeed);
    },
    [shifuBid],
  );

  const {
    lastInteractionBid,
    lastItemIsInteraction,
    lastItemIsLessonFeedbackInteraction,
    firstContentItem,
  } = useListenContentData(items);
  const baseAskListByAnchorElementBid = useMemo(
    () => buildAskListByAnchorElementBid(items),
    [items],
  );
  const askListByAnchorElementBid = useMemo(() => {
    const nextMap = new Map(baseAskListByAnchorElementBid);
    const scopedStoredAskListByAnchorElementBid =
      lessonScopeKey === lessonId ? storedAskListByAnchorElementBid : {};

    Object.entries(scopedStoredAskListByAnchorElementBid).forEach(
      ([anchorElementBid, askList]) => {
        if (!anchorElementBid) {
          return;
        }

        nextMap.set(anchorElementBid, askList);
      },
    );

    return nextMap;
  }, [
    baseAskListByAnchorElementBid,
    lessonId,
    lessonScopeKey,
    storedAskListByAnchorElementBid,
  ]);

  useEffect(() => {
    ensureLessonScope(lessonId);
  }, [ensureLessonScope, lessonId]);

  useEffect(() => {
    hydrateAskListMap(baseAskListByAnchorElementBid);
  }, [baseAskListByAnchorElementBid, hydrateAskListMap]);

  const elementList = useMemo(() => {
    const sequenceMap = renderSequenceByStreamKeyRef.current;
    const activeStreamKeys = new Set<string>();
    const activeSequenceNumbers = new Set<number>();

    const hasOccupiedSequenceNumber = (
      nextSequenceNumber: number,
      currentStreamKey: string,
    ) => {
      if (activeSequenceNumbers.has(nextSequenceNumber)) {
        return true;
      }

      for (const [streamKey, sequenceNumber] of sequenceMap.entries()) {
        if (streamKey === currentStreamKey) {
          continue;
        }
        if (sequenceNumber === nextSequenceNumber) {
          return true;
        }
      }

      return false;
    };

    const resolveRenderSequence: ResolveRenderSequence = ({
      item,
      itemType,
      fallbackSequence,
    }) => {
      const streamBid = item.element_bid || '';
      const streamKey = streamBid
        ? `${itemType}:${streamBid}`
        : `${itemType}:fallback-${fallbackSequence}`;
      activeStreamKeys.add(streamKey);

      const existingSequence = sequenceMap.get(streamKey);
      if (typeof existingSequence === 'number') {
        activeSequenceNumbers.add(existingSequence);
        return existingSequence;
      }

      const incomingSequence = Number(item.sequence_number);
      const hasIncomingSequence =
        Number.isFinite(incomingSequence) && incomingSequence > 0;
      let nextSequence = hasIncomingSequence
        ? incomingSequence
        : fallbackSequence;

      while (hasOccupiedSequenceNumber(nextSequence, streamKey)) {
        nextSequence += 1;
      }

      sequenceMap.set(streamKey, nextSequence);
      activeSequenceNumbers.add(nextSequence);

      return nextSequence;
    };

    const nextElementList = buildSlideElementList({
      items,
      askListByAnchorElementBid,
      sectionTitle,
      sectionPlaceholderTips,
      interactionInputMap,
      lastInteractionBid,
      lastItemIsInteraction,
      includeAudio,
      showLeadingTextPlaceholder,
      resolveRenderSequence,
      localizeSystemContent: content =>
        localizeSystemInteractionContent(content, t),
    });

    for (const streamKey of Array.from(sequenceMap.keys())) {
      if (activeStreamKeys.has(streamKey)) {
        continue;
      }
      sequenceMap.delete(streamKey);
    }

    return stabilizeListenSlideElements(
      nextElementList,
      listenSlideElementCacheRef.current,
    );
  }, [
    askListByAnchorElementBid,
    includeAudio,
    interactionInputMap,
    items,
    lastInteractionBid,
    lastItemIsInteraction,
    sectionTitle,
    sectionPlaceholderTips,
    showLeadingTextPlaceholder,
    t,
  ]);

  useEffect(() => {
    const scopeKey = `${shifuBid}:${lessonId}`;
    if (variant !== 'listen') {
      restoredPlaybackScopeRef.current = '';
      setPlaybackRestoreRequest(null);
      setResolvedPlaybackRestoreScope('');
      return;
    }

    if (!shifuBid || !lessonId) {
      restoredPlaybackScopeRef.current = '';
      setPlaybackRestoreRequest(null);
      setResolvedPlaybackRestoreScope('');
      return;
    }

    if (restoredPlaybackScopeRef.current === scopeKey) {
      return;
    }

    restoredPlaybackScopeRef.current = scopeKey;
    setResolvedPlaybackRestoreScope('');
    setPlaybackRestoreRequest(null);
    const checkpoint = readListenPlaybackCheckpoint({
      courseId: shifuBid,
      lessonId,
    });
    if (checkpoint) {
      nextPlaybackRestoreRequestIdRef.current += 1;
      setPlaybackRestoreRequest({
        ...checkpoint,
        id: nextPlaybackRestoreRequestIdRef.current,
      });
      if (!previewMode && trackedPlaybackRestoreScopeRef.current !== scopeKey) {
        trackedPlaybackRestoreScopeRef.current = scopeKey;
        void Promise.resolve(
          trackEvent('learner_listen_resume_requested', {
            shifu_bid: shifuBid,
            surface: 'learner_listen',
          }),
        ).catch(() => {});
      }
    }
    setResolvedPlaybackRestoreScope(scopeKey);
  }, [lessonId, previewMode, shifuBid, trackEvent, variant]);

  const playbackRestoreScopeKey = `${shifuBid}:${lessonId}`;
  const playbackRestoreTargetState = useMemo(() => {
    if (!playbackRestoreRequest) {
      return { exists: false, isPlayable: false, isPendingBackfill: false };
    }

    const matchingItems = items.filter(
      item => item.element_bid === playbackRestoreRequest.audioKey,
    );

    return {
      exists: matchingItems.length > 0,
      isPlayable: matchingItems.some(hasPlayableListenAudioForItem),
      isPendingBackfill: pendingAudioBackfillElementBids.has(
        playbackRestoreRequest.audioKey,
      ),
    };
  }, [items, pendingAudioBackfillElementBids, playbackRestoreRequest]);
  const isPlaybackRestoreReady =
    variant !== 'listen' ||
    (Boolean(shifuBid && lessonId) &&
      resolvedPlaybackRestoreScope === playbackRestoreScopeKey &&
      (!playbackRestoreRequest || playbackRestoreTargetState.isPlayable));

  useEffect(() => {
    if (
      variant !== 'listen' ||
      isLoading ||
      !shifuBid ||
      !lessonId ||
      !playbackRestoreRequest
    ) {
      return;
    }

    // Returning from reading mode can restore the historical element before
    // its audio backfill completes. The checkpoint is still valid in that
    // state, so keep both the request and the startup gate until audio arrives.
    if (playbackRestoreTargetState.isPlayable) {
      return;
    }

    if (
      playbackRestoreTargetState.exists &&
      playbackRestoreTargetState.isPendingBackfill
    ) {
      return;
    }

    clearListenPlaybackCheckpoint({ courseId: shifuBid, lessonId });
    setPlaybackRestoreRequest(currentRequest =>
      currentRequest?.id === playbackRestoreRequest.id ? null : currentRequest,
    );
  }, [
    isLoading,
    lessonId,
    playbackRestoreRequest,
    playbackRestoreTargetState.exists,
    playbackRestoreTargetState.isPlayable,
    playbackRestoreTargetState.isPendingBackfill,
    shifuBid,
    variant,
  ]);

  const handlePlaybackCheckpoint = useCallback(
    ({
      audioKey,
      isComplete,
      timeMs,
    }: {
      audioKey: string;
      isComplete: boolean;
      timeMs: number;
    }) => {
      if (variant !== 'listen' || !shifuBid || !lessonId) {
        return;
      }

      if (isComplete) {
        clearListenPlaybackCheckpoint({ courseId: shifuBid, lessonId });
        return;
      }

      writeListenPlaybackCheckpoint(
        { courseId: shifuBid, lessonId },
        { audioKey, timeMs },
      );
    },
    [lessonId, shifuBid, variant],
  );
  const markerStepCount = useMemo(
    () => elementList.filter(element => Boolean(element.is_marker)).length,
    [elementList],
  );
  const generatedTimelineStepCount = useMemo(
    () =>
      elementList.filter(
        element =>
          Boolean(element.is_marker) && element.blockBid !== 'empty-ppt',
      ).length,
    [elementList],
  );
  useEffect(() => {
    if (
      variant !== 'listen' ||
      previewMode ||
      generatedTimelineStepCount < 2 ||
      !shifuBid ||
      !lessonId
    ) {
      return;
    }

    const exposureScope = `${shifuBid}:${lessonId}`;
    if (trackedSlideTimelineExposureScopes.has(exposureScope)) {
      return;
    }
    trackedSlideTimelineExposureScopes.add(exposureScope);

    void Promise.resolve(
      trackEvent('learner_listen_slide_timeline_exposed', {
        generated_step_count: generatedTimelineStepCount,
        shifu_bid: shifuBid,
        surface: 'learner_listen',
      }),
    ).catch(() => {});
  }, [
    generatedTimelineStepCount,
    lessonId,
    previewMode,
    shifuBid,
    trackEvent,
    variant,
  ]);
  const handleSlideProgressNavigate = useCallback(
    (_element: unknown, targetStepIndex: number) => {
      pendingKeyboardNavigationRef.current = null;
      if (variant !== 'listen' || previewMode || !shifuBid) {
        return;
      }

      void Promise.resolve(
        trackEvent('learner_listen_slide_navigate', {
          generated_step_count: generatedTimelineStepCount,
          shifu_bid: shifuBid,
          surface: 'learner_listen',
          target_step_index: targetStepIndex,
        }),
      ).catch(() => {});
    },
    [generatedTimelineStepCount, previewMode, shifuBid, trackEvent, variant],
  );
  const renderedElementList = useMemo(
    () =>
      elementList.map(element => {
        let nextElement = element;
        if (disableInteractionEdits && element.type === 'interaction') {
          const interactionContent =
            typeof element.content === 'string' ? element.content : '';
          if (!isSystemInteractionContent(interactionContent)) {
            nextElement = {
              ...element,
              readonly: true,
            };
          }
        }

        if (
          !mobileStyle ||
          slideInteractionResetKey === 0 ||
          element.type !== 'interaction'
        ) {
          return nextElement;
        }

        return nextElement === element ? { ...element } : nextElement;
      }),
    [
      disableInteractionEdits,
      elementList,
      mobileStyle,
      slideInteractionResetKey,
    ],
  );
  const markerStepList = useMemo(
    () => renderedElementList.filter(element => Boolean(element.is_marker)),
    [renderedElementList],
  );
  const markerSequenceKey = useMemo(
    () => buildListenMarkerSequenceKey(markerStepList),
    [markerStepList],
  );
  const currentMarkerStepElement = useMemo(() => {
    if (playbackState.currentStepIndex < 0) {
      return undefined;
    }

    return markerStepList[playbackState.currentStepIndex];
  }, [markerStepList, playbackState.currentStepIndex]);
  // The player reports its active block directly. Playback state can reset
  // its step index when a marker sequence is first loaded.
  const inputTarget = markerStepList.find(
    element => element.blockBid === currentStepBlockBid,
  );
  const answerItem = items.find(
    item => item.element_bid === inputTarget?.blockBid,
  );
  const savedImages = splitInteractionImages(answerItem?.user_input).images;
  const { imageInput, images } = useLearnerImages(
    `${lessonId}:${inputTarget?.blockBid ?? ''}`,
    'answer',
    previewMode,
    savedImages,
  );
  const imagesUploading = Boolean(imageInput.uploading);
  const editableAnswer =
    inputTarget?.type === 'interaction' &&
    !inputTarget.readonly &&
    !disableInteractionEdits &&
    !isSystemInteractionContent(String(inputTarget.content ?? '')) &&
    !isLessonFeedbackInteractionContent(String(inputTarget.content ?? ''));
  const currentMarkerStepKey = useMemo(() => {
    const markerIdentityKey = getListenMarkerIdentityKey(
      currentMarkerStepElement,
    );

    if (!markerIdentityKey) {
      return '';
    }

    return [
      markerIdentityKey,
      typeof currentMarkerStepElement?.content === 'string'
        ? currentMarkerStepElement.content
        : '',
    ].join(':');
  }, [currentMarkerStepElement]);
  const previousMarkerStepKeyRef = useRef('');

  const shouldRenderEmptyPpt =
    !isLoading &&
    elementList.length === 1 &&
    elementList[0]?.blockBid === 'empty-ppt';
  const playerLayoutReserved = !shouldRenderEmptyPpt;

  const fallbackAskElementBid = firstContentItem?.element_bid ?? '';
  const currentPlayerElementBid = useMemo(() => {
    const blockBid = playerCustomActionState.currentElement?.blockBid;

    if (blockBid && blockBid !== 'empty-ppt') {
      return blockBid;
    }

    return '';
  }, [playerCustomActionState.currentElement]);
  const resolvedAskElementBid =
    currentPlayerElementBid || currentStepBlockBid || fallbackAskElementBid;
  const resolvePlayerAskElementBid = useCallback(
    (element?: ListenSlideElement) => {
      const blockBid = element?.blockBid;
      if (blockBid && blockBid !== 'empty-ppt') {
        return blockBid;
      }

      return fallbackAskElementBid;
    },
    [fallbackAskElementBid],
  );
  const playerCustomAskElementBid = useMemo(() => {
    return resolvePlayerAskElementBid(playerCustomActionState.currentElement);
  }, [playerCustomActionState.currentElement, resolvePlayerAskElementBid]);
  const renderedPlayerCustomAskElementBid =
    playerCustomActionState.isActive || !desktopAskPanelElementBid
      ? playerCustomAskElementBid
      : desktopAskPanelElementBid;
  const renderedMobileAskElementBid =
    isMobileAskOpen || !mobileAskPanelElementBid
      ? resolvedAskElementBid
      : mobileAskPanelElementBid;
  const renderedAskElementBid = mobileStyle
    ? renderedMobileAskElementBid
    : renderedPlayerCustomAskElementBid;
  const isAskPanelOpen = mobileStyle
    ? isMobileAskOpen
    : playerCustomActionState.isActive;
  const liveVoiceAnchor = liveVoice?.anchorElementBid;
  const hasLiveVoiceSession =
    Boolean(liveVoice?.paused) ||
    (liveVoice !== undefined && liveVoice.state !== 'ended');
  const closeLiveVoice = liveVoice?.close;
  useLayoutEffect(() => {
    // A collapsed panel retains its session, but a new slide must not inherit
    // that anchor's attempt. End it before the new input can be submitted;
    // the controller still owns credential expiry and admission guards.
    if (
      askMode === 'live_voice' &&
      isAskPanelOpen &&
      hasLiveVoiceSession &&
      renderedAskElementBid &&
      liveVoiceAnchor &&
      liveVoiceAnchor !== renderedAskElementBid
    ) {
      closeLiveVoice?.();
    }
  }, [
    closeLiveVoice,
    askMode,
    hasLiveVoiceSession,
    isAskPanelOpen,
    liveVoiceAnchor,
    renderedAskElementBid,
  ]);
  const resolveAskListByElementBid = useCallback(
    (elementBid: string) => {
      if (!elementBid) {
        return [];
      }

      const latestAskList = askListByAnchorElementBid.get(elementBid);
      if (latestAskList) {
        return latestAskList;
      }

      return (elementList.find(element => element.blockBid === elementBid)
        ?.ask_list ?? []) as AskMessage[];
    },
    [askListByAnchorElementBid, elementList],
  );
  const playerCustomAskList = useMemo<AskMessage[]>(() => {
    return resolveAskListByElementBid(renderedPlayerCustomAskElementBid);
  }, [renderedPlayerCustomAskElementBid, resolveAskListByElementBid]);
  const currentAskList = useMemo<AskMessage[]>(() => {
    return resolveAskListByElementBid(renderedMobileAskElementBid);
  }, [renderedMobileAskElementBid, resolveAskListByElementBid]);
  const currentAskTargetElement = useMemo(() => {
    if (playerCustomActionState.currentElement) {
      return playerCustomActionState.currentElement;
    }

    if (!resolvedAskElementBid) {
      return undefined;
    }

    return elementList.find(
      element => element.blockBid === resolvedAskElementBid,
    );
  }, [
    elementList,
    playerCustomActionState.currentElement,
    resolvedAskElementBid,
  ]);
  const isAskActionDisabled = currentAskTargetElement?.type === 'interaction';
  const isAskDisabled = askMode === 'disabled';

  const handleInteractionSend = useCallback(
    (content: OnSendContentParams, element?: SlideElement) => {
      const blockBid = (element as ListenSlideElement | undefined)?.blockBid;
      if (!blockBid) {
        return;
      }

      if (disableInteractionEdits || imagesUploading) {
        return;
      }

      const submission = serializeLearnerImageSubmission(content);
      const submittedValue = content.images?.length
        ? JSON.stringify(content)
        : resolveInteractionSubmission(submission).userInput;
      // A sibling edit can undo this answer. Follow the conversation's
      // optimistic and saved values so a slide-local copy cannot restore it.
      if (submittedValue && !resolveSiblingBlockBid(items, blockBid)) {
        setInteractionInputMap(prev => ({
          ...prev,
          [blockBid]: submittedValue,
        }));
      }

      onSend?.(submission, blockBid);
    },
    [disableInteractionEdits, onSend, imagesUploading, items],
  );

  const handleMobileAskToggle = useCallback(() => {
    if (isAskActionDisabled) {
      return;
    }

    if (isMobileAskOpen) {
      setIsMobileAskOpen(false);
      playerCustomActionSetActiveRef.current(false);
      return;
    }

    setMobileAskPanelElementBid(resolvedAskElementBid);
    setIsMobileAskPanelMounted(true);
    setIsMobileAskOpen(true);
    playerCustomActionSetActiveRef.current(true);
  }, [isAskActionDisabled, isMobileAskOpen, resolvedAskElementBid]);

  const handleMobileAskClose = useCallback(() => {
    setIsMobileAskOpen(false);
    playerCustomActionSetActiveRef.current(false);
  }, []);

  const handlePlayerCustomActionContextChange = useCallback(
    ({
      currentElement,
      isActive,
      setActive,
    }: PlayerCustomActionContextSnapshot) => {
      playerCustomActionSetActiveRef.current = setActive;
      if (isActive) {
        setDesktopAskPanelElementBid(
          resolvePlayerAskElementBid(currentElement),
        );
        setIsDesktopAskPanelMounted(true);
      }
      setPlayerCustomActionState(prevState => {
        if (
          prevState.currentElement === currentElement &&
          prevState.isActive === isActive
        ) {
          return prevState;
        }

        return {
          currentElement,
          isActive,
        };
      });
    },
    [resolvePlayerAskElementBid],
  );

  const handlePlayerCustomActionClose = useCallback(() => {
    setPlayerCustomActionState(prevState => {
      if (!prevState.isActive) {
        return prevState;
      }

      return {
        ...prevState,
        isActive: false,
      };
    });
    playerCustomActionSetActiveRef.current(false);
  }, []);

  const resetMobileSlideViewport = useCallback(() => {
    setIsMobileAskOpen(false);
    setIsMobileAskPanelMounted(false);
    handlePlayerCustomActionClose();
    setSlideInteractionResetKey(prevKey => prevKey + 1);
  }, [handlePlayerCustomActionClose]);

  useEffect(() => {
    if (!isAskActionDisabled) {
      return;
    }

    if (mobileStyle) {
      if (!isMobileAskOpen) {
        return;
      }

      handleMobileAskClose();
      return;
    }

    if (!playerCustomActionState.isActive) {
      return;
    }

    handlePlayerCustomActionClose();
  }, [
    handleMobileAskClose,
    handlePlayerCustomActionClose,
    isAskActionDisabled,
    isMobileAskOpen,
    mobileStyle,
    playerCustomActionState.isActive,
  ]);

  const requestClassroomFullscreen = useCallback(async () => {
    const slideShellElement = slideShellRef.current;
    if (!slideShellElement) {
      return false;
    }

    const didEnterFullscreen =
      Boolean(getDocumentFullscreenElement()) ||
      (await requestClassroomBrowserFullscreen(slideShellElement));
    setIsClassroomFullscreenActive(didEnterFullscreen);

    return didEnterFullscreen;
  }, []);

  useEffect(() => {
    if (!trackBrowserFullscreen) {
      setIsClassroomFullscreenActive(false);
      return;
    }

    setIsClassroomFullscreenActive(Boolean(getDocumentFullscreenElement()));
  }, [lessonId, trackBrowserFullscreen]);

  useEffect(() => {
    if (!trackBrowserFullscreen) {
      return;
    }

    const handleFullscreenChange = () => {
      setIsClassroomFullscreenActive(Boolean(getDocumentFullscreenElement()));
    };

    document.addEventListener('fullscreenchange', handleFullscreenChange);
    document.addEventListener('webkitfullscreenchange', handleFullscreenChange);

    return () => {
      document.removeEventListener('fullscreenchange', handleFullscreenChange);
      document.removeEventListener(
        'webkitfullscreenchange',
        handleFullscreenChange,
      );
    };
  }, [trackBrowserFullscreen]);

  useEffect(() => {
    if (!enablePageShortcutBridge) {
      return;
    }

    const handleClassroomPageShortcut = (event: KeyboardEvent) => {
      const forwardedKey = resolveClassroomPageShortcutKey(event);
      if (!forwardedKey || shouldIgnoreSlideShortcutEvent(event)) {
        return;
      }

      // The compact catalog covers the still-mounted slide. Page keys scroll
      // that catalog; arrow and space shortcuts keep their classroom mapping.
      if (
        mobileStyle &&
        isNavOpen &&
        (event.key === 'PageUp' || event.key === 'PageDown')
      ) {
        return;
      }

      event.preventDefault();
      event.stopImmediatePropagation();

      const forwardedEvent = new KeyboardEvent('keydown', {
        bubbles: true,
        cancelable: true,
        code: forwardedKey,
        composed: true,
        key: forwardedKey,
        repeat: event.repeat,
      });
      document.dispatchEvent(forwardedEvent);
    };

    document.addEventListener('keydown', handleClassroomPageShortcut, true);

    return () => {
      document.removeEventListener(
        'keydown',
        handleClassroomPageShortcut,
        true,
      );
    };
  }, [enablePageShortcutBridge, isNavOpen, mobileStyle]);

  const syncMediaPlaybackState = useCallback(() => {
    const trackedAudioElements = Array.from(
      audioWaitingStateMapRef.current.keys(),
    );
    const nextIsAudioPlaying = trackedAudioElements.some(
      audioElement =>
        Boolean(audioElement.currentSrc) &&
        !audioElement.paused &&
        !audioElement.ended,
    );
    const nextIsAudioWaiting = trackedAudioElements.some(
      audioElement =>
        Boolean(audioElement.currentSrc) &&
        !audioElement.ended &&
        Boolean(audioWaitingStateMapRef.current.get(audioElement)),
    );

    setPlaybackState(prevState => {
      if (
        prevState.isAudioPlaying === nextIsAudioPlaying &&
        prevState.isAudioWaiting === nextIsAudioWaiting
      ) {
        return prevState;
      }

      return {
        ...prevState,
        isAudioPlaying: nextIsAudioPlaying,
        isAudioWaiting: nextIsAudioWaiting,
      };
    });
  }, []);

  useEffect(() => {
    const container = chatRef.current;
    if (!container) {
      return;
    }

    const audioListenerCleanupMap = audioListenerCleanupMapRef.current;
    const audioWaitingStateMap = audioWaitingStateMapRef.current;

    const registerAudioElement = (audioElement: HTMLAudioElement) => {
      applyListenPlaybackSpeedToAudioElement(
        audioElement,
        playbackSpeedRef.current,
      );

      if (audioListenerCleanupMapRef.current.has(audioElement)) {
        return;
      }

      const setWaitingState = (isWaiting: boolean) => {
        audioWaitingStateMapRef.current.set(audioElement, isWaiting);
      };
      const handlePlaybackStarted = () => {
        setWaitingState(false);
        setPlaybackState(prevState => ({
          ...prevState,
          hasCompletedCurrentStepAudio: false,
        }));
        syncMediaPlaybackState();
      };
      const handlePlaybackWaiting = () => {
        setWaitingState(true);
        setPlaybackState(prevState => ({
          ...prevState,
          hasCompletedCurrentStepAudio: false,
        }));
        syncMediaPlaybackState();
      };
      const handlePlaybackReady = () => {
        setWaitingState(false);
        syncMediaPlaybackState();
      };
      const handlePlaybackPaused = () => {
        setWaitingState(false);
        syncMediaPlaybackState();
      };
      const handlePlaybackEnded = () => {
        setWaitingState(false);
        setPlaybackState(prevState => ({
          ...prevState,
          hasCompletedCurrentStepAudio: true,
        }));
        syncMediaPlaybackState();
      };

      audioWaitingStateMapRef.current.set(audioElement, false);
      audioElement.addEventListener('play', handlePlaybackStarted);
      audioElement.addEventListener('playing', handlePlaybackStarted);
      audioElement.addEventListener('loadstart', handlePlaybackWaiting);
      audioElement.addEventListener('waiting', handlePlaybackWaiting);
      audioElement.addEventListener('seeking', handlePlaybackWaiting);
      audioElement.addEventListener('canplay', handlePlaybackReady);
      audioElement.addEventListener('canplaythrough', handlePlaybackReady);
      audioElement.addEventListener('seeked', handlePlaybackReady);
      audioElement.addEventListener('pause', handlePlaybackPaused);
      audioElement.addEventListener('ended', handlePlaybackEnded);
      audioListenerCleanupMapRef.current.set(audioElement, () => {
        audioElement.removeEventListener('play', handlePlaybackStarted);
        audioElement.removeEventListener('playing', handlePlaybackStarted);
        audioElement.removeEventListener('loadstart', handlePlaybackWaiting);
        audioElement.removeEventListener('waiting', handlePlaybackWaiting);
        audioElement.removeEventListener('seeking', handlePlaybackWaiting);
        audioElement.removeEventListener('canplay', handlePlaybackReady);
        audioElement.removeEventListener('canplaythrough', handlePlaybackReady);
        audioElement.removeEventListener('seeked', handlePlaybackReady);
        audioElement.removeEventListener('pause', handlePlaybackPaused);
        audioElement.removeEventListener('ended', handlePlaybackEnded);
        audioWaitingStateMapRef.current.delete(audioElement);
      });
      syncMediaPlaybackState();
    };

    const syncAudioElements = () => {
      const nextAudioElements = new Set(
        Array.from(container.querySelectorAll('audio')),
      );

      audioListenerCleanupMapRef.current.forEach((cleanup, audioElement) => {
        if (nextAudioElements.has(audioElement)) {
          return;
        }
        cleanup();
        audioListenerCleanupMapRef.current.delete(audioElement);
      });

      nextAudioElements.forEach(registerAudioElement);
      syncMediaPlaybackState();
    };

    syncAudioElements();

    const mutationObserver = new MutationObserver(() => {
      syncAudioElements();
    });
    mutationObserver.observe(container, {
      childList: true,
      subtree: true,
    });

    return () => {
      mutationObserver.disconnect();
      audioListenerCleanupMap.forEach(cleanup => {
        cleanup();
      });
      audioListenerCleanupMap.clear();
      audioWaitingStateMap.clear();
    };
  }, [chatRef, syncMediaPlaybackState]);

  useEffect(() => {
    const container = chatRef.current;
    if (!container) {
      return;
    }

    const syncPlaybackSpeedToAudio = (audioElement: HTMLAudioElement) => {
      applyListenPlaybackSpeedToAudioElement(audioElement, playbackSpeed);
    };

    Array.from(container.querySelectorAll<HTMLAudioElement>('audio')).forEach(
      syncPlaybackSpeedToAudio,
    );
    audioWaitingStateMapRef.current.forEach((_isWaiting, audioElement) => {
      syncPlaybackSpeedToAudio(audioElement);
    });
  }, [chatRef, playbackSpeed]);

  useEffect(() => {
    if (!pausePlaybackWhen) {
      return;
    }

    const audioContainers = [
      initialChatContainerRef.current,
      chatRef.current,
      slideShellRef.current,
    ].filter((container): container is HTMLDivElement => Boolean(container));

    const uniqueAudioElements = new Set<HTMLAudioElement>();
    audioContainers.forEach(container => {
      Array.from(container.querySelectorAll<HTMLAudioElement>('audio')).forEach(
        audioElement => {
          uniqueAudioElements.add(audioElement);
        },
      );
    });

    uniqueAudioElements.forEach(audioElement => {
      if (!audioElement.paused) {
        audioElement.pause();
      }
    });
  }, [chatRef, pausePlaybackWhen]);

  const canTrackKeyboardNavigation =
    variant === 'listen' &&
    !previewMode &&
    Boolean(shifuBid && lessonId) &&
    isPlaybackRestoreReady &&
    generatedTimelineStepCount > 1;

  useEffect(() => {
    if (!canTrackKeyboardNavigation) {
      return;
    }

    let clearPendingTimer: number | undefined;
    const observeVerticalShortcut = (event: KeyboardEvent) => {
      if (
        (event.key !== 'ArrowUp' && event.key !== 'ArrowDown') ||
        event.isComposing ||
        shouldIgnoreSlideShortcutEvent(event)
      ) {
        return;
      }

      const currentIndex = observedStepIndexRef.current;
      const previous = event.key === 'ArrowUp';
      const targetIndex = currentIndex + (previous ? -1 : 1);
      pendingKeyboardNavigationRef.current = null;
      if (
        currentIndex < 0 ||
        targetIndex < 0 ||
        targetIndex >= markerStepCount
      ) {
        return;
      }

      // Slide reports the committed index without the initiating input.
      pendingKeyboardNavigationRef.current = {
        event,
        targetIndex,
        direction: previous ? 'previous' : 'next',
      };
      window.clearTimeout(clearPendingTimer);
      clearPendingTimer = window.setTimeout(() => {
        pendingKeyboardNavigationRef.current = null;
      }, 0);
    };

    window.addEventListener('keydown', observeVerticalShortcut, true);
    return () => {
      window.removeEventListener('keydown', observeVerticalShortcut, true);
      window.clearTimeout(clearPendingTimer);
      pendingKeyboardNavigationRef.current = null;
    };
  }, [canTrackKeyboardNavigation, lessonId, markerStepCount, shifuBid]);

  const handleStepChange = useCallback(
    (element: SlideElement | undefined, index: number) => {
      const blockBid = (element as ListenSlideElement | undefined)?.blockBid;
      if (observedStepIndexRef.current !== index) {
        observedStepIndexRef.current = index;
        const shortcut = pendingKeyboardNavigationRef.current;
        pendingKeyboardNavigationRef.current = null;
        if (
          canTrackKeyboardNavigation &&
          shifuBid &&
          blockBid &&
          blockBid !== 'empty-ppt' &&
          element?.is_marker &&
          shortcut?.event.defaultPrevented &&
          shortcut.targetIndex === index
        ) {
          try {
            void Promise.resolve(
              trackEvent('learner_listen_slide_keyboard_navigate', {
                shifu_bid: shifuBid,
                surface: 'learner_listen',
                direction: shortcut.direction,
              }),
            ).catch(() => {});
          } catch {}
        }
      }

      if (blockBid && blockBid !== 'empty-ppt') {
        setCurrentStepBlockBid(blockBid);
      }

      setPlaybackState(prevState => {
        if (
          prevState.currentStepIndex === index &&
          prevState.totalStepCount === markerStepCount
        ) {
          return prevState;
        }

        return {
          ...prevState,
          currentStepIndex: index,
          totalStepCount: markerStepCount,
        };
      });
    },
    [canTrackKeyboardNavigation, markerStepCount, shifuBid, trackEvent],
  );

  useEffect(() => {
    if (!mobileStyle) {
      mobileViewportOrientationRef.current = '';
      return;
    }
    setIsMobileAskOpen(false);
    setIsMobileAskPanelMounted(false);
  }, [mobileStyle]);

  useEffect(() => {
    if (!mobileStyle || typeof window === 'undefined') {
      mobileViewportOrientationRef.current = '';
      return;
    }

    const getViewportOrientation = () =>
      window.innerWidth > window.innerHeight ? 'landscape' : 'portrait';

    mobileViewportOrientationRef.current = getViewportOrientation();
    let animationFrameId = 0;

    let shouldForceReset = false;

    const handleViewportChange = (forceReset = false) => {
      shouldForceReset = shouldForceReset || forceReset;
      if (animationFrameId) {
        window.cancelAnimationFrame(animationFrameId);
      }

      animationFrameId = window.requestAnimationFrame(() => {
        animationFrameId = 0;
        const forceNextReset = shouldForceReset;
        shouldForceReset = false;
        const nextOrientation = getViewportOrientation();
        if (
          !forceNextReset &&
          mobileViewportOrientationRef.current === nextOrientation
        ) {
          return;
        }

        mobileViewportOrientationRef.current = nextOrientation;
        resetMobileSlideViewport();
      });
    };

    const handleOrientationChange = () => {
      handleViewportChange(true);
    };
    const handleResize = () => {
      handleViewportChange(false);
    };
    const screenOrientation = window.screen.orientation;

    window.addEventListener('orientationchange', handleOrientationChange);
    window.addEventListener('resize', handleResize);
    screenOrientation?.addEventListener?.('change', handleOrientationChange);

    return () => {
      if (animationFrameId) {
        window.cancelAnimationFrame(animationFrameId);
      }
      window.removeEventListener('orientationchange', handleOrientationChange);
      window.removeEventListener('resize', handleResize);
      screenOrientation?.removeEventListener?.(
        'change',
        handleOrientationChange,
      );
    };
  }, [mobileStyle, resetMobileSlideViewport]);

  useEffect(() => {
    if (!mobileStyle) {
      return;
    }

    handlePlayerCustomActionClose();
  }, [handlePlayerCustomActionClose, mobileStyle]);

  useEffect(() => {
    if (!mobileStyle || !isMobileAskOpen) {
      return;
    }

    const handleWindowPointerDown = (event: PointerEvent) => {
      const eventTarget = event.target as Node | null;

      if (!eventTarget) {
        return;
      }

      if (mobileAskActionRef.current?.contains(eventTarget)) {
        return;
      }

      if (customAskOverlayRef.current?.contains(eventTarget)) {
        return;
      }

      handleMobileAskClose();
    };

    window.addEventListener('pointerdown', handleWindowPointerDown);

    return () => {
      window.removeEventListener('pointerdown', handleWindowPointerDown);
    };
  }, [handleMobileAskClose, isMobileAskOpen, mobileStyle]);

  useEffect(() => {
    if (mobileStyle || !playerCustomActionState.isActive) {
      return;
    }

    const handleWindowPointerDown = (event: PointerEvent) => {
      const eventTarget = event.target as Node | null;

      if (!eventTarget) {
        return;
      }

      if (desktopAskActionRef.current?.contains(eventTarget)) {
        return;
      }

      if (customAskOverlayRef.current?.contains(eventTarget)) {
        return;
      }

      handlePlayerCustomActionClose();
    };

    window.addEventListener('pointerdown', handleWindowPointerDown);

    return () => {
      window.removeEventListener('pointerdown', handleWindowPointerDown);
    };
  }, [
    handlePlayerCustomActionClose,
    mobileStyle,
    playerCustomActionState.isActive,
  ]);

  useEffect(() => {
    const currentStepHasAudio = hasListenStepAudio(currentMarkerStepElement);
    const currentStepHasBlockingInteraction = hasBlockingListenInteraction(
      currentMarkerStepElement,
    );
    const isSameMarkerStep =
      previousMarkerStepKeyRef.current === currentMarkerStepKey;

    setPlaybackState(prevState => {
      const nextHasCompletedCurrentStepAudio =
        resolveCurrentStepAudioCompletion({
          previousStepHasAudio: prevState.currentStepHasAudio,
          nextStepHasAudio: currentStepHasAudio,
          previousCompleted: prevState.hasCompletedCurrentStepAudio,
          isSameMarkerStep,
        });

      if (
        prevState.totalStepCount === markerStepCount &&
        prevState.currentStepHasAudio === currentStepHasAudio &&
        prevState.currentStepHasBlockingInteraction ===
          currentStepHasBlockingInteraction &&
        prevState.hasCompletedCurrentStepAudio ===
          nextHasCompletedCurrentStepAudio
      ) {
        return prevState;
      }

      return {
        ...prevState,
        totalStepCount: markerStepCount,
        currentStepHasAudio,
        currentStepHasBlockingInteraction,
        hasCompletedCurrentStepAudio: nextHasCompletedCurrentStepAudio,
      };
    });
    previousMarkerStepKeyRef.current = currentMarkerStepKey;
  }, [currentMarkerStepElement, currentMarkerStepKey, markerStepCount]);

  useEffect(() => {
    onPlaybackStateChange?.({
      isAudioPlaying: playbackState.isAudioPlaying,
      isAudioSequenceActive: getListenPlaybackSequenceActive(playbackState),
    });
  }, [onPlaybackStateChange, playbackState]);

  const shouldDelayTailInteractionFeedbackPrompt = useMemo(
    () =>
      shouldDelayListenFeedbackPromptForTailInteraction({
        lastItemIsLessonFeedbackInteraction,
        markerStepCount,
        currentStepIndex: playbackState.currentStepIndex,
        currentStepHasAudio: playbackState.currentStepHasAudio,
        currentStepHasBlockingInteraction:
          playbackState.currentStepHasBlockingInteraction,
        currentStepElementType: currentMarkerStepElement?.type,
      }),
    [
      currentMarkerStepElement?.type,
      lastItemIsLessonFeedbackInteraction,
      markerStepCount,
      playbackState.currentStepHasAudio,
      playbackState.currentStepHasBlockingInteraction,
      playbackState.currentStepIndex,
    ],
  );

  useLayoutEffect(() => {
    if (!shouldDelayTailInteractionFeedbackPrompt) {
      setHasSettledTailInteraction(true);
      return;
    }

    setHasSettledTailInteraction(false);
    const timer = window.setTimeout(() => {
      setHasSettledTailInteraction(true);
    }, LESSON_FEEDBACK_TAIL_INTERACTION_SETTLE_DELAY_MS);

    return () => {
      window.clearTimeout(timer);
    };
  }, [currentMarkerStepKey, shouldDelayTailInteractionFeedbackPrompt]);

  const isLessonFeedbackPromptReady = useMemo(() => {
    return isListenLessonFeedbackPromptReady({
      lastItemIsLessonFeedbackInteraction,
      markerStepCount,
      currentStepIndex: playbackState.currentStepIndex,
      isPlaybackSequenceActive: getListenPlaybackSequenceActive(playbackState),
      hasSettledTailInteraction,
    });
  }, [
    hasSettledTailInteraction,
    lastItemIsLessonFeedbackInteraction,
    markerStepCount,
    playbackState,
  ]);

  useEffect(() => {
    onLessonFeedbackPromptStateChange?.(isLessonFeedbackPromptReady);
  }, [isLessonFeedbackPromptReady, onLessonFeedbackPromptStateChange]);

  useEffect(() => {
    previousMarkerStepKeyRef.current = '';
    setPlaybackState(prevState =>
      resetListenPlaybackStateForSequence(prevState, markerStepCount),
    );
    setHasSettledTailInteraction(false);
  }, [lessonId, markerSequenceKey, markerStepCount]);

  useEffect(() => {
    setPlaybackState(prevState =>
      reconcileListenPlaybackStepCount(prevState, markerStepCount),
    );
  }, [markerStepCount]);

  useEffect(
    () => () => {
      onPlaybackStateChange?.({
        isAudioPlaying: false,
        isAudioSequenceActive: false,
      });
      onLessonFeedbackPromptStateChange?.(false);
    },
    [onLessonFeedbackPromptStateChange, onPlaybackStateChange],
  );

  const playerCustomActions = useCallback(
    (context: SlidePlayerCustomActionContext) => {
      const playbackSpeedLabel = t('module.chat.listenPlaybackSpeedValue', {
        speed: playbackSpeed,
      });
      const playbackSpeedAction = (
        <ListenPlaybackSpeedPlayerAction
          ariaLabel={t('module.chat.listenPlaybackSpeedAriaLabel', {
            speed: playbackSpeedLabel,
          })}
          label={t('module.chat.listenPlaybackSpeedLabel')}
          onPlaybackSpeedChange={handleListenPlaybackSpeedChange}
          playbackSpeed={playbackSpeed}
          portalContainer={fullscreenPortalContainer}
        />
      );

      if (isAskDisabled) {
        return playbackSpeedAction;
      }

      if (mobileStyle) {
        return (
          <>
            {playbackSpeedAction}
            <ListenSlideAskPlayerAction
              context={context}
              label={t('module.chat.ask')}
              onContextChange={handlePlayerCustomActionContextChange}
              disabled={isAskActionDisabled}
              renderButton={false}
            />
          </>
        );
      }

      return (
        <>
          {playbackSpeedAction}
          <ListenSlideAskPlayerAction
            actionRef={desktopAskActionRef}
            context={context}
            label={t('module.chat.ask')}
            onContextChange={handlePlayerCustomActionContextChange}
            disabled={isAskActionDisabled}
          />
        </>
      );
    },
    [
      fullscreenPortalContainer,
      handleListenPlaybackSpeedChange,
      handlePlayerCustomActionContextChange,
      isAskActionDisabled,
      isAskDisabled,
      mobileStyle,
      playbackSpeed,
      t,
    ],
  );

  const shouldRenderMobileAskEntry =
    showMobileAskEntry &&
    !isAskDisabled &&
    mobileStyle &&
    !shouldRenderEmptyPpt;
  const isMobileFullscreen = mobileViewMode === 'fullscreen';
  const fullscreenHeaderContent = useMemo(() => {
    if (!courseName && !sectionTitle) {
      return null;
    }

    return (
      <div className='flex w-full min-w-0 items-center gap-3 text-[var(--slide-mobile-fullscreen-chrome-foreground,var(--foreground))]'>
        <div className='flex min-w-0 flex-1 items-center gap-3'>
          {courseAvatar ? (
            <Avatar className='h-8 w-8 shrink-0'>
              <AvatarImage
                src={courseAvatar}
                alt=''
              />
            </Avatar>
          ) : null}
          <div className='flex min-w-0 flex-col justify-center'>
            {courseName ? (
              <span
                className='truncate text-base font-bold leading-5 text-current'
                lang={titleLanguage}
              >
                {courseName}
              </span>
            ) : null}
            {sectionTitle ? (
              <span
                className='truncate text-xs leading-4 text-current opacity-80'
                lang={titleLanguage}
              >
                {sectionTitle}
              </span>
            ) : null}
          </div>
        </div>
        {previewMode ? null : (
          <LearnerCourseShareButton
            surface='learner_mobile_fullscreen'
            className='h-8 w-8 shrink-0 text-current shadow-none hover:bg-current/10 hover:text-current'
            tooltipSide='bottom'
          />
        )}
      </div>
    );
  }, [courseAvatar, courseName, previewMode, sectionTitle, titleLanguage]);
  const fullscreenHeader = useMemo(
    () => ({
      content: fullscreenHeaderContent,
    }),
    [fullscreenHeaderContent],
  );
  const handleMobileViewModeChange = useCallback(
    (viewMode: MobileViewMode) => {
      if (mobileViewModeRef.current === viewMode) {
        return;
      }

      mobileViewModeRef.current = viewMode;
      setMobileViewMode(viewMode);
      resetMobileSlideViewport();
    },
    [resetMobileSlideViewport],
  );

  useEffect(() => {
    mobileViewModeRef.current = mobileViewMode;
  }, [mobileViewMode]);

  useEffect(() => {
    onMobileViewModeChange?.(mobileViewMode);
  }, [mobileViewMode, onMobileViewModeChange]);

  const syncFullscreenPortalContainer = useCallback(() => {
    const slideShellElement = slideShellRef.current;
    if (!slideShellElement) {
      setFullscreenPortalContainer(null);
      return;
    }

    const nextContainer =
      slideShellElement.querySelector<HTMLElement>(
        '.listen-slide-root .slide__viewport',
      ) ?? null;

    if (!nextContainer) {
      setFullscreenPortalContainer(null);
      return;
    }

    if (isMobileFullscreen) {
      setFullscreenPortalContainer(nextContainer);
      return;
    }

    const fullscreenElement = getDocumentFullscreenElement();
    const isCurrentSlideInBrowserFullscreen = Boolean(
      fullscreenElement && slideShellElement.contains(fullscreenElement),
    );

    setFullscreenPortalContainer(
      isCurrentSlideInBrowserFullscreen ? nextContainer : null,
    );
  }, [isMobileFullscreen]);

  useEffect(() => {
    const syncContainer = () => {
      window.requestAnimationFrame(() => {
        syncFullscreenPortalContainer();
      });
    };

    syncContainer();

    document.addEventListener('fullscreenchange', syncContainer);
    document.addEventListener('webkitfullscreenchange', syncContainer);

    return () => {
      document.removeEventListener('fullscreenchange', syncContainer);
      document.removeEventListener('webkitfullscreenchange', syncContainer);
    };
  }, [syncFullscreenPortalContainer]);

  const mobileAskEntryButton = shouldRenderMobileAskEntry ? (
    <button
      type='button'
      className={cn(
        'listen-slide-mobile-ask-entry listen-slide-mobile-ask-button',
        isMobileFullscreen && 'listen-slide-mobile-ask-entry--landscape',
        isAskActionDisabled && 'listen-slide-mobile-ask-button--disabled',
      )}
      aria-pressed={isMobileAskOpen}
      aria-disabled={isAskActionDisabled}
      disabled={isAskActionDisabled}
      onClick={handleMobileAskToggle}
      ref={mobileAskActionRef}
    >
      <Image
        src={AskIcon.src}
        alt=''
        width={14}
        height={14}
      />
      <span>{t('module.chat.ask')}</span>
    </button>
  ) : null;

  const shouldRenderDesktopAskOverlay =
    showAskOverlays &&
    !isAskDisabled &&
    isDesktopAskPanelMounted &&
    !mobileStyle &&
    !shouldRenderEmptyPpt;
  const shouldRenderMobileAskPanel =
    showAskOverlays &&
    !isAskDisabled &&
    isMobileAskPanelMounted &&
    !shouldRenderEmptyPpt;
  const shouldRenderManualFullscreenButton =
    showManualFullscreenButton && !isClassroomFullscreenActive;
  const listenPlayerClassName =
    variant === 'listen' ? 'listen-slide-player' : '';

  const desktopAskOverlay = shouldRenderDesktopAskOverlay ? (
    <div
      className='slide-ask-overlay slide-ask-overlay--with-player'
      aria-hidden={!playerCustomActionState.isActive}
      ref={customAskOverlayRef}
      style={playerCustomActionState.isActive ? undefined : { display: 'none' }}
    >
      <div className='slide-player__ask-card'>
        <div className='slide-player__ask-body'>
          <AskBlock
            askMode={askMode}
            liveVoice={liveVoice}
            liveVoiceSurface='listen_player'
            askList={playerCustomAskList}
            className='listen-slide-ask-block'
            element_bid={renderedPlayerCustomAskElementBid}
            hasDictationAnchor={items.some(
              item =>
                item.element_bid === renderedPlayerCustomAskElementBid &&
                item.isDictationAnchor === true,
            )}
            isExpanded={playerCustomActionState.isActive}
            onToggleAskExpanded={handlePlayerCustomActionClose}
            outline_bid={lessonId}
            preview_mode={previewMode}
            shifu_bid={shifuBid}
          />
        </div>
      </div>
      <div className='slide-player__ask-arrow' />
    </div>
  ) : null;

  return (
    <div
      className={cn(
        'listen-reveal-wrapper',
        previewMode && !mobileStyle && 'listen-reveal-wrapper--preview',
        variant === 'classroom' && 'listen-reveal-wrapper--classroom',
        playerLayoutReserved && 'listen-reveal-wrapper--with-player',
        mobileStyle ? 'mobile bg-white' : 'bg-[var(--color-slide-desktop-bg)]',
      )}
      ref={chatRef}
    >
      <div
        className='listen-slide-shell'
        ref={slideShellRef}
      >
        {isMobileFullscreen && mobileAskEntryButton
          ? fullscreenPortalContainer
            ? createPortal(mobileAskEntryButton, fullscreenPortalContainer)
            : mobileAskEntryButton
          : null}
        {!isMobileFullscreen ? mobileAskEntryButton : null}
        {shouldRenderMobileAskPanel ? (
          mobileStyle ? (
            isMobileFullscreen && fullscreenPortalContainer ? (
              createPortal(
                <div
                  className='listen-slide-mobile-ask-panel listen-slide-mobile-ask-panel--landscape'
                  aria-hidden={!isMobileAskOpen}
                  ref={customAskOverlayRef}
                  style={isMobileAskOpen ? undefined : { display: 'none' }}
                >
                  <AskBlock
                    askMode={askMode}
                    liveVoice={liveVoice}
                    liveVoiceSurface='listen_player'
                    askList={currentAskList}
                    className='listen-slide-ask-block'
                    element_bid={renderedMobileAskElementBid}
                    hasDictationAnchor={items.some(
                      item =>
                        item.element_bid === renderedMobileAskElementBid &&
                        item.isDictationAnchor === true,
                    )}
                    forceDesktopSlidePanel={true}
                    isExpanded={isMobileAskOpen}
                    onToggleAskExpanded={handleMobileAskClose}
                    outline_bid={lessonId}
                    preview_mode={previewMode}
                    shifu_bid={shifuBid}
                  />
                </div>,
                fullscreenPortalContainer,
              )
            ) : (
              <div
                className='listen-slide-mobile-ask-panel'
                aria-hidden={!isMobileAskOpen}
                ref={customAskOverlayRef}
                style={isMobileAskOpen ? undefined : { display: 'none' }}
              >
                <AskBlock
                  askMode={askMode}
                  liveVoice={liveVoice}
                  liveVoiceSurface='listen_player'
                  askList={currentAskList}
                  className='listen-slide-ask-block'
                  element_bid={renderedMobileAskElementBid}
                  hasDictationAnchor={items.some(
                    item =>
                      item.element_bid === renderedMobileAskElementBid &&
                      item.isDictationAnchor === true,
                  )}
                  isExpanded={isMobileAskOpen}
                  onToggleAskExpanded={handleMobileAskClose}
                  outline_bid={lessonId}
                  preview_mode={previewMode}
                  shifu_bid={shifuBid}
                />
              </div>
            )
          ) : null
        ) : null}
        {desktopAskOverlay
          ? fullscreenPortalContainer
            ? createPortal(desktopAskOverlay, fullscreenPortalContainer)
            : desktopAskOverlay
          : null}
        <Slide
          showImageInput={editableAnswer}
          renderInputActions={
            editableAnswer &&
            answerItem?.isDictationAnchor === true &&
            !answerItem.user_input?.trim() &&
            !interactionInputMap[answerItem.element_bid]?.trim() &&
            answerItem.element_bid &&
            shifuBid &&
            lessonId
              ? input => (
                  <DictationInputAction
                    {...input}
                    mode='listen'
                    target={{
                      shifuBid,
                      outlineBid: lessonId,
                      elementBid: answerItem.element_bid,
                      preview: previewMode,
                    }}
                    attachments={images}
                  />
                )
              : undefined
          }
          imageInput={
            inputTarget?.type === 'interaction' ? imageInput : undefined
          }
          className={cn(
            'h-full w-full listen-slide-root',
            isMobileFullscreen && 'listen-slide-root--landscape',
          )}
          locale={markdownFlowLocale}
          // Known guide output language is independent of its title and UI.
          lang={contentLanguage ?? ''}
          elementList={renderedElementList}
          interactionTexts={{
            title:
              currentMarkerStepElement?.interaction_question ??
              t('module.chat.listenInteractionHint'),
          }}
          bufferingText={{
            waitingForAudio: t('module.chat.thinking'),
          }}
          onPlayerVisibilityChange={onPlayerVisibilityChange}
          onPlaybackCheckpoint={handlePlaybackCheckpoint}
          onSlideProgressNavigate={handleSlideProgressNavigate}
          onStepChange={handleStepChange}
          interactionDefaultValueOptions={
            lessonFeedbackInteractionDefaultValueOptions
          }
          disableLoadingOverlay={disableLoadingOverlay}
          fullscreenHeader={fullscreenHeader}
          onSend={handleInteractionSend}
          onPlaceholderAccepted={handlePlaceholderAccepted}
          onMobileViewModeChange={handleMobileViewModeChange}
          playbackRestoreRequest={playbackRestoreRequest}
          playerClassName={cn(
            listenPlayerClassName,
            mobileStyle ? 'listen-slide-player-mobile' : '',
            playerClassName,
          )}
          playerCustomActionPauseOnActive={pausePlayerCustomActionOnActive}
          playerCustomActions={enableCustomActions ? playerCustomActions : null}
          playerEnabled={!shouldRenderEmptyPpt && isPlaybackRestoreReady}
          isSlideProgressGenerating={variant === 'listen' && isGenerating}
          showSlideProgress={variant === 'listen'}
        />
        {shouldRenderManualFullscreenButton ? (
          <button
            type='button'
            className='classroom-fullscreen-button'
            onClick={() => {
              void requestClassroomFullscreen();
            }}
          >
            <Maximize2
              aria-hidden='true'
              size={22}
              strokeWidth={2.2}
            />
            <span>{t('module.chat.classroomEnterFullscreen')}</span>
          </button>
        ) : null}
        {isLoading ? (
          <div
            className={cn(
              'pointer-events-none absolute inset-0 z-[91] flex items-center justify-center backdrop-blur-sm',
              mobileStyle
                ? 'bg-white/75'
                : 'bg-[var(--color-slide-desktop-bg)]/70',
            )}
          >
            <div className='flex flex-col items-center gap-3 text-primary'>
              <LoadingDots
                ariaLabel={t('module.chat.audioLoading')}
                count={4}
                durationMs={960}
                dotClassName='bg-primary'
                gap={5}
                restOpacity={0.2}
                size={5}
              />
            </div>
          </div>
        ) : null}
      </div>
    </div>
  );
};

ListenModeSlideRenderer.displayName = 'ListenModeSlideRenderer';

export default memo(ListenModeSlideRenderer);
