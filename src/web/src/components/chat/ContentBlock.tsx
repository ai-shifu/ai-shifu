import { memo, useCallback, useLayoutEffect, useRef } from 'react';
import { useLongPress } from 'react-use';
import { ContentRender } from 'markdown-flow-ui/renderer';
import { useTranslation } from 'react-i18next';
import { lessonFeedbackInteractionDefaultValueOptions } from '@/lib/lesson-feedback-interaction-defaults';
import type { OnSendContentParams } from 'markdown-flow-ui/renderer';
import { cn } from '@/lib/utils';
import { ChatContentItemType, type ChatContentItem } from '@/types/chat-ui';
import { AudioPlayer } from '@/components/audio/AudioPlayer';
import { syncEmbeddedLessonVideoPlayback } from './embedded-lesson-video-playback';
import {
  getAudioTrackByPosition,
  hasAudioContentInTrack,
} from '@/lib/audio-utils';
import {
  extractCustomButtonAfterContentInnerHtml,
  hasCustomButtonAfterContent,
  stripCustomButtonAfterContent,
} from '@/lib/custom-button-after-content';
import { isLessonFeedbackInteractionContent } from '@/lib/lesson-feedback-interaction';
import {
  isPaySystemInteractionContent,
  isSystemInteractionContent,
  localizeSystemInteractionContent,
} from '@/lib/system-interaction';
import { CHAT_TYPEWRITER_SPEED_MS } from '@/constants/ui-constants';
import { resolveMarkdownFlowLocale } from '@/lib/markdown-flow-locale';
import { DictationInputAction } from '@/components/dictation/DictationInputAction';
import { useLearnerImages } from '@/hooks/use-learner-images';
import {
  serializeLearnerImageSubmission,
  splitInteractionImages,
} from '@/lib/learner-images';

interface ContentBlockProps {
  item: ChatContentItem;
  mobileStyle: boolean;
  blockBid: string;
  contentLanguage?: string;
  contentRenderKey?: string;
  onClickCustomButtonAfterContent?: (blockBid: string) => void;
  onSend: (content: OnSendContentParams, blockBid: string) => void;
  onPlaceholderAccepted?: () => void;
  onLongPress?: (event: any, item: ChatContentItem) => void;
  autoPlayAudio?: boolean;
  onAudioPlayStateChange?: (blockBid: string, isPlaying: boolean) => void;
  onAudioEnded?: (blockBid: string) => void;
  showAudioAction?: boolean;
  printMode?: boolean;
  learnerImagesEnabled?: boolean;
  answerCourseId?: string;
  answerLessonId?: string;
  previewMode?: boolean;
  onTypeFinished?: (blockBid: string, content: string) => void;
  enableStreamingTypewriter?: boolean;
  /** Learning Simulation pane is open. Omitted outside that pane. */
  playbackActive?: boolean;
}

