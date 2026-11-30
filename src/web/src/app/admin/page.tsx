'use client';

import React, { useState, useRef, useEffect, useCallback } from 'react';
import { Plus } from 'lucide-react';
import api from '@/api';
import { Shifu } from '@/types/shifu';
import { Tabs, TabsList, TabsTrigger } from '@/components/ui/Tabs';
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from '@/components/ui/AlertDialog';
import { useToast } from '@/hooks/use-toast';
import { useRouter } from 'next/navigation';
import Loading from '@/components/loading';
import { useTranslation } from 'react-i18next';
import { ErrorWithCode } from '@/lib/request';
import ErrorDisplay from '@/components/ErrorDisplay';
import MobileUnsupportedDialog from '@/components/MobileUnsupportedDialog';
import ShifuPermissionDialog from '@/components/shifu-setting/ShifuPermissionDialog';
import ImportActivationDialog from '@/components/order/ImportActivationDialog';
import CreatorRedemptionCodeDialog from './orders/CreatorRedemptionCodeDialog';
import { useUserStore } from '@/store';
import { useTracking } from '@/hooks/use-tracking';
import { getCourseCreatorUrl } from '@/lib/url-utils';
import { copyText } from '@/lib/text-utils';
import { cn } from '@/lib/utils';
import { useCreatorOnboardingStatus } from '@/hooks/use-onboarding';
import {
  canManageArchive as canManageArchiveForShifu,
  canManageOwnerCourseAction,
} from '@/lib/shifu-permissions';
import { buildGuideCourseTargetId } from '@/lib/onboarding-targets';
import ShifuCard from './components/ShifuCard';
import {
  COURSE_CARD_CLASS,
  COURSE_CARD_STYLE,
} from './components/course-card-styles';
import CourseCreationChoiceDialog from './components/CourseCreationChoiceDialog';
import type { CreateShifuValues } from './components/CreateShifuForm';
import {
  buildAiCourseEntryAnalytics,
  buildAiSkillInstallCopyResultAnalytics,
  buildCourseCreationAttemptAnalytics,
  buildCourseCreationCancelAnalytics,
  buildCourseCreationResultAnalytics,
  COURSE_CREATION_EVENTS,
} from './course-creation-analytics';

const COURSE_SECTION_HEADING_CLASS =
  'text-2xl font-semibold leading-8 tracking-tight text-foreground';
const COURSE_GRID_CLASS =
  'grid grid-cols-1 gap-4 md:grid-cols-2 lg:grid-cols-3';
const COURSE_TABS_LIST_CLASS =
  'h-auto rounded-[var(--border-radius-rounded-lg,10px)] bg-[var(--base-muted,#F5F5F5)] p-[3px]';
const COURSE_TABS_TRIGGER_CLASS =
  'min-w-[100px] gap-[var(--spacing-2,8px)] rounded-[var(--border-radius-rounded-md,8px)] border-[length:var(--border-width-border,1px)] border-transparent px-[var(--spacing-2,8px)] py-[var(--spacing-1,4px)] text-[length:var(--text-sm-font-size,14px)] font-[var(--font-weight-medium,500)] leading-[var(--text-sm-line-height,20px)] text-[var(--base-foreground,#0A0A0A)] data-[state=active]:border-[var(--custom-dark-input,rgba(255,255,255,0.00))] data-[state=active]:bg-[var(--custom-background-dark-input-30,#FFF)] data-[state=active]:shadow-[var(--shadow-sm-1-offset-x,0)_var(--shadow-sm-1-offset-y,1px)_var(--shadow-sm-1-blur-radius,3px)_var(--shadow-sm-1-spread-radius,0)_var(--shadow-sm-1-color,rgba(0,0,0,0.10)),var(--shadow-sm-2-offset-x,0)_var(--shadow-sm-2-offset-y,1px)_var(--shadow-sm-2-blur-radius,2px)_var(--shadow-sm-2-spread-radius,-1px)_var(--shadow-sm-2-color,rgba(0,0,0,0.10))]';
