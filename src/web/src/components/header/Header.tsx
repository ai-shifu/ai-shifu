'use client';
import React, { useEffect, useMemo, useState } from 'react';
import { Button } from '@/components/ui/Button';
import Link from 'next/link';

import { useShifu } from '@/store';
import Loading from '../loading';
import { useAlert } from '@/components/ui/AlertProvider';
import api from '@/api';
import { ErrorWithCode } from '@/lib/request';
import {
  BookOpen,
  ChevronDown,
  ChevronLeft,
  CircleAlert,
  CircleHelp,
  Copy,
  Headphones,
  History,
  Presentation,
} from 'lucide-react';
import type { LucideIcon } from 'lucide-react';
import Preivew from '@/components/preview';
import ShifuSetting from '@/components/shifu-setting';
import { useTranslation } from 'react-i18next';
import s from './Header.module.scss';
import { useTracking } from '@/hooks/use-tracking';
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from '@/components/ui/DropdownMenu';
import {
  Tooltip,
  TooltipContent,
  TooltipProvider,
  TooltipTrigger,
} from '@/components/ui/Tooltip';
import { useToast } from '@/hooks/use-toast';
import type { LearningMode } from '@/types/store';
import { cn } from '@/lib/utils';
import {
  buildCourseLearningUrl,
  buildLearningModeUrl,
  buildParameterlessCourseUrl,
  isPublishLearningModeAvailable,
  PUBLISH_LEARNING_MODES,
} from './publish-learning-mode';
import { buildOnboardingTargetProps } from '@/lib/onboarding-targets';
import {
  formatLessonRelativeTime,
  parseLessonHistoryDate,
} from '@/lib/lesson-history-time';
import { CourseShareMenu } from '@/components/course-share';
import { normalizeCourseShareUrl } from '@/lib/course-share';
import { useCourseDraftConfirmation } from '@/components/shifu-edit/use-course-draft-confirmation';

const publishModeIcons: Record<LearningMode, LucideIcon> = {
  read: BookOpen,
  listen: Headphones,
  classroom: Presentation,
};

const historyRowClassName =
  'inline-flex items-center text-sm font-normal leading-5';
const historyIconClassName = 'mr-2 h-4 w-4 shrink-0';

const writeClipboardText = async (text: string) => {
  if (navigator.clipboard?.writeText) {
    await navigator.clipboard.writeText(text);
    return;
  }

  const textArea = document.createElement('textarea');
  textArea.value = text;
  textArea.style.position = 'fixed';
  textArea.style.left = '-9999px';
  textArea.style.top = '0';
  document.body.appendChild(textArea);
  textArea.focus();
  textArea.select();

  try {
    const copied = document.execCommand('copy');
    if (!copied) {
      throw new Error('Copy command failed');
    }
  } finally {
    document.body.removeChild(textArea);
  }
};

type HeaderProps = {
  backHomeTargetId?: string;
  settingsTriggerTargetId?: string;
  settingsOpenSignal?: string;
  settingsShouldStayOpen?: boolean;
  previewTargetId?: string;
  publishTargetId?: string;
  lessonHistoryUrl?: string | null;
  lessonHistoryUpdatedAt?: Date | string | null;
  onLessonHistoryClick?: () => void;
};

