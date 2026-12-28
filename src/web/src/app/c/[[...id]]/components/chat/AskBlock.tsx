import { requestFailureCategory } from '@/lib/toast-variant';
import React, {
  useState,
  useRef,
  useCallback,
  useContext,
  useEffect,
  useLayoutEffect,
} from 'react';
import { cn } from '@/lib/utils';
import { lessonFeedbackInteractionDefaultValueOptions } from '@/lib/lesson-feedback-interaction-defaults';
import { useTranslation } from 'react-i18next';
import { Maximize2, Minimize2, X } from 'lucide-react';
import { ContentRender, MarkdownFlowInput } from 'markdown-flow-ui/renderer';
import { getRunMessage, SSE_INPUT_TYPE, SSE_OUTPUT_TYPE } from '@/api/learning';
import apiService from '@/api';
import { fixMarkdownStream } from '@/lib/markdown-utils';
import LoadingBar from './LoadingBar';
import StreamingLoadingDotsBar from '@/components/chat/StreamingLoadingDotsBar';
import styles from './AskBlock.module.scss';
import FeedbackCommandHighlight from './FeedbackCommandHighlight';
import { toast, toastOnce } from '@/hooks/use-toast';
import { AppContext } from '../app-context';
import { BLOCK_TYPE } from '@/api/learning';
import { Avatar, AvatarImage } from '@/components/ui/Avatar';
import { useCourseStore } from '@/store/use-course-store';
import {
  EMPTY_ASK_MESSAGE_LIST,
  normalizeAskMessageList,
  type AskMessage,
} from './ask-state';
import { useAskStateStore } from './use-ask-state-store';
import { CHAT_TYPEWRITER_SPEED_MS } from '@/constants/ui-constants';
import { resolveMarkdownFlowLocale } from '@/lib/markdown-flow-locale';
import { isRtlLocale } from '@/lib/i18n-locales';
import {
  AI_SERVICE_ERROR_TOAST_DEDUPE_MS,
  AI_SERVICE_ERROR_TOAST_KEY,
  resolveAiServiceErrorToast,
} from '@/lib/ai-service-error';
import {
  isCreditInsufficientBusinessCode,
  resolveCourseCreditInsufficientAudience,
  showCreditInsufficientToast,
} from '@/lib/credit-insufficient-toast';
import { useTracking } from '@/hooks/use-tracking';
import { useLearnerImages } from '@/hooks/use-learner-images';
import { composeLearnerImages, splitLearnerImages } from '@/lib/learner-images';
import { LearnerImagePreview } from '@/components/chat/LearnerImagePreview';
import { Button } from '@/components/ui/Button';
import {
  isProductFeedbackTooLong,
  PRODUCT_FEEDBACK_MAX_LENGTH,
} from '@/lib/product-feedback';
import { useLiveReadinessAnalytics } from '@/components/live-ask/use-live-readiness-analytics';
import {
  LiveVoiceAskControls,
  LiveVoiceAskInput,
} from '@/components/live-ask/LiveVoiceAskControls';
import type {
  LiveVoiceAskController,
  LiveVoiceAskTarget,
} from '@/components/live-ask/use-live-voice-ask';
export type { AskMessage } from './ask-state';

type AskSubmissionMethod = 'button' | 'keyboard';
type AskDraft = { text: string; images: string[] };
type FailedAskQuestion = AskDraft & {
  shifu_bid: string;
  outline_bid: string;
  element_bid: string;
};
type AskRetry = {
  draft: FailedAskQuestion;
  submissionMethod: AskSubmissionMethod;
};

// Keep the existing report series across the Ask rename.
const ASK_SUBMIT_EVENT = 'learner_follow_up_submit';
const ASK_DRAFT_RESTORED_EVENT = 'learner_follow_up_draft_restored';
const FEEDBACK_COMMAND = '/feedback';
const FEEDBACK_PREFIX = /^\/feedback(?=\s|$)/;

export interface AskBlockProps {
  askMode?: 'text' | 'live_voice' | 'disabled';
  liveVoice?: LiveVoiceAskController;
  liveVoiceSurface?: LiveVoiceAskTarget['surface'];
  askList?: AskMessage[];
  className?: string;
  isExpanded?: boolean;
  readonlyHistory?: boolean;
  printMode?: boolean;
  forceDesktopSlidePanel?: boolean;
  shifu_bid: string;
  outline_bid: string;
  preview_mode?: boolean;
  element_bid: string;
  onToggleAskExpanded?: (element_bid: string) => void;
}

/**
 * AskBlock
 * Ask area component that contains the Q&A list and custom input box with streaming support
 */