const CREATE_SUCCESS_TOAST_DURATION_MS = 2000;
const CREATE_SUCCESS_REDIRECT_DELAY_MS = 600;
const ACTION_DIALOG_RESET_DELAY_MS = 200;
const SHIFU_STATE_PUBLISHED = 1;

const ScriptManagementPage = () => {
  const router = useRouter();
  const { toast } = useToast();
  const { trackEvent } = useTracking();
  const { t, i18n } = useTranslation();
  const isInitialized = useUserStore(state => state.isInitialized);
  const isGuest = useUserStore(state => state.isGuest);
  const isLoggedIn = useUserStore(state => state.isLoggedIn);
  const currentUserId = useUserStore(state => state.userInfo?.user_id || '');
  const hasAuthenticatedAdminSession = isInitialized && isLoggedIn && !isGuest;
  const hasResolvedAdminSession =
    hasAuthenticatedAdminSession && Boolean(currentUserId);
  const { data: onboardingStatus } = useCreatorOnboardingStatus(
    hasResolvedAdminSession,
  );
  const [courseCreatorUrl, setCourseCreatorUrl] = useState<string | null>(null);
  const [adminReady, setAdminReady] = useState(false);
  const [permissionRetryNonce, setPermissionRetryNonce] = useState(0);
  const [activeTab, setActiveTab] = useState<'all' | 'archived'>('all');
  const [shifus, setShifus] = useState<Shifu[]>([]);
  const [loading, setLoading] = useState(false);
  const [hasMore, setHasMore] = useState(true);
  const [courseCreationChoiceOpen, setCourseCreationChoiceOpen] =
    useState(false);
  const [error, setError] = useState<{ message: string; code?: number } | null>(
    null,
  );
  const [archiveDialogOpen, setArchiveDialogOpen] = useState(false);
  const [archiveLoading, setArchiveLoading] = useState(false);
  const [archiveTarget, setArchiveTarget] = useState<Shifu | null>(null);
  const [permissionDialogOpen, setPermissionDialogOpen] = useState(false);
  const [permissionTarget, setPermissionTarget] = useState<Shifu | null>(null);
  const [importOpen, setImportOpen] = useState(false);
  const [redemptionOpen, setRedemptionOpen] = useState(false);
  const [selectedActionShifu, setSelectedActionShifu] = useState<Shifu | null>(
    null,
  );
  const pageSize = 30;
  const currentPage = useRef(1);
  const containerRef = useRef(null);
  const fetchShifusRef = useRef<(() => Promise<void>) | null>(null);
  const loadingRef = useRef(false);
  const hasMoreRef = useRef(true);
  const listVersionRef = useRef(0);
  const aiCourseEntryImpressionSentRef = useRef(false);
  const createRedirectTimeoutRef = useRef<ReturnType<typeof setTimeout> | null>(
    null,
  );
  const actionDialogResetTimeoutRef = useRef<ReturnType<
    typeof setTimeout
  > | null>(null);

  const activeTabRef = useRef<'all' | 'archived'>(activeTab);
  const guideCourseTargetId = buildGuideCourseTargetId(
    onboardingStatus?.guide_course.bid,
  );

  useEffect(() => {
    activeTabRef.current = activeTab;
  }, [activeTab]);

  useEffect(() => {
    setCourseCreatorUrl(getCourseCreatorUrl());
  }, []);

  useEffect(() => {
    return () => {
      if (createRedirectTimeoutRef.current) {
        clearTimeout(createRedirectTimeoutRef.current);
        createRedirectTimeoutRef.current = null;
      }
      if (actionDialogResetTimeoutRef.current) {
        clearTimeout(actionDialogResetTimeoutRef.current);
        actionDialogResetTimeoutRef.current = null;
      }
    };
  }, []);

  const cancelActionDialogReset = useCallback(() => {
    if (actionDialogResetTimeoutRef.current) {
      clearTimeout(actionDialogResetTimeoutRef.current);
      actionDialogResetTimeoutRef.current = null;
    }
  }, []);

  const scheduleActionDialogReset = useCallback(() => {
    cancelActionDialogReset();
    actionDialogResetTimeoutRef.current = setTimeout(() => {
      setSelectedActionShifu(current => (current ? null : current));
      actionDialogResetTimeoutRef.current = null;
    }, ACTION_DIALOG_RESET_DELAY_MS);
  }, [cancelActionDialogReset]);

  const setHasMoreState = useCallback((value: boolean) => {
    hasMoreRef.current = value;
    setHasMore(value);
  }, []);

  const waitForCreateRedirectDelay = useCallback(
    () =>
      new Promise<void>(resolve => {
        if (createRedirectTimeoutRef.current) {
          clearTimeout(createRedirectTimeoutRef.current);
        }
        createRedirectTimeoutRef.current = setTimeout(() => {
          createRedirectTimeoutRef.current = null;
          resolve();
        }, CREATE_SUCCESS_REDIRECT_DELAY_MS);
      }),
    [],
  );

  const fetchShifus = useCallback(async () => {
    if (loadingRef.current || !hasMoreRef.current) return;

    const requestVersion = listVersionRef.current;
    loadingRef.current = true;
    setLoading(true);
    try {
      // Use a snapshot of the tab at request time to avoid mixing responses
      // when users switch tabs before the API returns.
      const requestTab = activeTabRef.current;
      const isArchivedTab = requestTab === 'archived';
      const { items } = await api.getShifuList({
        page_index: currentPage.current,
        page_size: pageSize,
        archived: isArchivedTab,
      });
      if (requestVersion !== listVersionRef.current) {
        return;
      }

      if (process.env.NODE_ENV !== 'production') {
        console.info('[shifu-list] request page', currentPage.current);
        console.info('[shifu-list] fetched items', items.length);
        console.info('[shifu-list] hasMore before', hasMoreRef.current);
      }

      if (requestTab !== activeTabRef.current) {
        return;
      }
      if (items.length < pageSize) {
        setHasMoreState(false);
      }

      setShifus(prev => {
        // Prevent duplicate records
        const existingIds = new Set(prev.map(shifu => shifu.bid));
        const newItems = items.filter(
          (item: Shifu) => !existingIds.has(item.bid),
        );
        if (process.env.NODE_ENV !== 'production') {
          console.info('[shifu-list] existing ids count', existingIds.size);
          console.info('[shifu-list] new items count', newItems.length);
        }
        return [...prev, ...newItems];
      });
      currentPage.current += 1;
      if (process.env.NODE_ENV !== 'production') {
        console.info('[shifu-list] next page', currentPage.current);
        console.info('[shifu-list] hasMore after', hasMoreRef.current);
      }
    } catch (error: any) {
      if (requestVersion !== listVersionRef.current) {
        return;
      }
      console.error('Failed to fetch shifus:', error);
      if (error instanceof ErrorWithCode) {
        // Pass the error code and original message to ErrorDisplay
        // ErrorDisplay will handle the translation based on error code
        setError({ message: error.message, code: error.code });
      } else {
        // For unknown errors, pass a generic error code
        setError({ message: error.message || 'Unknown error', code: 0 });
      }
    } finally {
      if (requestVersion === listVersionRef.current) {
        loadingRef.current = false;
        setLoading(false);
      }
    }
  }, [pageSize, setHasMoreState]);

  // Store the latest fetchShifus in ref
  fetchShifusRef.current = fetchShifus;

  const sendAnalytics = useCallback(
    (eventName: string, eventData: Record<string, unknown>) => {
      try {
        void Promise.resolve(trackEvent(eventName, eventData)).catch(() => {});
      } catch {}
    },
    [trackEvent],
  );

  useEffect(() => {
    if (
      !courseCreationChoiceOpen ||
      !hasResolvedAdminSession ||
      !adminReady ||
      aiCourseEntryImpressionSentRef.current
    ) {
      return;
    }
    aiCourseEntryImpressionSentRef.current = true;
    sendAnalytics(
      COURSE_CREATION_EVENTS.AI_ENTRY_IMPRESSION,
      buildAiCourseEntryAnalytics(),
    );
  }, [
    adminReady,
    courseCreationChoiceOpen,
    hasResolvedAdminSession,
    sendAnalytics,
  ]);

  const onCreateShifu = async (values: CreateShifuValues) => {
    sendAnalytics(
      COURSE_CREATION_EVENTS.ATTEMPT,
      buildCourseCreationAttemptAnalytics('manual'),
    );
    try {
      const response = await api.createShifu(values);
      toast({
        title: t('common.core.createSuccess'),
        description: t('common.core.createSuccessDescription'),
        duration: CREATE_SUCCESS_TOAST_DURATION_MS,
      });
      setCourseCreationChoiceOpen(false);
      const resultPayload = buildCourseCreationResultAnalytics({
        creationPath: 'manual',
        outcome: 'success',
        shifuBid: response.bid,
      });
      sendAnalytics(COURSE_CREATION_EVENTS.RESULT, resultPayload);
      await waitForCreateRedirectDelay();
      // Redirect to edit page instead of refreshing list
      router.push(`/shifu/${response.bid}?onboarding_source=manual_create`);
    } catch (error) {
      if (createRedirectTimeoutRef.current) {
        clearTimeout(createRedirectTimeoutRef.current);
        createRedirectTimeoutRef.current = null;
      }
      toast({
        title: t('common.core.createFailed'),
        description:
          error instanceof Error
            ? error.message
            : t('common.core.unknownError'),
        variant: 'destructive',
      });
      sendAnalytics(
        COURSE_CREATION_EVENTS.RESULT,
        buildCourseCreationResultAnalytics({
          creationPath: 'manual',
          outcome: 'failed',
          failureCategory: 'request_failed',
        }),
      );
    }
  };

  const handleCourseCreationChoice = () => {
    if (!hasResolvedAdminSession || !adminReady) return;
    setCourseCreationChoiceOpen(true);
  };

  const handleManualCreateCancel = () => {
    sendAnalytics(
      COURSE_CREATION_EVENTS.CANCEL,
      buildCourseCreationCancelAnalytics('manual'),
    );
  };

  const handleAiCourseCreatorClick = () => {
    sendAnalytics(
      COURSE_CREATION_EVENTS.AI_ENTRY_CLICK,
      buildAiCourseEntryAnalytics(),
    );
  };

  const handleAiCoursePromptCopy = async (prompt: string) => {
    sendAnalytics(
      COURSE_CREATION_EVENTS.AI_SKILL_INSTALL_COPY_ATTEMPT,
      buildAiCourseEntryAnalytics(),
    );
    try {
      await copyText(prompt);
      sendAnalytics(
        COURSE_CREATION_EVENTS.AI_SKILL_INSTALL_COPY_RESULT,
        buildAiSkillInstallCopyResultAnalytics('success'),
      );
      toast({
        title: t('component.courseCreationChoiceDialog.copySuccess'),
        description: t(
          'component.courseCreationChoiceDialog.copySuccessDescription',
        ),
      });
      return true;
    } catch {
      sendAnalytics(
        COURSE_CREATION_EVENTS.AI_SKILL_INSTALL_COPY_RESULT,
        buildAiSkillInstallCopyResultAnalytics('failed'),
      );
      toast({
        title: t('component.courseCreationChoiceDialog.copyFailed'),
        variant: 'destructive',
      });
      return false;
    }
  };

  const resetListAndFetch = useCallback(() => {
    listVersionRef.current += 1;
    setShifus([]);
    setHasMoreState(true);
    loadingRef.current = false;
    setLoading(false);
    currentPage.current = 1;
    setError(null);
    if (fetchShifusRef.current) {
      fetchShifusRef.current();
    }
  }, [setHasMoreState]);

  const canManageArchive = useCallback(
    (shifu: Shifu) => canManageArchiveForShifu(shifu, currentUserId),
    [currentUserId],
  );

  const canManagePermissions = useCallback(
    (shifu: Shifu) => {
      if (typeof shifu.can_manage_permissions === 'boolean') {
        return shifu.can_manage_permissions;
      }
      return (
        Boolean(shifu.created_user_bid) &&
        shifu.created_user_bid === currentUserId
      );
    },
    [currentUserId],
  );

  const handleArchiveRequest = useCallback((shifu: Shifu) => {
    setArchiveTarget(shifu);
    setArchiveDialogOpen(true);
  }, []);

  const handlePermissionRequest = useCallback((shifu: Shifu) => {
    setPermissionTarget(shifu);
    setPermissionDialogOpen(true);
  }, []);

  const handleImportActivationRequest = useCallback(
    (shifu: Shifu) => {
      cancelActionDialogReset();
      setSelectedActionShifu(shifu);
      setImportOpen(true);
    },
    [cancelActionDialogReset],
  );

  const handleRedemptionCodeRequest = useCallback(
    (shifu: Shifu) => {
      cancelActionDialogReset();
      setSelectedActionShifu(shifu);
      setRedemptionOpen(true);
    },
    [cancelActionDialogReset],
  );

  const handleArchiveConfirm = useCallback(async () => {
    if (!archiveTarget?.bid || archiveLoading) {
      return;
    }
    if (!canManageArchive(archiveTarget)) {
      return;
    }
    setArchiveLoading(true);
    try {
      if (archiveTarget.archived) {
        await api.unarchiveShifu({ shifu_bid: archiveTarget.bid });
        toast({
          title: t('module.shifuSetting.unarchiveSuccess'),
        });
      } else {
        await api.archiveShifu({ shifu_bid: archiveTarget.bid });
        toast({
          title: t('module.shifuSetting.archiveSuccess'),
        });
      }
      const isArchivedTab = activeTabRef.current === 'archived';
      setShifus(prev => {
        if (archiveTarget.archived && isArchivedTab) {
          return prev.filter(item => item.bid !== archiveTarget.bid);
        }
        if (!archiveTarget.archived && !isArchivedTab) {
          return prev.filter(item => item.bid !== archiveTarget.bid);
        }
        return prev.map(item =>
          item.bid === archiveTarget.bid
            ? { ...item, archived: !archiveTarget.archived }
            : item,
        );
      });
    } catch (error) {
      const message =
        error instanceof Error ? error.message : t('common.core.unknownError');
      toast({
        title: message,
        variant: 'destructive',
      });
    } finally {
      setArchiveLoading(false);
      setArchiveDialogOpen(false);
      setArchiveTarget(null);
    }
  }, [archiveLoading, archiveTarget, canManageArchive, t, toast]);

  useEffect(() => {
    if (!hasResolvedAdminSession || !adminReady) {
      return;
    }
    resetListAndFetch();
  }, [
    activeTab,
    adminReady,
    hasResolvedAdminSession,
    i18n.language,
    resetListAndFetch,
  ]);

  useEffect(() => {
    const container = containerRef.current;
    if (!container || !hasResolvedAdminSession || !adminReady) return;

    const observer = new IntersectionObserver(
      entries => {
        if (entries[0].isIntersecting && hasMore && fetchShifusRef.current) {
          fetchShifusRef.current();
        }
      },
      { threshold: 0.1 },
    );

    observer.observe(container);
    return () => observer.disconnect();
  }, [adminReady, hasMore, hasResolvedAdminSession]);

  // Centralized login check - redirect if not logged in after initialization
  useEffect(() => {
    if (isInitialized && !hasAuthenticatedAdminSession) {
      const currentPath = encodeURIComponent(
        window.location.pathname + window.location.search,
      );
      window.location.href = `/login?redirect=${currentPath}`;
      return;
    }
  }, [hasAuthenticatedAdminSession, isInitialized]);

  useEffect(() => {
    if (!hasResolvedAdminSession) {
      setAdminReady(false);
      return;
    }

    let cancelled = false;
    const ensureAdminPermissions = async () => {
      try {
        setError(null);
        await api.ensureAdminCreator({});
        if (!cancelled) {
          setAdminReady(true);
        }
      } catch (error) {
        console.error('Failed to ensure admin creator permissions:', error);
        if (!cancelled) {
          if (error instanceof ErrorWithCode) {
            setError({ message: error.message, code: error.code });
          } else {
            const message =
              error instanceof Error
                ? error.message
                : t('common.core.unknownError');
            setError({ message, code: 0 });
          }
          setAdminReady(false);
        }
      }
    };

    setAdminReady(false);
    ensureAdminPermissions();

    return () => {
      cancelled = true;
    };
  }, [hasResolvedAdminSession, permissionRetryNonce, t]);

  if (error) {
    return (
      <div className='h-full p-0'>
        <ErrorDisplay
          errorCode={error.code || 0}
          errorMessage={error.message}
          onRetry={() => {
            setError(null);
            setAdminReady(false);
            setPermissionRetryNonce(value => value + 1);
          }}
        />
      </div>
    );
  }

  return (
    <>
      <MobileUnsupportedDialog />
      <ShifuPermissionDialog
        open={permissionDialogOpen}
        onOpenChange={nextOpen => {
          setPermissionDialogOpen(nextOpen);
          if (!nextOpen) {
            setPermissionTarget(null);
          }
        }}
        shifu={
          permissionTarget
            ? {
                bid: permissionTarget.bid,
                created_user_bid: permissionTarget.created_user_bid,
              }
            : null
        }
      />
      <AlertDialog
        open={archiveDialogOpen}
        onOpenChange={open => {
          setArchiveDialogOpen(open);
          if (!open) {
            setArchiveTarget(null);
          }
        }}
      >
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>
              {archiveTarget?.archived
                ? t('module.shifuSetting.unarchiveTitle', {
                    courseName: archiveTarget?.name || archiveTarget?.bid,
                  })
                : t('module.shifuSetting.archiveTitle', {
                    courseName: archiveTarget?.name || archiveTarget?.bid,
                  })}
            </AlertDialogTitle>
            <AlertDialogDescription>
              {archiveTarget?.archived
                ? t('module.shifuSetting.unarchiveConfirm')
                : t('module.shifuSetting.archiveConfirm')}
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel disabled={archiveLoading}>
              {t('common.core.cancel')}
            </AlertDialogCancel>
            <AlertDialogAction
              onClick={event => {
                event.preventDefault();
                handleArchiveConfirm();
              }}
              disabled={archiveLoading}
            >
              {archiveTarget?.archived
                ? t('module.shifuSetting.unarchive')
                : t('module.shifuSetting.archive')}
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
      <ImportActivationDialog
        open={importOpen}
        onOpenChange={open => {
          cancelActionDialogReset();
          setImportOpen(open);
          if (!open) {
            scheduleActionDialogReset();
          }
        }}
        initialCourseId={selectedActionShifu?.bid}
        initialCourseName={
          selectedActionShifu?.name || selectedActionShifu?.bid
        }
      />
      <CreatorRedemptionCodeDialog
        open={redemptionOpen}
        onOpenChange={open => {
          cancelActionDialogReset();
          setRedemptionOpen(open);
          if (!open) {
            scheduleActionDialogReset();
          }
        }}
        initialShifuBid={selectedActionShifu?.bid}
        initialShifuName={selectedActionShifu?.name || selectedActionShifu?.bid}
      />
      <div className='h-full p-0'>
        <div className='mx-auto flex h-full max-w-7xl flex-col gap-8 overflow-hidden pt-4'>
          <section
            aria-labelledby='create-new-course-heading'
            className='flex shrink-0 flex-col gap-3'
          >
            <h2
              id='create-new-course-heading'
              className={COURSE_SECTION_HEADING_CLASS}
            >
              {t('module.shifuSetting.createNewCourseSection')}
            </h2>
            <div className={COURSE_GRID_CLASS}>
              <button
                type='button'
                className={cn(
                  COURSE_CARD_CLASS,
                  'flex items-center justify-center gap-2 p-4 text-base font-semibold text-card-foreground enabled:cursor-pointer focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2 disabled:pointer-events-none disabled:opacity-50',
                )}
                style={COURSE_CARD_STYLE}
                onClick={handleCourseCreationChoice}
                disabled={!hasResolvedAdminSession || !adminReady}
              >
                <Plus
                  aria-hidden='true'
                  className='size-5 shrink-0'
                />
                {t('common.core.createBlankShifu')}
              </button>
            </div>
          </section>
          <CourseCreationChoiceDialog
            open={courseCreationChoiceOpen}
            onOpenChange={setCourseCreationChoiceOpen}
            courseCreatorUrl={
              hasResolvedAdminSession && adminReady ? courseCreatorUrl : null
            }
            onAiCourseCreatorClick={handleAiCourseCreatorClick}
            onAiCoursePromptCopy={handleAiCoursePromptCopy}
            onManualCreate={onCreateShifu}
            onManualCreateCancel={handleManualCreateCancel}
          />
          <section
            aria-labelledby='my-courses-heading'
            className='flex min-h-0 flex-1 flex-col gap-4'
          >
            <div className='flex shrink-0 flex-wrap items-center gap-x-4 gap-y-3'>
              <h2
                id='my-courses-heading'
                className={COURSE_SECTION_HEADING_CLASS}
              >
                {t('module.shifuSetting.myCourses')}
              </h2>
              <Tabs
                value={activeTab}
                onValueChange={value =>
                  setActiveTab(value as 'all' | 'archived')
                }
              >
                <TabsList
                  aria-labelledby='my-courses-heading'
                  className={COURSE_TABS_LIST_CLASS}
                >
                  <TabsTrigger
                    value='all'
                    className={COURSE_TABS_TRIGGER_CLASS}
                  >
                    {t('module.shifuSetting.activeCourses')}
                  </TabsTrigger>
                  <TabsTrigger
                    value='archived'
                    className={COURSE_TABS_TRIGGER_CLASS}
                  >
                    {t('module.shifuSetting.archivedCourses')}
                  </TabsTrigger>
                </TabsList>
              </Tabs>
            </div>
            <div className='min-h-0 flex-1 overflow-auto'>
              <div className={COURSE_GRID_CLASS}>
                {shifus.map(shifu => {
                  const isOwner = canManageOwnerCourseAction(
                    shifu,
                    currentUserId,
                  );

                  return (
                    <ShifuCard
                      id={shifu.bid + ''}
                      key={shifu.bid}
                      image={shifu.avatar}
                      title={shifu.name || ''}
                      description={shifu.description || ''}
                      isFavorite={shifu.is_favorite || false}
                      archived={Boolean(shifu.archived)}
                      canManageArchive={canManageArchive(shifu)}
                      canManagePermissions={canManagePermissions(shifu)}
                      enrollmentActionBlockReason={
                        !isOwner
                          ? 'owner_required'
                          : shifu.state !== SHIFU_STATE_PUBLISHED
                            ? 'publication_required'
                            : undefined
                      }
                      onArchiveRequest={() => handleArchiveRequest(shifu)}
                      onPermissionRequest={() => handlePermissionRequest(shifu)}
                      onImportActivationRequest={() =>
                        handleImportActivationRequest(shifu)
                      }
                      onRedemptionCodeRequest={() =>
                        handleRedemptionCodeRequest(shifu)
                      }
                      onboardingTargetId={
                        shifu.bid === onboardingStatus?.guide_course.bid
                          ? guideCourseTargetId
                          : undefined
                      }
                    />
                  );
                })}
              </div>
              <div
                ref={containerRef}
                className='w-full h-10 flex items-center justify-center'
              >
                {loading && <Loading />}
                {!hasMore && shifus.length > 0 && (
                  <p className='text-gray-500 text-sm'>
                    {t('common.core.noMoreShifus')}
                  </p>
                )}
                {!loading && !hasMore && shifus.length === 0 && (
                  <p className='text-gray-500 text-sm'>
                    {t('common.core.noShifus')}
                  </p>
                )}
              </div>
            </div>
          </section>
        </div>
      </div>
    </>
  );
};

export default ScriptManagementPage;