const ContentBlock = memo(
  ({
    item,
    mobileStyle,
    blockBid,
    contentLanguage,
    contentRenderKey,
    onClickCustomButtonAfterContent,
    onSend,
    onPlaceholderAccepted,
    onLongPress,
    autoPlayAudio = false,
    onAudioPlayStateChange,
    onAudioEnded,
    showAudioAction = true,
    printMode = false,
    learnerImagesEnabled = false,
    answerCourseId,
    answerLessonId,
    previewMode = true,
    onTypeFinished,
    enableStreamingTypewriter = false,
    playbackActive,
  }: ContentBlockProps) => {
    const { t, i18n } = useTranslation();
    const hostLanguage = i18n.resolvedLanguage ?? i18n.language;
    const markdownFlowLocale = resolveMarkdownFlowLocale(hostLanguage);
    const handleClick = useCallback(() => {
      onClickCustomButtonAfterContent?.(blockBid);
    }, [blockBid, onClickCustomButtonAfterContent]);

    const handleLongPress = useCallback(
      (event: any) => {
        if (onLongPress && mobileStyle) {
          onLongPress(event, item);
        }
      },
      [onLongPress, mobileStyle, item],
    );

    const longPressEvent = useLongPress(handleLongPress, {
      isPreventDefault: false,
      delay: 600,
    });

    const savedInput = learnerImagesEnabled
      ? splitInteractionImages(item.user_input)
      : { text: item.user_input, images: [] };
    const { imageInput, images } = useLearnerImages(
      blockBid,
      'answer',
      previewMode,
      savedInput.images,
    );
    const imagesUploading = Boolean(imageInput.uploading);

    const primaryTrack = getAudioTrackByPosition(item.audioTracks ?? []);
    const hasAudioContent = Boolean(hasAudioContentInTrack(primaryTrack));
    const shouldShowAudioAction = Boolean(showAudioAction);
    const isLessonFeedbackInteraction =
      item.type === ChatContentItemType.INTERACTION &&
      isLessonFeedbackInteractionContent(item.content);
    const isPayInteraction =
      item.type === ChatContentItemType.INTERACTION &&
      isPaySystemInteractionContent(item.content);
    const usesCourseLanguage =
      item.type === ChatContentItemType.CONTENT ||
      (item.type === ChatContentItemType.INTERACTION &&
        !isSystemInteractionContent(item.content));
    const resolvedReadonly = printMode
      ? true
      : isPayInteraction
        ? false
        : item.readonly;
    const resolvedUserInput = isPayInteraction ? '' : savedInput.text;
    const editableAnswer =
      item.type === ChatContentItemType.INTERACTION &&
      !resolvedReadonly &&
      !isSystemInteractionContent(item.content);
    const _onSend = useCallback(
      (content: OnSendContentParams) => {
        if (imagesUploading) return;
        onSend(
          learnerImagesEnabled
            ? serializeLearnerImageSubmission(content)
            : content,
          blockBid,
        );
      },
      [onSend, blockBid, imagesUploading, learnerImagesEnabled],
    );
    const shouldEnableTypewriter =
      !printMode &&
      enableStreamingTypewriter &&
      item.shouldUseTypewriter === true &&
      item.element_type === 'text';
    const isRichContentElement =
      item.type === ChatContentItemType.CONTENT && item.element_type !== 'text';
    const localizedContent = localizeSystemInteractionContent(
      item.content || '',
      t,
    );
    const shouldRenderExternalCustomButton =
      isRichContentElement && hasCustomButtonAfterContent(localizedContent);
    const renderedContent =
      shouldEnableTypewriter || shouldRenderExternalCustomButton
        ? (stripCustomButtonAfterContent(localizedContent) ?? '')
        : localizedContent;
    const externalCustomButtonInnerHtml = shouldRenderExternalCustomButton
      ? extractCustomButtonAfterContentInnerHtml(localizedContent)
      : '';
    const handleTypeFinished = useCallback(() => {
      onTypeFinished?.(blockBid, renderedContent);
    }, [blockBid, onTypeFinished, renderedContent]);
    const mediaRootRef = useRef<HTMLDivElement>(null);
    useLayoutEffect(() => {
      if (playbackActive === undefined) return;
      const mediaRoot = mediaRootRef.current;
      if (!mediaRoot) return;
      syncEmbeddedLessonVideoPlayback(mediaRoot, playbackActive);
    });

    if (isLessonFeedbackInteraction) {
      return null;
    }

    return (
      <div
        ref={mediaRootRef}
        className={cn(
          'content-render-theme',
          mobileStyle ? 'mobile' : '',
          isPayInteraction && 'pay-system-interaction',
        )}
        {...(mobileStyle ? longPressEvent : {})}
      >
        <ContentRender
          key={contentRenderKey}
          locale={markdownFlowLocale}
          // MarkdownFlow falls back to the controls locale for nullish lang.
          // Empty lang keeps unknown authored text from claiming that language.
          lang={usesCourseLanguage ? (contentLanguage ?? '') : ''}
          enableTypewriter={shouldEnableTypewriter}
          typingSpeed={CHAT_TYPEWRITER_SPEED_MS}
          typewriterPacing='content-aware'
          content={renderedContent}
          onClickCustomButtonAfterContent={handleClick}
          customRenderBar={item.customRenderBar}
          userInput={resolvedUserInput}
          interactionDefaultValueOptions={
            lessonFeedbackInteractionDefaultValueOptions
          }
          showImageInput={learnerImagesEnabled && editableAnswer}
          renderInputActions={
            editableAnswer &&
            !isLessonFeedbackInteraction &&
            item.isDictationAnchor === true &&
            !item.user_input?.trim() &&
            answerCourseId &&
            answerLessonId &&
            blockBid
              ? input => (
                  <DictationInputAction
                    {...input}
                    mode='read'
                    target={{
                      shifuBid: answerCourseId,
                      outlineBid: answerLessonId,
                      elementBid: blockBid,
                      preview: previewMode,
                    }}
                    attachments={images}
                  />
                )
              : undefined
          }
          imageInput={
            learnerImagesEnabled &&
            item.type === ChatContentItemType.INTERACTION
              ? imageInput
              : undefined
          }
          readonly={resolvedReadonly}
          beforeSend={() => !imagesUploading}
          onSend={_onSend}
          onPlaceholderAccepted={
            resolvedReadonly ? undefined : onPlaceholderAccepted
          }
          onTypeFinished={handleTypeFinished}
        />
        {shouldRenderExternalCustomButton && externalCustomButtonInnerHtml ? (
          <button
            type='button'
            className='content-render-custom-button-after-content mt-3 inline-flex min-w-[58px] items-center justify-center px-3 leading-none [&_img]:inline-block [&_img]:shrink-0 [&_span]:leading-none [&_span]:whitespace-nowrap'
            onClick={handleClick}
          >
            <span
              className='content-render-custom-button-after-content-inner inline-flex items-center justify-center gap-1.5 whitespace-nowrap leading-none'
              dangerouslySetInnerHTML={{
                __html: externalCustomButtonInnerHtml,
              }}
            />
          </button>
        ) : null}
        {mobileStyle && hasAudioContent && shouldShowAudioAction ? (
          <div className='mt-2 flex justify-end'>
            <AudioPlayer
              audioUrl={primaryTrack?.audioUrl}
              streamingSegments={primaryTrack?.audioSegments}
              isStreaming={Boolean(primaryTrack?.isAudioStreaming)}
              autoPlay={autoPlayAudio}
              onPlayStateChange={
                onAudioPlayStateChange
                  ? isPlaying => onAudioPlayStateChange(blockBid, isPlaying)
                  : undefined
              }
              onEnded={onAudioEnded ? () => onAudioEnded(blockBid) : undefined}
              size={16}
            />
          </div>
        ) : null}
      </div>
    );
  },
  (prevProps, nextProps) => {
    const prevPrimaryTrack = getAudioTrackByPosition(
      prevProps.item.audioTracks ?? [],
    );
    const nextPrimaryTrack = getAudioTrackByPosition(
      nextProps.item.audioTracks ?? [],
    );
    return (
      prevProps.item.user_input === nextProps.item.user_input &&
      prevProps.item.readonly === nextProps.item.readonly &&
      prevProps.item.content === nextProps.item.content &&
      prevProps.contentLanguage === nextProps.contentLanguage &&
      prevProps.mobileStyle === nextProps.mobileStyle &&
      prevProps.blockBid === nextProps.blockBid &&
      prevProps.contentRenderKey === nextProps.contentRenderKey &&
      prevProps.item.isHistory === nextProps.item.isHistory &&
      prevProps.item.type === nextProps.item.type &&
      prevProps.item.element_type === nextProps.item.element_type &&
      Boolean(prevProps.item.shouldUseTypewriter) ===
        Boolean(nextProps.item.shouldUseTypewriter) &&
      prevProps.item.customRenderBar === nextProps.item.customRenderBar &&
      Boolean(prevProps.enableStreamingTypewriter) ===
        Boolean(nextProps.enableStreamingTypewriter) &&
      Boolean(prevProps.autoPlayAudio) === Boolean(nextProps.autoPlayAudio) &&
      Boolean(prevProps.showAudioAction) ===
        Boolean(nextProps.showAudioAction) &&
      Boolean(prevProps.printMode) === Boolean(nextProps.printMode) &&
      prevProps.playbackActive === nextProps.playbackActive &&
      prevProps.onSend === nextProps.onSend &&
      prevProps.learnerImagesEnabled === nextProps.learnerImagesEnabled &&
      prevProps.item.isDictationAnchor === nextProps.item.isDictationAnchor &&
      prevProps.answerCourseId === nextProps.answerCourseId &&
      prevProps.answerLessonId === nextProps.answerLessonId &&
      prevProps.previewMode === nextProps.previewMode &&
      prevProps.onPlaceholderAccepted === nextProps.onPlaceholderAccepted &&
      prevProps.onClickCustomButtonAfterContent ===
        nextProps.onClickCustomButtonAfterContent &&
      prevProps.onLongPress === nextProps.onLongPress &&
      prevProps.onAudioPlayStateChange === nextProps.onAudioPlayStateChange &&
      prevProps.onAudioEnded === nextProps.onAudioEnded &&
      prevProps.onTypeFinished === nextProps.onTypeFinished &&
      (prevPrimaryTrack?.audioUrl ?? '') ===
        (nextPrimaryTrack?.audioUrl ?? '') &&
      Boolean(prevPrimaryTrack?.isAudioStreaming) ===
        Boolean(nextPrimaryTrack?.isAudioStreaming) &&
      (prevPrimaryTrack?.audioSegments?.length ?? 0) ===
        (nextPrimaryTrack?.audioSegments?.length ?? 0)
    );
  },
);

ContentBlock.displayName = 'ContentBlock';

export default ContentBlock;