const Header = ({
  backHomeTargetId,
  settingsTriggerTargetId,
  settingsOpenSignal,
  settingsShouldStayOpen,
  previewTargetId,
  publishTargetId,
  lessonHistoryUrl,
  lessonHistoryUpdatedAt,
  onLessonHistoryClick,
}: HeaderProps) => {
  const { t } = useTranslation();
  const alert = useAlert();
  const [publishing, setPublishing] = useState(false);
  const draftConfirmation = useCourseDraftConfirmation('publish');
  const [relativeTimeNow, setRelativeTimeNow] = useState(() => Date.now());
  const { toast } = useToast();
  const { trackEvent } = useTracking();
  const { isSaving, currentShifu, error, actions } = useShifu();
  // Only allow publish when backend grants explicit publish permission.
  const canPublish =
    Boolean(currentShifu?.bid) && currentShifu?.canPublish === true;
  const onShifuSave = async () => {
    if (currentShifu) {
      await actions.loadShifu(currentShifu.bid, { silent: true });
    }
  };
  useEffect(() => {
    const timer = window.setInterval(() => {
      setRelativeTimeNow(Date.now());
    }, 30_000);
    return () => {
      window.clearInterval(timer);
    };
  }, []);

  const lessonHistoryDate = useMemo(() => {
    return parseLessonHistoryDate(lessonHistoryUpdatedAt);
  }, [lessonHistoryUpdatedAt]);
  const lessonHistoryLabel = useMemo(() => {
    if (!lessonHistoryDate) {
      return '';
    }
    return formatLessonRelativeTime(
      lessonHistoryDate,
      {
        justNow: t('component.header.justNow'),
        minutesAgo: count => t('component.header.minutesAgo', { count }),
        hoursAgo: count => t('component.header.hoursAgo', { count }),
        daysAgo: count => t('component.header.daysAgo', { count }),
      },
      new Date(relativeTimeNow),
    );
  }, [lessonHistoryDate, relativeTimeNow, t]);
  const lastModifiedLabel = t('component.header.lastLessonModified');
  const lessonHistoryText = lessonHistoryLabel
    ? t('component.header.lastLessonModifiedWithRelativeTime', {
        relativeTime: lessonHistoryLabel,
      })
    : lastModifiedLabel;
  const historyTooltip = t('module.shifu.history.title');
  const hasLessonHistory = !error && Boolean(lessonHistoryUrl);
  const getCourseUrl = () =>
    buildCourseLearningUrl(currentShifu?.bid || '', currentShifu?.url);
  const getCourseShareUrl = () => {
    const shifuBid = currentShifu?.bid;
    if (!shifuBid || typeof window === 'undefined') {
      return null;
    }

    const origin = window.location.origin;
    return (
      normalizeCourseShareUrl(currentShifu.url, origin) ||
      normalizeCourseShareUrl(`/c/${encodeURIComponent(shifuBid)}`, origin)
    );
  };
  const getLearningModeUrl = (mode: LearningMode) =>
    buildLearningModeUrl(getCourseUrl(), mode);
  const isLearningModeAvailable = (mode: LearningMode) =>
    isPublishLearningModeAvailable({
      mode,
      ttsEnabled: currentShifu?.tts_enabled,
    });
  const getPublishModeUnavailableLabel = (mode: LearningMode) => {
    if (!isLearningModeAvailable(mode) && mode === 'listen') {
      return t('component.header.listenModeRequiresTts');
    }

    return null;
  };
  const getPublishModeLabel = (mode: LearningMode) => {
    if (mode === 'classroom') {
      return t('component.header.publishAndOpenClassroomMode');
    }
    if (mode === 'listen') {
      return t('component.header.publishAndOpenListenMode');
    }
    return t('component.header.publishAndOpenReadMode');
  };
  const getCopyModeLabel = (mode: LearningMode) => {
    if (mode === 'classroom') {
      return t('component.header.copyClassroomModeLink');
    }
    if (mode === 'listen') {
      return t('component.header.copyListenModeLink');
    }
    return t('component.header.copyReadModeLink');
  };
  const copyLearningModeUrl = async (mode: LearningMode) => {
    if (!isLearningModeAvailable(mode)) {
      return;
    }

    const url = getLearningModeUrl(mode);
    if (!url) {
      toast({
        title: t('component.header.copyLinkFailed'),
        variant: 'destructive',
      });
      return;
    }

    try {
      await writeClipboardText(url);
      trackEvent('creator_publish_link_copy', {
        shifu_bid: currentShifu?.bid || '',
        learning_mode: mode,
      });
      toast({ title: t('component.header.copyLinkSuccess') });
    } catch {
      toast({
        title: t('component.header.copyLinkFailed'),
        variant: 'destructive',
      });
    }
  };
  const copyPublishedUrl = async (
    publishedUrl: string,
    mode?: LearningMode,
  ) => {
    if (!publishedUrl) {
      toast({
        title: t('component.header.copyLinkFailed'),
        variant: 'destructive',
      });
      return;
    }

    try {
      await writeClipboardText(publishedUrl);
      trackEvent('creator_publish_link_copy', {
        shifu_bid: currentShifu?.bid || '',
        learning_mode: mode || '',
      });
      toast({ title: t('component.header.copyLinkSuccess') });
    } catch {
      toast({
        title: t('component.header.copyLinkFailed'),
        variant: 'destructive',
      });
    }
  };
  const showPublishSuccessAlert = (
    publishedUrl: string,
    mode?: LearningMode,
  ) => {
    const shareUrl = buildParameterlessCourseUrl(publishedUrl);
    alert.showAlert({
      title: t('component.header.publishSuccess'),
      confirmText: t('component.header.publishSuccessDone'),
      showConfirm: false,
      descriptionAsChild: true,
      description: (
        <div className='space-y-4 text-left'>
          <div className='space-y-1'>
            <div className='flex items-center gap-1.5 font-medium text-foreground'>
              <span>{t('component.header.publishSuccessDescription')}</span>
              <TooltipProvider delayDuration={200}>
                <Tooltip>
                  <TooltipTrigger asChild>
                    <button
                      type='button'
                      aria-label={t('component.header.publishSuccessDraftHelp')}
                      className='inline-flex h-4 w-4 items-center justify-center rounded-full text-muted-foreground outline-none transition-colors hover:text-foreground focus-visible:ring-2 focus-visible:ring-blue-300'
                    >
                      <CircleHelp className='h-3.5 w-3.5' />
                    </button>
                  </TooltipTrigger>
                  <TooltipContent className='z-[112] max-w-xs text-left leading-5'>
                    {t('component.header.publishSuccessDraftHelp')}
                  </TooltipContent>
                </Tooltip>
              </TooltipProvider>
            </div>
            <p>{t('component.header.publishSuccessAudienceDescription')}</p>
          </div>
          {shareUrl ? (
            <div className='space-y-1.5'>
              <div className='text-xs font-medium text-foreground'>
                {t('component.header.learningLink')}
              </div>
              <div className='flex items-center gap-2 rounded-md border border-blue-100 bg-blue-50 px-3 py-2'>
                <a
                  href={shareUrl}
                  target='_blank'
                  rel='noopener noreferrer'
                  className='min-w-0 flex-1 break-all text-sm font-medium text-blue-600 hover:underline'
                >
                  {shareUrl}
                </a>
                <button
                  type='button'
                  aria-label={t('component.header.copyLearningLink')}
                  className='flex h-7 w-7 shrink-0 items-center justify-center rounded-md text-blue-600 transition-colors hover:bg-blue-100 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-blue-300'
                  onClick={() => {
                    void copyPublishedUrl(shareUrl, mode);
                  }}
                >
                  <Copy className='h-4 w-4' />
                </button>
              </div>
            </div>
          ) : null}
        </div>
      ),
    });
  };
  const openLearningModeUrl = (
    courseUrl: string,
    mode: LearningMode,
    pendingWindow?: Window | null,
  ) => {
    const targetUrl = buildLearningModeUrl(courseUrl, mode);
    if (!targetUrl) {
      pendingWindow?.close();
      return false;
    }

    if (pendingWindow && !pendingWindow.closed) {
      pendingWindow.opener = null;
      pendingWindow.location.href = targetUrl;
      return true;
    }

    return Boolean(window.open(targetUrl, '_blank', 'noopener,noreferrer'));
  };
  const publish = async (mode?: LearningMode) => {
    if (
      !canPublish ||
      publishing ||
      !currentShifu?.bid ||
      (mode && !isLearningModeAvailable(mode))
    ) {
      return;
    }
    trackEvent('creator_publish_attempt', {
      shifu_bid: currentShifu.bid,
      learning_mode: mode || 'default',
    });
    const openSelectedModeWindow = () =>
      mode ? window.open('about:blank', '_blank') : null;
    let pendingWindow = openSelectedModeWindow();
    const closePendingWindow = () => {
      pendingWindow?.close();
      pendingWindow = null;
    };
    setPublishing(true);
    let failureStage: 'save' | 'publish' = 'save';
    try {
      const ready = await draftConfirmation.prepare(actions.saveMdflow, {
        onConfirmation: closePendingWindow,
        onConfirm: () => {
          pendingWindow = openSelectedModeWindow();
        },
      });
      if (!ready) {
        closePendingWindow();
        trackEvent('creator_publish_result', {
          shifu_bid: currentShifu.bid,
          learning_mode: mode || 'default',
          outcome: 'cancelled',
        });
        return;
      }
      failureStage = 'publish';
      const result = await api.publishShifu({
        shifu_bid: currentShifu?.bid || '',
      });
      trackEvent('creator_publish_result', {
        shifu_bid: currentShifu.bid,
        learning_mode: mode || 'default',
        outcome: 'success',
      });
      if (mode) {
        if (openLearningModeUrl(result, mode, pendingWindow)) {
          return;
        }

        showPublishSuccessAlert(result, mode);
        return;
      }

      showPublishSuccessAlert(result);
    } catch (error) {
      closePendingWindow();
      trackEvent('creator_publish_result', {
        shifu_bid: currentShifu.bid,
        learning_mode: mode || 'default',
        outcome: 'failed',
        failure_stage: failureStage,
      });
      // API errors already surface their specific message through the unified
      // request-layer toast; re-toasting a generic title here would replace it
      // (TOAST_LIMIT is 1). Only unexpected non-API errors need a fallback.
      if (!(error instanceof ErrorWithCode)) {
        toast({
          title: t('common.core.actionFailed'),
          variant: 'destructive',
        });
      }
    } finally {
      setPublishing(false);
    }
  };
  return (
    <div className='flex items-center w-full h-16 overflow-x-auto px-4 py-[11px] bg-white border-b border-gray-200'>
      {draftConfirmation.confirmation}
      <div className='flex items-center space-x-4'>
        <Link
          href={'/admin'}
          aria-label={t('common.core.courseManagement')}
          className='inline-flex shrink-0 items-center justify-center max-lg:min-h-11 max-md:col-start-1 max-md:row-start-1 max-md:me-0.5 max-md:[&_svg]:size-5'
          {...(backHomeTargetId
            ? buildOnboardingTargetProps(backHomeTargetId)
            : {})}
        >
          <ChevronLeft size={24} />
        </Link>

        <div className='flex min-w-0 items-center max-md:contents'>
          {currentShifu?.avatar ? (
            <div className='bg-blue-100 flex items-center justify-center h-10 w-10 shrink-0 rounded-md p-1 mr-2 overflow-hidden max-md:col-start-2 max-md:row-start-1 max-md:size-5 max-md:me-1'>
              <img
                src={currentShifu?.avatar}
                alt={t('component.header.profileImageAlt')}
                className='rounded'
              />
            </div>
          ) : null}

          <div className='flex min-w-0 flex-col max-md:contents'>
            <div className='flex items-center max-md:col-start-3 max-md:row-start-1 max-md:min-w-0'>
              <span
                className='min-w-0 [overflow-wrap:anywhere] text-black text-base not-italic font-semibold leading-7 max-md:truncate'
                title={currentShifu?.name}
              >
                {currentShifu?.name}
              </span>
              {currentShifu?.readonly && (
                <span className={s.readonly}>
                  {t('component.header.readonly')}
                </span>
              )}
              {currentShifu?.archived && (
                <span className={s.archived}>{t('common.core.archived')}</span>
              )}
              <div className='ml-2 shrink-0 max-md:ms-0 max-md:[&_button]:w-7'>
                <ShifuSetting
                  shifuId={currentShifu?.bid || ''}
                  onSave={onShifuSave}
                  triggerTargetId={settingsTriggerTargetId}
                  openSignal={settingsOpenSignal}
                  shouldStayOpen={settingsShouldStayOpen}
                />
              </div>
            </div>

            <div className='flex items-center max-md:col-start-3 max-md:col-end-5 max-md:row-start-2 max-md:empty:hidden'>
              {isSaving && (
                <div className={historyRowClassName}>
                  <Loading className={historyIconClassName} />
                  {hasLessonHistory && (
                    <span className='invisible'>{lessonHistoryText}</span>
                  )}
                </div>
              )}
              {error && (
                <span className='flex flex-row items-center text-red-500'>
                  <CircleAlert
                    size={16}
                    className='mr-2'
                  />{' '}
                  {error}
                </span>
              )}
              {hasLessonHistory && !isSaving ? (
                <TooltipProvider delayDuration={200}>
                  <Tooltip>
                    <TooltipTrigger asChild>
                      <Link
                        href={lessonHistoryUrl || '#'}
                        onClick={onLessonHistoryClick}
                        className={cn(
                          historyRowClassName,
                          'text-[rgba(0,0,0,0.45)] transition-colors hover:text-foreground',
                        )}
                        aria-label={historyTooltip}
                      >
                        <History className={historyIconClassName} />
                        <span className='underline decoration-dashed decoration-1 underline-offset-[3px]'>
                          {lessonHistoryText}
                        </span>
                      </Link>
                    </TooltipTrigger>
                    <TooltipContent>{historyTooltip}</TooltipContent>
                  </Tooltip>
                </TooltipProvider>
              ) : null}
            </div>
          </div>
        </div>
      </div>
      <div
        className={cn(
          s.actions,
          'ms-auto flex max-w-full flex-wrap items-center justify-end whitespace-nowrap max-lg:[&_button]:min-h-11 max-md:col-start-4 max-md:row-start-1',
        )}
      >
        <Preivew targetId={previewTargetId} />
        {currentShifu?.bid ? (
          <CourseShareMenu
            key={currentShifu.bid}
            courseTitle={currentShifu.name || ''}
            courseDescription={currentShifu.description}
            courseTeacherAvatar={currentShifu.avatar}
            shifuBid={currentShifu.bid}
            resolveShareUrl={getCourseShareUrl}
            surface='teacher_header'
            showLabel
            variant='ghost'
            size='sm'
            className='ml-2 h-8 px-2 text-xs font-normal max-md:ms-0'
          />
        ) : null}
        <div className='flex items-center justify-center h-9 rounded-lg cursor-pointer shifu-setting-icon-container ml-2'>
          <DropdownMenu>
            <div className='flex items-center'>
              <Button
                size='sm'
                className='rounded-r-none'
                disabled={!canPublish || publishing}
                {...(publishTargetId && canPublish
                  ? buildOnboardingTargetProps(publishTargetId)
                  : {})}
                onClick={() => {
                  void publish();
                }}
              >
                {publishing && <Loading className='h-4 w-4 mr-1' />}
                <span className='title text-white'>
                  {t('component.header.publish')}
                </span>
              </Button>
              <DropdownMenuTrigger asChild>
                <Button
                  size='sm'
                  className='rounded-l-none border-l border-white/25 px-2'
                  disabled={!canPublish || publishing}
                  aria-label={t('component.header.publishMenuLabel')}
                >
                  <ChevronDown className='h-4 w-4' />
                </Button>
              </DropdownMenuTrigger>
            </div>
            <DropdownMenuContent
              align='end'
              className='w-64 rounded-lg p-1'
            >
              <TooltipProvider delayDuration={200}>
                {PUBLISH_LEARNING_MODES.map(mode => {
                  const ModeIcon = publishModeIcons[mode];
                  const unavailableLabel = getPublishModeUnavailableLabel(mode);
                  const modeDisabled =
                    !canPublish || publishing || Boolean(unavailableLabel);
                  const copyButton = (
                    <button
                      type='button'
                      aria-label={getCopyModeLabel(mode)}
                      className={cn(
                        'mr-1 flex h-7 w-7 shrink-0 items-center justify-center rounded-md text-muted-foreground/60 opacity-50 transition-all hover:bg-background hover:text-foreground hover:opacity-100 focus-visible:opacity-100 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary/30 group-hover:opacity-100 group-focus-within:opacity-100',
                        modeDisabled
                          ? 'cursor-not-allowed opacity-30 hover:bg-transparent hover:text-muted-foreground/60 group-hover:opacity-30'
                          : '',
                      )}
                      disabled={modeDisabled}
                      onClick={event => {
                        event.preventDefault();
                        event.stopPropagation();
                        void copyLearningModeUrl(mode);
                      }}
                    >
                      <Copy className='h-3.5 w-3.5' />
                    </button>
                  );
                  const rowContent = (
                    <div
                      className={cn(
                        'group flex items-center rounded-md transition-colors',
                        unavailableLabel
                          ? 'cursor-not-allowed opacity-50'
                          : 'hover:bg-accent focus-within:bg-accent',
                      )}
                    >
                      <DropdownMenuItem
                        asChild
                        disabled={modeDisabled}
                        className={cn(
                          'min-w-0 flex-1 bg-transparent px-3 py-2 text-sm focus:bg-transparent',
                          modeDisabled
                            ? 'cursor-not-allowed'
                            : 'cursor-pointer',
                        )}
                        onSelect={() => {
                          void publish(mode);
                        }}
                      >
                        <button
                          type='button'
                          disabled={modeDisabled}
                          className='flex min-w-0 items-center gap-2.5 text-left'
                        >
                          <ModeIcon className='h-4 w-4 shrink-0 text-muted-foreground/70' />
                          <span className='truncate'>
                            {getPublishModeLabel(mode)}
                          </span>
                        </button>
                      </DropdownMenuItem>
                      {unavailableLabel ? (
                        copyButton
                      ) : (
                        <Tooltip>
                          <TooltipTrigger asChild>{copyButton}</TooltipTrigger>
                          <TooltipContent
                            side='left'
                            className='z-[113]'
                          >
                            {getCopyModeLabel(mode)}
                          </TooltipContent>
                        </Tooltip>
                      )}
                    </div>
                  );

                  if (unavailableLabel) {
                    return (
                      <Tooltip key={mode}>
                        <TooltipTrigger asChild>{rowContent}</TooltipTrigger>
                        <TooltipContent
                          side='left'
                          className='z-[113]'
                        >
                          {unavailableLabel}
                        </TooltipContent>
                      </Tooltip>
                    );
                  }

                  return (
                    <React.Fragment key={mode}>{rowContent}</React.Fragment>
                  );
                })}
              </TooltipProvider>
            </DropdownMenuContent>
          </DropdownMenu>
        </div>
      </div>
    </div>
  );
};

export default Header;