export default function AskBlock({
  askMode = 'text',
  liveVoice,
  liveVoiceSurface = 'read_content',
  askList = [],
  className,
  isExpanded = undefined,
  readonlyHistory = false,
  printMode = false,
  forceDesktopSlidePanel = false,
  shifu_bid,
  outline_bid,
  preview_mode = false,
  element_bid,
  onToggleAskExpanded,
}: AskBlockProps) {
  const { t, i18n } = useTranslation();
  const isLive = askMode === 'live_voice';
  const liveTarget: LiveVoiceAskTarget = {
    anchorElementBid: element_bid,
    surface: preview_mode ? 'teacher_preview' : liveVoiceSurface,
  };
  const liveRef = useRef(liveVoice);
  liveRef.current = liveVoice;
  const liveSubmissionRef = useRef(false);
  const hostLanguage = i18n.resolvedLanguage ?? i18n.language;
  const markdownFlowLocale = resolveMarkdownFlowLocale(hostLanguage);
  const { mobileStyle } = useContext(AppContext);
  const { trackEvent } = useTracking();
  const courseAvatar = useCourseStore(state => state.courseAvatar);
  const isCurrentUserCourseOwner = useCourseStore(
    state => state.isCurrentUserCourseOwner,
  );
  const creditInsufficientAudience = resolveCourseCreditInsufficientAudience({
    previewMode: preview_mode,
    isCurrentUserCourseOwner,
  });
  const ensureLessonScope = useAskStateStore(state => state.ensureLessonScope);
  const hydrateAskList = useAskStateStore(state => state.hydrateAskList);
  const setAskList = useAskStateStore(state => state.setAskList);
  const lessonScopeKey = useAskStateStore(state => state.lessonScopeKey);
  const scopedAskListByAnchorElementBid = useAskStateStore(
    state => state.askListByAnchorElementBid,
  );
  const storedAskList =
    lessonScopeKey === outline_bid
      ? (scopedAskListByAnchorElementBid[element_bid] ?? EMPTY_ASK_MESSAGE_LIST)
      : EMPTY_ASK_MESSAGE_LIST;
  const displayList =
    storedAskList.length || !askList.length
      ? storedAskList
      : normalizeAskMessageList(askList);
  const hasDisplayMessages = displayList.length > 0;
  const hasStreamingAnswerTypewriterMessage = displayList.some(
    item =>
      item.type === BLOCK_TYPE.ANSWER &&
      item.isStreaming === true &&
      item.shouldUseTypewriter === true,
  );

  const isSlideAskBlock = className?.includes('listen-slide-ask-block');
  const reportDraftRecovery =
    isSlideAskBlock &&
    isExpanded &&
    askMode === 'text' &&
    !preview_mode &&
    !printMode &&
    !readonlyHistory;
  const [inputValue, setInputValue] = useState('');
  const draftEditRevision = useRef(0);
  const restoredFailedDraftRef = useRef(false);
  const failedDraftsRef = useRef(
    new Map<string, { text: string; images: string[] }>(),
  );
  const askTargetKey = `${shifu_bid}:${outline_bid}:${element_bid}`;
  const liveAskTargetKeyRef = useRef(askTargetKey);
  liveAskTargetKeyRef.current = askTargetKey;
  const previousAskTargetKeyRef = useRef(askTargetKey);
  const [failedQuestions, setFailedQuestions] = useState<FailedAskQuestion[]>(
    [],
  );
  const failedQuestion = failedQuestions.find(
    question =>
      question.shifu_bid === shifu_bid &&
      question.outline_bid === outline_bid &&
      question.element_bid === element_bid,
  );
  const reportEnabled = askMode === 'text' && !preview_mode;
  const reportBody =
    reportEnabled && FEEDBACK_PREFIX.test(inputValue)
      ? inputValue.slice(FEEDBACK_COMMAND.length + 1)
      : null;
  const feedbackHint =
    reportBody !== null && !reportBody.trim()
      ? t('module.chat.reportDestination')
      : undefined;
  const reportSubmissionRef = useRef(false);
  const [isSubmittingReport, setIsSubmittingReport] = useState(false);
  const {
    images: attachedImages,
    setImages: setAttachedImages,
    uploading: imagesUploading,
    imageInput,
  } = useLearnerImages(askTargetKey, 'ask', preview_mode);
  // Runs after useLearnerImages clears the previous target's images, so the
  // images restored here are kept.
  useEffect(() => {
    const previousKey = previousAskTargetKeyRef.current;
    if (previousKey === askTargetKey) {
      return;
    }
    previousAskTargetKeyRef.current = askTargetKey;

    const leavesFailedDraft = restoredFailedDraftRef.current;
    if (leavesFailedDraft) {
      failedDraftsRef.current.set(previousKey, {
        text: inputValue,
        images: attachedImages,
      });
      restoredFailedDraftRef.current = false;
      setInputValue('');
    }

    const failedDraft = failedDraftsRef.current.get(askTargetKey);
    // Text the learner typed elsewhere stays in the composer; the failed draft
    // waits for a later visit instead of replacing it.
    if (failedDraft && (leavesFailedDraft || !inputValue.trim())) {
      failedDraftsRef.current.delete(askTargetKey);
      setInputValue(failedDraft.text);
      setAttachedImages(failedDraft.images);
      restoredFailedDraftRef.current = true;
      if (reportDraftRecovery) {
        try {
          void trackEvent(ASK_DRAFT_RESTORED_EVENT, {
            surface: mobileStyle ? 'learner_mobile' : 'learner_desktop',
          })?.catch(() => {});
        } catch {}
      }
    }
  }, [
    askTargetKey,
    attachedImages,
    inputValue,
    mobileStyle,
    reportDraftRecovery,
    setAttachedImages,
    trackEvent,
  ]);
  const sseRef = useRef<any>(null);
  const currentContentRef = useRef<string>('');
  const currentAnswerElementBidRef = useRef<string>('');
  const isStreamingRef = useRef(false);
  const pendingSubmissionMethodRef = useRef<AskSubmissionMethod>('button');
  const [isFullscreen, setIsFullscreen] = useState(false);
  const [showMobileDialog, setShowMobileDialog] = useState(hasDisplayMessages);
  const mobileContentRef = useRef<HTMLDivElement | null>(null);
  const inputWrapperRef = useRef<HTMLDivElement | null>(null);
  const isDesktopSlideAskBlock = Boolean(isSlideAskBlock) && !mobileStyle;
  const isLandscapeSlideMobileDialog =
    Boolean(isSlideAskBlock) && mobileStyle && forceDesktopSlidePanel;
  const expanded = readonlyHistory
    ? hasDisplayMessages
    : (isExpanded ?? (!mobileStyle && hasDisplayMessages));
  const expandedRef = useRef(expanded);
  const previousExpandedRef = useRef(expanded);
  useLiveReadinessAnalytics({
    enabled:
      isLive && !!liveVoice && expanded && !printMode && !readonlyHistory,
    previewMode: preview_mode,
    shifuBid: shifu_bid,
    outlineBid: outline_bid,
    anchorElementBid: element_bid,
    surface: liveTarget.surface,
    state:
      liveVoice?.anchorElementBid === element_bid && liveVoice.state !== 'ended'
        ? 'ready'
        : (liveVoice?.readiness ?? 'checking'),
  });
  useEffect(() => {
    if (isLive && expanded && !printMode && !readonlyHistory)
      liveRef.current?.prepare();
  }, [isLive, expanded, printMode, readonlyHistory, outline_bid, element_bid]);
  useEffect(() => {
    if (!isLive || !expanded) return;
    return () => {
      const controller = liveRef.current;
      if (controller?.anchorElementBid === element_bid && controller.open)
        controller.pause();
    };
  }, [element_bid, expanded, isLive]);
  const shouldForceSlideMobileDialog =
    Boolean(isSlideAskBlock) && mobileStyle && expanded;
  const shouldShowMobileDialog =
    showMobileDialog || shouldForceSlideMobileDialog;
  const showOutputInProgressToast = useCallback(() => {
    toast({
      title: t('module.chat.outputInProgress'),
    });
  }, [t]);
  const dismissAskInputFocus = useCallback(() => {
    if (!mobileStyle || typeof document === 'undefined') {
      return;
    }

    const focusable =
      inputWrapperRef.current?.querySelector<
        HTMLTextAreaElement | HTMLInputElement | HTMLElement
      >('textarea, input, [contenteditable="true"]') ?? null;
    const activeElement = document.activeElement as HTMLElement | null;
    const shouldBlurActiveElement =
      Boolean(activeElement) &&
      inputWrapperRef.current?.contains(activeElement);

    requestAnimationFrame(() => {
      if (shouldBlurActiveElement) {
        activeElement?.blur();
        return;
      }

      focusable?.blur();
    });
  }, [mobileStyle]);

  const finalizeStreamingMessage = useCallback(() => {
    isStreamingRef.current = false;
    setAskList(element_bid, prev => {
      const newList = [...prev];
      const lastIndex = newList.length - 1;
      if (lastIndex >= 0 && newList[lastIndex].type === BLOCK_TYPE.ANSWER) {
        newList[lastIndex] = {
          ...newList[lastIndex],
          isStreaming: false,
          shouldUseTypewriter: expandedRef.current
            ? newList[lastIndex].shouldUseTypewriter
            : false,
        };
      }
      return newList;
    });
  }, [element_bid, setAskList]);

  const updateStreamingAnswerMessage = useCallback(
    (incomingText: string) => {
      const prevText = currentContentRef.current || '';
      const delta = fixMarkdownStream(prevText, incomingText || '');
      const nextText = prevText + delta;
      currentContentRef.current = nextText;

      setAskList(element_bid, prev => {
        const newList = [...prev];
        const lastIndex = newList.length - 1;
        if (lastIndex >= 0 && newList[lastIndex].type === BLOCK_TYPE.ANSWER) {
          newList[lastIndex] = {
            ...newList[lastIndex],
            content: nextText,
            isStreaming: true,
            shouldUseTypewriter: newList[lastIndex].shouldUseTypewriter ?? true,
          };
        }
        return newList;
      });
    },
    [element_bid, setAskList],
  );

  const replaceStreamingAnswerMessage = useCallback(
    (incomingText: string, answerElementBid = '') => {
      const nextText = incomingText || '';
      currentContentRef.current = nextText;
      if (answerElementBid) {
        currentAnswerElementBidRef.current = answerElementBid;
      }

      setAskList(element_bid, prev => {
        const newList = [...prev];
        const lastIndex = newList.length - 1;
        if (lastIndex >= 0 && newList[lastIndex].type === BLOCK_TYPE.ANSWER) {
          newList[lastIndex] = {
            ...newList[lastIndex],
            content: nextText,
            isStreaming: true,
            element_bid: answerElementBid || newList[lastIndex].element_bid,
            shouldUseTypewriter: newList[lastIndex].shouldUseTypewriter ?? true,
          };
        }
        return newList;
      });
    },
    [element_bid, setAskList],
  );

  const submitReport = useCallback(
    async (body: string, submissionMethod: AskSubmissionMethod) => {
      if (!body.trim()) {
        toast({ title: t('module.auth.contentEmpty') });
        return;
      }
      if (isProductFeedbackTooLong(body)) {
        toast({
          title: t('module.feedback.feedbackTooLong', {
            maxLength: PRODUCT_FEEDBACK_MAX_LENGTH,
          }),
          'data-failure-category': 'input',
          variant: 'destructive',
        });
        return;
      }

      reportSubmissionRef.current = true;
      setIsSubmittingReport(true);
      try {
        void trackEvent('learner_report_submit_attempt', {
          submission_method: submissionMethod,
        });
      } catch {}

      let outcome: 'success' | 'failed' = 'failed';
      try {
        await apiService.submitFeedback(
          { feedback: body },
          { skipErrorToast: true },
        );
        outcome = 'success';
        setInputValue(current => (current === inputValue ? '' : current));
        toast({ title: t('module.auth.feedbackSubmitted') });
      } catch (error) {
        toast({
          title: t('module.chat.reportSubmitFailed'),
          'data-failure-category': requestFailureCategory(error),
          variant: 'destructive',
        });
      } finally {
        reportSubmissionRef.current = false;
        setIsSubmittingReport(false);
        try {
          void trackEvent('learner_report_submit_result', {
            submission_method: submissionMethod,
            outcome,
          });
        } catch {}
      }
    },
    [inputValue, t, trackEvent],
  );

  const handleSendCustomQuestion = useCallback(
    async (retry?: AskRetry) => {
      const submissionMethod =
        retry?.submissionMethod ?? pendingSubmissionMethodRef.current;
      pendingSubmissionMethodRef.current = 'button';
      if (reportSubmissionRef.current || askMode === 'disabled') return;
      if (!retry && reportBody !== null) {
        await submitReport(reportBody, submissionMethod);
        return;
      }

      const draft = retry?.draft ?? {
        text: inputValue,
        images: attachedImages,
      };
      const sendShifuBid = retry?.draft.shifu_bid ?? shifu_bid;
      const sendOutlineBid = retry?.draft.outline_bid ?? outline_bid;
      const sendElementBid = retry?.draft.element_bid ?? element_bid;
      const question = isLive
        ? draft.text.trim()
        : composeLearnerImages(draft.text.trim(), draft.images);
      if (!retry && imagesUploading) return;
      if (isLive) {
        if (!question || !liveVoice || liveSubmissionRef.current) return;
        if (question.length > 8000) {
          toast({
            'data-failure-category': 'input',
            variant: 'destructive',
            title: t('module.chat.liveVoiceTextTooLong'),
          });
          return;
        }
        liveSubmissionRef.current = true;
        setShowMobileDialog(true);
        try {
          const sent = await liveVoice.sendText(
            {
              anchorElementBid: element_bid,
              surface: preview_mode ? 'teacher_preview' : liveVoiceSurface,
            },
            question,
            submissionMethod,
          );
          if (sent) {
            setInputValue(current =>
              current.trim() === question ? '' : current,
            );
            dismissAskInputFocus();
          }
        } finally {
          liveSubmissionRef.current = false;
        }
        return;
      }
      if (creditInsufficientAudience === null) {
        return;
      }
      if (isStreamingRef.current) {
        showOutputInProgressToast();
        return;
      }

      if (!question) {
        return;
      }

      try {
        void trackEvent(ASK_SUBMIT_EVENT, {
          surface: mobileStyle ? 'learner_mobile' : 'learner_desktop',
          submission_method: submissionMethod,
        });
      } catch {}

      // Close any previous SSE connection
      sseRef.current?.close();
      setShowMobileDialog(true);

      // Append the new question as a user message at the end
      setAskList(sendElementBid, prev => [
        ...prev,
        {
          type: BLOCK_TYPE.ASK,
          content: question,
        },
      ]);

      // A new accepted send supersedes only this target's deferred draft.
      // If it fails, rollback can save the new question instead.
      if (!retry) {
        failedDraftsRef.current.delete(askTargetKey);
      }
      const submittedAtRevision = draftEditRevision.current;
      if (!retry) {
        setInputValue('');
        restoredFailedDraftRef.current = false;
        setAttachedImages([]);
        dismissAskInputFocus();
      }

      // Add an empty teacher reply placeholder to receive streaming content
      setAskList(sendElementBid, prev => [
        ...prev,
        {
          type: BLOCK_TYPE.ANSWER,
          content: '',
          isStreaming: true,
          element_bid: '',
          shouldUseTypewriter: true,
        },
      ]);

      // Reset the streaming content buffer
      currentContentRef.current = '';
      currentAnswerElementBidRef.current = '';
      isStreamingRef.current = true;

      let streamSettled = false;
      const rollbackFailedExchange = () => {
        if (streamSettled) {
          return;
        }

        streamSettled = true;
        isStreamingRef.current = false;
        setAskList(sendElementBid, prev => {
          const next = [...prev];
          if (next.at(-1)?.type === BLOCK_TYPE.ANSWER) {
            next.pop();
          }
          if (next.at(-1)?.type === BLOCK_TYPE.ASK) {
            next.pop();
          }
          return next;
        });
        if (!retry) {
          // A late failure must respect edits, including an intentional clear
          // or a draft typed on another slide before returning to this one.
          if (
            liveAskTargetKeyRef.current !== askTargetKey ||
            draftEditRevision.current !== submittedAtRevision
          ) {
            failedDraftsRef.current.set(askTargetKey, {
              text: draft.text,
              images: draft.images,
            });
            if (draftEditRevision.current !== submittedAtRevision) {
              setFailedQuestions(current => [
                ...current,
                {
                  ...draft,
                  shifu_bid,
                  outline_bid,
                  element_bid,
                },
              ]);
            }
            return;
          }
          setInputValue(draft.text);
          restoredFailedDraftRef.current = true;
          setAttachedImages(draft.images);
        }
      };
      const finishSuccessfulExchange = () => {
        if (streamSettled) {
          return;
        }

        streamSettled = true;
        finalizeStreamingMessage();
        if (retry) {
          failedDraftsRef.current.delete(askTargetKey);
          setFailedQuestions(current => current.filter(item => item !== draft));
        }
      };

      // Initiate the SSE request
      const source = getRunMessage(
        sendShifuBid,
        sendOutlineBid,
        preview_mode,
        {
          input: question,
          input_type: SSE_INPUT_TYPE.ASK,
          reload_generated_block_bid: sendElementBid,
          reload_element_bid: sendElementBid,
          listen: false,
        },
        creditInsufficientAudience,
        async response => {
          try {
            if (response.type === SSE_OUTPUT_TYPE.HEARTBEAT) {
              return;
            }

            if (response.type === SSE_OUTPUT_TYPE.ERROR) {
              // Backend rejected the ask (commonly the parallel-ask semaphore
              // was full, see runscript_v2._ask_sem_acquire). The ask is not
              // persisted, so a stale placeholder would survive a page reload
              // as a question without an answer. Roll back the local ASK +
              // ANSWER we appended before opening the SSE, preserve the draft
              // for retry, and surface the backend's localized reason via toast.
              rollbackFailedExchange();

              const backendMessage =
                typeof response.content === 'string' ? response.content : '';
              const businessCode =
                typeof response.code === 'number'
                  ? response.code
                  : typeof response.content?.code === 'number'
                    ? response.content.code
                    : undefined;
              if (isCreditInsufficientBusinessCode(businessCode)) {
                showCreditInsufficientToast({
                  audience: creditInsufficientAudience,
                  code: businessCode,
                });
              } else {
                const displayErrorToast = resolveAiServiceErrorToast({
                  message: backendMessage,
                  fallbackMessage: t('module.chat.outputInProgress'),
                  includeUnknown: true,
                });
                if (displayErrorToast.isAiServiceUnavailable) {
                  toastOnce({
                    'data-failure-category': 'unavailable',
                    dedupeKey: AI_SERVICE_ERROR_TOAST_KEY,
                    dedupeWindowMs: AI_SERVICE_ERROR_TOAST_DEDUPE_MS,
                    title: displayErrorToast.message,
                    variant: 'destructive',
                  });
                } else {
                  toast({
                    variant: 'destructive',
                    'data-failure-category': requestFailureCategory(
                      { code: businessCode },
                      backendMessage ? 'operation' : 'pending',
                    ),
                    title: displayErrorToast.message,
                  });
                }
              }

              sseRef.current?.close();
              return;
            }

            if (response.type === SSE_OUTPUT_TYPE.CONTENT) {
              updateStreamingAnswerMessage(response.content || '');
              return;
            }

            if (response.type === SSE_OUTPUT_TYPE.ELEMENT) {
              const elementRecord =
                response.content && typeof response.content === 'object'
                  ? response.content
                  : null;
              const elementType =
                typeof elementRecord?.element_type === 'string'
                  ? elementRecord.element_type
                  : '';

              if (elementType === BLOCK_TYPE.ANSWER) {
                const answerElementBid =
                  typeof elementRecord?.target_element_bid === 'string' &&
                  elementRecord.target_element_bid
                    ? elementRecord.target_element_bid
                    : typeof elementRecord?.element_bid === 'string'
                      ? elementRecord.element_bid
                      : '';
                const answerText =
                  typeof elementRecord?.content === 'string'
                    ? elementRecord.content
                    : '';

                replaceStreamingAnswerMessage(answerText, answerElementBid);
                return;
              }
            }

            if (response.type === SSE_OUTPUT_TYPE.BREAK) {
              return;
            }

            if (response.type === SSE_OUTPUT_TYPE.TEXT_END) {
              if (response.is_terminal !== true) {
                return;
              }

              finishSuccessfulExchange();
              sseRef.current?.close();
              return;
            }
          } catch {
            rollbackFailedExchange();
            sseRef.current?.close();
          }
        },
      );

      // A transport failure can leave a partial answer in the local store. Roll
      // the incomplete exchange back so it cannot be mistaken for printable
      // question content.
      source.addEventListener('error', () => {
        rollbackFailedExchange();
        source.close();
      });

      source.addEventListener('readystatechange', () => {
        // readyState: 0=CONNECTING, 1=OPEN, 2=CLOSED
        if (source.readyState === 1) {
          if (!streamSettled) {
            isStreamingRef.current = true;
          }
        } else if (source.readyState === 2) {
          rollbackFailedExchange();
        }
      });

      sseRef.current = source;
    },
    [
      askTargetKey,
      shifu_bid,
      outline_bid,
      preview_mode,
      creditInsufficientAudience,
      element_bid,
      inputValue,
      reportBody,
      submitReport,
      dismissAskInputFocus,
      showOutputInProgressToast,
      finalizeStreamingMessage,
      replaceStreamingAnswerMessage,
      setAskList,
      updateStreamingAnswerMessage,
      t,
      mobileStyle,
      trackEvent,
      askMode,
      isLive,
      liveVoice,
      liveVoiceSurface,
      attachedImages,
      setAttachedImages,
      imagesUploading,
    ],
  );
  const handleInputChange = useCallback(
    (e: React.ChangeEvent<HTMLTextAreaElement>) => {
      pendingSubmissionMethodRef.current = 'button';
      if (isLive) liveVoice?.stopMicrophone();
      draftEditRevision.current += 1;
      restoredFailedDraftRef.current = false;
      setInputValue(e.target.value);
    },
    [isLive, liveVoice],
  );
  const handleInputKeyDownCapture = useCallback(
    (event: React.KeyboardEvent<HTMLDivElement>) => {
      if (
        mobileStyle ||
        event.key !== 'Enter' ||
        event.shiftKey ||
        event.nativeEvent.isComposing ||
        event.keyCode === 229
      ) {
        return;
      }

      pendingSubmissionMethodRef.current = 'keyboard';
    },
    [mobileStyle],
  );

  // Decide which messages to display
  const messagesToShow = printMode
    ? displayList
    : expanded
      ? displayList
      : displayList.slice(0, 1);
  const hasAskAnswerMessages = messagesToShow.length > 0;
  const shouldRenderMobileDialog =
    !readonlyHistory &&
    mobileStyle &&
    shouldShowMobileDialog &&
    (hasAskAnswerMessages || shouldForceSlideMobileDialog);

  useLayoutEffect(() => {
    if (!isSubmittingReport) return;

    // MarkdownFlowInput exposes a whole-input disabled state only.
    const sendButton =
      inputWrapperRef.current?.querySelector('textarea + button');
    sendButton?.setAttribute('aria-disabled', 'true');
    return () => sendButton?.removeAttribute('aria-disabled');
  }, [expanded, isSubmittingReport, shouldRenderMobileDialog]);

  useEffect(() => {
    ensureLessonScope(outline_bid);
  }, [ensureLessonScope, outline_bid]);

  useEffect(() => {
    hydrateAskList(element_bid, askList);
  }, [askList, element_bid, hydrateAskList]);

  useEffect(() => {
    if (!expanded) {
      setIsFullscreen(false);
    }
  }, [expanded]);

  useEffect(() => {
    expandedRef.current = expanded;
  }, [expanded]);

  useEffect(() => {
    const previousExpanded = previousExpandedRef.current;
    previousExpandedRef.current = expanded;

    if (previousExpanded === expanded) {
      return;
    }

    // Expanding the sheet should not cancel an active answer typewriter session.
    if (expanded) {
      return;
    }

    setAskList(element_bid, prev => {
      let hasChanges = false;
      const nextList = prev.map(item => {
        if (
          item.type !== BLOCK_TYPE.ANSWER ||
          item.shouldUseTypewriter !== true ||
          item.isStreaming === true
        ) {
          return item;
        }

        hasChanges = true;
        return {
          ...item,
          shouldUseTypewriter: false,
        };
      });

      return hasChanges ? nextList : prev;
    });
  }, [element_bid, expanded, setAskList]);

  useEffect(() => {
    return () => {
      sseRef.current?.close();
    };
  }, []);

  useEffect(() => {
    if (hasDisplayMessages) {
      setShowMobileDialog(true);
    }
  }, [hasDisplayMessages]);

  useEffect(() => {
    if (!shouldRenderMobileDialog || !expanded) {
      return;
    }

    if (typeof document === 'undefined') {
      return;
    }

    const originalOverflow = document.body.style.overflow;
    document.body.style.overflow = 'hidden';

    return () => {
      document.body.style.overflow = originalOverflow;
    };
  }, [expanded, shouldRenderMobileDialog]);

  useEffect(() => {
    if (!mobileStyle || !shouldShowMobileDialog || !expanded) {
      return;
    }

    const container = mobileContentRef.current;
    if (!container) {
      return;
    }

    const syncScrollToBottom = () => {
      container.scrollTop = container.scrollHeight;
    };
    const rafId = requestAnimationFrame(syncScrollToBottom);
    const resizeObserver = new ResizeObserver(() => {
      requestAnimationFrame(syncScrollToBottom);
    });

    resizeObserver.observe(container);
    Array.from(container.children).forEach(child => {
      resizeObserver.observe(child);
    });

    return () => {
      resizeObserver.disconnect();
      cancelAnimationFrame(rafId);
    };
  }, [mobileStyle, shouldShowMobileDialog, expanded, messagesToShow]);

  useEffect(() => {
    if (!isDesktopSlideAskBlock || !expanded) {
      return;
    }

    const container = mobileContentRef.current;
    if (!container) {
      return;
    }

    const syncScrollToBottom = () => {
      container.scrollTop = container.scrollHeight;
    };
    const rafId = requestAnimationFrame(syncScrollToBottom);
    const resizeObserver = new ResizeObserver(() => {
      requestAnimationFrame(syncScrollToBottom);
    });

    resizeObserver.observe(container);
    Array.from(container.children).forEach(child => {
      resizeObserver.observe(child);
    });

    return () => {
      resizeObserver.disconnect();
      cancelAnimationFrame(rafId);
    };
  }, [expanded, isDesktopSlideAskBlock, messagesToShow]);

  const handleClose = useCallback(() => {
    if (isLive && liveRef.current?.anchorElementBid === element_bid)
      liveRef.current.pause();
    setIsFullscreen(false);
    // onClose?.();
    onToggleAskExpanded?.(element_bid);
  }, [onToggleAskExpanded, element_bid, isLive]);

  const handleToggleFullscreen = useCallback(() => {
    setIsFullscreen(prev => !prev);
  }, []);

  const focusAskInput = useCallback(() => {
    // Auto focus the Ask textarea so the cursor is ready after expanding
    // if (!inputWrapperRef.current) {
    //   return null;
    // }
    // const focusable = inputWrapperRef.current.querySelector<
    //   HTMLTextAreaElement | HTMLInputElement | HTMLElement
    // >('textarea, input, [contenteditable="true"]');
    // if (focusable && typeof focusable.focus === 'function') {
    //   return requestAnimationFrame(() => {
    //     focusable.focus({ preventScroll: true });
    //   });
    // }
    // return null;
  }, []);

  useEffect(() => {
    if (!expanded) {
      return;
    }
    const rafId = focusAskInput() ?? null;
    return () => {
      // Cancel RAF to avoid focusing after unmount or quick collapse
      if (rafId !== null) {
        cancelAnimationFrame(rafId);
      }
    };
  }, [expanded, focusAskInput]);

  const handleClickTitle = useCallback(
    (index: number) => {
      if (index !== 0 || expanded || !mobileStyle) {
        return;
      }
      onToggleAskExpanded?.(element_bid);
    },
    [onToggleAskExpanded, element_bid, expanded, mobileStyle],
  );

  const renderMessages = ({
    extraClass,
    messages = messagesToShow,
  }: {
    extraClass?: string;
    messages?: AskMessage[];
  } = {}) => {
    if (messages.length === 0) {
      return null;
    }

    return (
      <div
        className={cn(styles.messageList, extraClass)}
        style={
          !mobileStyle
            ? {
                marginBottom: expanded ? '12px' : '0',
              }
            : undefined
        }
      >
        {messages.map((message, index) => {
          const messageRenderKey = `${message.type}-${message.element_bid || index}`;
          const shouldEnableMessageTypewriter =
            !printMode &&
            !readonlyHistory &&
            message.type === BLOCK_TYPE.ANSWER &&
            message.shouldUseTypewriter === true;
          // if (message.type === BLOCK_TYPE.ANSWER) {
          //   console.log('message', message, shouldEnableMessageTypewriter);
          // }
          return (
            <div
              key={messageRenderKey}
              data-clickable={
                index === 0 && !expanded && mobileStyle ? 'true' : undefined
              }
              className={cn(styles.messageWrapper)}
              onClick={() => handleClickTitle(index)}
              style={{
                justifyContent:
                  message.type === BLOCK_TYPE.ASK ? 'flex-end' : 'flex-start',
              }}
            >
              {message.type === BLOCK_TYPE.ASK ? (
                <div
                  className={cn(
                    styles.userMessage,
                    (expanded || printMode) && styles.isExpanded,
                  )}
                >
                  {splitLearnerImages(message.content).text}
                  <LearnerImagePreview
                    images={splitLearnerImages(message.content).images}
                  />
                </div>
              ) : (
                <div
                  className={cn(
                    styles.assistantMessage,
                    styles.askIframeWrapper,
                  )}
                >
                  <ContentRender
                    locale={markdownFlowLocale}
                    lang=''
                    content={message.content}
                    customRenderBar={
                      message.isStreaming
                        ? () =>
                            message.content?.trim() ? (
                              <StreamingLoadingDotsBar />
                            ) : (
                              <LoadingBar />
                            )
                        : () => null
                    }
                    onSend={() => {}}
                    userInput={''}
                    interactionDefaultValueOptions={
                      lessonFeedbackInteractionDefaultValueOptions
                    }
                    enableTypewriter={shouldEnableMessageTypewriter}
                    typingSpeed={CHAT_TYPEWRITER_SPEED_MS}
                    typewriterPacing='content-aware'
                    readonly={true}
                  />
                </div>
              )}
            </div>
          );
        })}
      </div>
    );
  };

  const renderInput = (extraClass?: string) => {
    if (readonlyHistory || printMode || !expanded || askMode === 'disabled') {
      return null;
    }

    return (
      <div
        className={cn(extraClass)}
        ref={inputWrapperRef}
        onKeyDownCapture={isLive ? undefined : handleInputKeyDownCapture}
      >
        <div
          dir={isRtlLocale(hostLanguage) ? 'rtl' : 'ltr'}
          aria-busy={isSubmittingReport || undefined}
          className={styles.composer}
        >
          {isLive && liveVoice ? (
            <LiveVoiceAskInput
              controller={liveVoice}
              target={liveTarget}
              value={inputValue}
              onChange={handleInputChange}
              onSend={method => {
                pendingSubmissionMethodRef.current = method;
                void handleSendCustomQuestion();
              }}
              mobile={mobileStyle}
            />
          ) : (
            <MarkdownFlowInput
              showImageInput={!isLive}
              imageInput={
                !isLive
                  ? {
                      ...imageInput,
                      disabled: isStreamingRef.current || reportBody !== null,
                      // A picker or handler from an earlier render can outlive
                      // the enabled controls. Check again at the time of use.
                      onSelect: files => {
                        if (!isStreamingRef.current && reportBody === null)
                          imageInput.onSelect?.(files);
                      },
                      onRemove: index => {
                        if (!isStreamingRef.current && reportBody === null)
                          imageInput.onRemove?.(index);
                      },
                    }
                  : undefined
              }
              disabled={isLive}
              locale={markdownFlowLocale}
              lang=''
              placeholder={t('module.chat.liveVoicePlaceholder')}
              title={t('module.chat.askContent')}
              sendButtonLabel={
                isSubmittingReport
                  ? t('module.auth.sending')
                  : reportBody !== null
                    ? t('module.chat.sendReport')
                    : undefined
              }
              value={inputValue}
              onChange={handleInputChange}
              onSend={() => void handleSendCustomQuestion()}
              sendShortcut={mobileStyle ? 'none' : 'enter'}
              textareaClassName={
                reportBody !== null ? styles.feedbackInput : undefined
              }
              className={cn(
                styles.inputGroup,
                isStreamingRef.current && styles.isSending,
                isSubmittingReport && styles.reportPending,
              )}
            />
          )}
          {reportBody !== null && (
            <FeedbackCommandHighlight
              command={FEEDBACK_COMMAND}
              draft={inputValue}
              hint={feedbackHint}
              locale={markdownFlowLocale}
            />
          )}
        </div>
        {reportEnabled && (
          <span
            className='sr-only select-none'
            role='status'
          >
            {feedbackHint}
          </span>
        )}
        {!isLive && failedQuestion && (
          <div className='mt-2 flex min-w-0 items-center gap-2'>
            <div className='min-w-0 flex-1'>
              <div
                className='truncate text-sm'
                title={failedQuestion.text}
              >
                {failedQuestion.text}
              </div>
              <LearnerImagePreview images={failedQuestion.images} />
            </div>
            <Button
              type='button'
              size='sm'
              variant='outline'
              disabled={isStreamingRef.current || isSubmittingReport}
              onClick={event =>
                void handleSendCustomQuestion({
                  draft: failedQuestion,
                  submissionMethod: event.detail === 0 ? 'keyboard' : 'button',
                })
              }
            >
              {t('module.chat.retryAsk')}
            </Button>
          </div>
        )}
        {isLive && liveVoice ? (
          <LiveVoiceAskControls
            controller={liveVoice}
            target={liveTarget}
          />
        ) : null}
      </div>
    );
  };

  if (!printMode && shouldRenderMobileDialog) {
    return (
      <div className={cn(styles.askBlock, className, styles.mobile)}>
        {!expanded && renderMessages()}
        {(expanded || hasStreamingAnswerTypewriterMessage) && (
          <>
            <div
              className={styles.mobileOverlay}
              data-clickable='true'
              onClick={handleClose}
              style={expanded ? undefined : { display: 'none' }}
            />
            <div
              className={cn(
                styles.mobilePanel,
                isLandscapeSlideMobileDialog && styles.mobilePanelLandscape,
                isFullscreen ? styles.mobilePanelFullscreen : '',
              )}
              style={expanded ? undefined : { display: 'none' }}
            >
              <div className={styles.mobileHeader}>
                <div className={styles.mobileTitle}>
                  {courseAvatar && (
                    <Avatar className='w-7 h-7 mr-2'>
                      <AvatarImage src={courseAvatar} />
                    </Avatar>
                  )}
                  <span>{t('module.chat.ask')}</span>
                </div>
                <div className={styles.mobileActions}>
                  <button
                    type='button'
                    className={styles.mobileActionButton}
                    onClick={handleToggleFullscreen}
                    aria-label={
                      isFullscreen
                        ? t('common.core.collapse')
                        : t('common.core.expand')
                    }
                  >
                    {isFullscreen ? (
                      <Minimize2 size={18} />
                    ) : (
                      <Maximize2 size={18} />
                    )}
                  </button>
                  <button
                    type='button'
                    className={styles.mobileActionButton}
                    onClick={handleClose}
                    aria-label={t('common.core.close')}
                  >
                    <X size={18} />
                  </button>
                </div>
              </div>
              <div
                className={cn(
                  styles.mobileContent,
                  !hasAskAnswerMessages && styles.mobileContentHidden,
                )}
                ref={mobileContentRef}
              >
                {renderMessages({
                  extraClass: styles.mobileMessageList,
                  messages: displayList,
                })}
              </div>
              {renderInput(styles.mobileInput)}
            </div>
          </>
        )}
      </div>
    );
  }

  if (
    !printMode &&
    (isDesktopSlideAskBlock || forceDesktopSlidePanel) &&
    (expanded || hasStreamingAnswerTypewriterMessage)
  ) {
    return (
      <div
        className={cn(
          styles.askBlock,
          className,
          styles.desktopSlidePanel,
          !hasAskAnswerMessages && styles.desktopSlidePanelEmpty,
        )}
        style={expanded ? undefined : { display: 'none' }}
      >
        <div className={styles.desktopSlideHeader}>
          <div className={styles.desktopSlideTitle}>{t('module.chat.ask')}</div>
          <button
            type='button'
            className={styles.desktopSlideActionButton}
            onClick={handleClose}
            aria-label={t('common.core.close')}
          >
            <X size={18} />
          </button>
        </div>
        <div
          className={cn(
            styles.desktopSlideContent,
            !hasAskAnswerMessages && styles.desktopSlideContentHidden,
          )}
          ref={mobileContentRef}
        >
          {renderMessages({
            extraClass: styles.desktopSlideMessageList,
            messages: displayList,
          })}
        </div>
        {renderInput(styles.desktopSlideInput)}
      </div>
    );
  }

  return (
    <div
      className={cn(
        styles.askBlock,
        className,
        mobileStyle ? styles.mobile : '',
      )}
      style={
        isSlideAskBlock
          ? undefined
          : {
              marginTop: expanded || messagesToShow.length > 0 ? '8px' : '0',
              padding: expanded || messagesToShow.length > 0 ? '16px' : '0',
            }
      }
    >
      {renderMessages()}
      {renderInput()}
    </div>
  );
}
