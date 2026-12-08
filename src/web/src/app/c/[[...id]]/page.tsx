'use client';

import styles from './page.module.scss';

import { useEffect, useState, useCallback, useMemo, useRef } from 'react';
import { useIsomorphicLayoutEffect } from 'react-use';
import clsx from 'clsx';
import { useShallow } from 'zustand/react/shallow';
import { useTranslation } from 'react-i18next';
import type { MobileViewMode } from 'markdown-flow-ui/slide';

import { useParams, useSearchParams } from 'next/navigation';

import {
  calcFrameLayout,
  FRAME_LAYOUT_MOBILE,
  FRAME_LAYOUT_PC,
  inWechat,
  inMiniProgram,
} from '@/constants/ui-constants';
import { EVENT_NAMES, events } from './events';

import {
  useEnvStore,
  useCourseStore,
  useUiLayoutStore,
  useSystemStore,
} from '@/store';
import { useUserStore } from '@/store';
import { useDisclosure } from '@/hooks/use-disclosure';
import { useSingleFlight } from '@/hooks/use-single-flight';
import {
  EVENT_NAMES as TRACKING_EVENTS,
  useTracking,
} from '@/hooks/use-tracking';
import { useLessonTree, type LessonTree } from './hooks/use-lesson-tree';
import type { LessonUpdateHandler } from './components/chat/use-lesson-conversation.types';
import {
  applyLessonSelection,
  resolveRequestedLessonId,
} from './lesson-navigation';
import { shifu } from '@/lib/shifu/shifu-runtime';
import type { EnvStoreState } from '@/types/store';
import {
  buildLoginRedirectPath,
  getLessonIdFromQuery,
  replaceCurrentUrlWithLessonId,
} from '@/lib/url-utils';

import { Skeleton } from '@/components/ui/Skeleton';
import { AppContext } from './components/app-context';
import NavDrawer from './components/navigation/NavDrawer';
import FeedbackModal from './components/feedback/FeedbackModal';
import ChatUi from './components/chat/ChatUi';
import { useLessonPdfDownloadAction } from './components/chat/LessonPdfDownloadButton';
import {
  DEFAULT_LISTEN_MOBILE_VIEW_MODE,
  LISTEN_MODE_VH_FALLBACK_CLASSNAME,
} from './components/chat/listen-mode-types';

import dynamic from 'next/dynamic';
import ChatMobileHeader from './components/ChatMobileHeader';
import MiniProgramPayGuide from './components/payment/MiniProgramPayGuide';
import { isWechatCodeFlowEnabled } from './components/payment/wechat-jsapi';
import { useCourseProfileOnboardingGate } from './hooks/use-course-profile-onboarding-gate';
import { useWechatOpenIdBinding } from './hooks/use-wechat-open-id-binding';
import { useCourseWechatAuthorization } from './hooks/use-course-wechat-authorization';
import DebugConsoleOverlay from '@/components/debug/DebugConsoleOverlay';
import LearnerProfileDialog from '@/components/profile-onboarding/LearnerProfileDialog';

const MobilePaymentDialog = dynamic(
  () => import('./components/payment/MobilePaymentDialog'),
  {
    ssr: false,
  },
);
const PayModal = dynamic(() => import('./components/payment/PayModal'), {
  ssr: false,
});

// import LoginModal from './Components/Login/LoginModal';

// the main page of course learning
const getIsLandscapeViewport = () => {
  if (typeof window === 'undefined') {
    return false;
  }

  return (
    window.matchMedia('(orientation: landscape)').matches ||
    window.innerWidth > window.innerHeight
  );
};

const isEditableElement = (element: Element | null) => {
  if (!element) {
    return false;
  }

  if (element instanceof HTMLInputElement) {
    const inputType = element.type;
    return ![
      'button',
      'checkbox',
      'file',
      'hidden',
      'radio',
      'reset',
      'submit',
    ].includes(inputType);
  }

  return (
    element instanceof HTMLTextAreaElement ||
    (element instanceof HTMLElement && element.isContentEditable)
  );
};

const isEditableElementFocused = () => {
  if (typeof document === 'undefined') {
    return false;
  }

  return isEditableElement(document.activeElement);
};

export default function ChatPage() {
  const { t, i18n } = useTranslation();
  const { trackEvent } = useTracking();

  /**
   * User info and init part
   */
  const userInfo = useUserStore(state => state.userInfo);
  const isLoggedIn = useUserStore(state => state.isLoggedIn);
  const isUserInitialized = useUserStore(state => state.isInitialized);
  const refreshUserInfo = useUserStore(state => state.refreshUserInfo);
  const initialized = isUserInitialized;
  const learnerProfileScope = userInfo?.user_id || 'guest';

  const { wechatCode, previewMode, learningMode } = useSystemStore(
    useShallow(state => ({
      wechatCode: state.wechatCode,
      previewMode: state.previewMode,
      learningMode: state.learningMode,
    })),
  );
  const isSlideMode = learningMode === 'listen' || learningMode === 'classroom';
  const [lessonUpdateNoticeVisible, setLessonUpdateNoticeVisible] =
    useState(false);

  const enableWxcode = useEnvStore(
    (state: EnvStoreState) => state.enableWxcode,
  );
  const appId = useEnvStore((state: EnvStoreState) => state.appId);
  const wxcodeEnabled = isWechatCodeFlowEnabled(enableWxcode);
  // Trimmed to match the backend, which strips the value before deciding
  // whether it has one: a blank string must take the rebinding path here
  // rather than reach the gateway as a missing parameter.
  const wechatOpenId = (userInfo?.openid || '').trim();
  // The account profile arrives after the login state does, and a not-yet-loaded
  // profile must not be read as "this account has no openid".
  const isUserProfileLoaded = Boolean(userInfo);
  const requiresWechatAccount =
    isLoggedIn && wxcodeEnabled && inWechat() && !inMiniProgram();
  const wechatAuthorization = useCourseWechatAuthorization();
  const wechatOpenIdReady = useWechatOpenIdBinding({
    initialized:
      initialized &&
      wechatAuthorization.ready &&
      !wechatAuthorization.preparationAbandoned,
    isLoggedIn,
    userId: userInfo?.user_id || '',
    token: useUserStore.getState().getToken() || '',
    userProfileLoaded: isUserProfileLoaded,
    openId: wechatOpenId,
    code: wechatCode,
    enabled: wxcodeEnabled,
    appId: appId || '',
    refreshUserInfo,
    authorize: wechatAuthorization.authorize,
  });

  // NOTE: User-related features should be organized into one module
  const gotoLogin = useCallback(() => {
    const redirectPath = buildLoginRedirectPath(window.location.href);
    window.location.href = `/login?redirect=${encodeURIComponent(redirectPath)}`;
  }, []);
  // NOTE: Probably don't need this.
  // const [loginModalOpen, setLoginModalOpen] = useState(false);

  /**
   * UI layout part
   */
  const { frameLayout: deviceLayout, updateFrameLayout } = useUiLayoutStore(
    state => state,
  );
  const frameLayout =
    learningMode === 'classroom' && deviceLayout !== FRAME_LAYOUT_PC
      ? FRAME_LAYOUT_MOBILE
      : deviceLayout;
  const mobileStyle = frameLayout === FRAME_LAYOUT_MOBILE;
  const mobileDevice = deviceLayout === FRAME_LAYOUT_MOBILE;
  // WeChat JSAPI payment needs an openid: the code flow that grants one is
  // disabled on custom domains, and the binding can also be missing on domains
  // where it is enabled. Without an openid, guide the user to pay in an
  // external browser instead of showing a QR code they cannot scan in place.
  const wechatPayUnavailable =
    inWechat() &&
    !inMiniProgram() &&
    (!wxcodeEnabled || (isLoggedIn && isUserProfileLoaded && !wechatOpenId));
  const showPayGuide = inMiniProgram() || wechatPayUnavailable;
  const [listenMobileViewMode, setListenMobileViewMode] =
    useState<MobileViewMode>(DEFAULT_LISTEN_MOBILE_VIEW_MODE);
  const [isLandscapeViewport, setIsLandscapeViewport] = useState(false);
  const shouldUseVhViewportUnit =
    isSlideMode &&
    mobileStyle &&
    isLandscapeViewport &&
    listenMobileViewMode === 'fullscreen';

  useEffect(() => {
    const root = document.getElementById('root');
    const html = document.documentElement;
    // Keep the existing global layout class for both slide-based modes.
    html.classList.toggle('listen-mode', isSlideMode);
    document.body.classList.toggle('listen-mode', isSlideMode);
    root?.classList.toggle('listen-mode', isSlideMode);
    return () => {
      html.classList.remove('listen-mode');
      document.body.classList.remove('listen-mode');
      root?.classList.remove('listen-mode');
    };
  }, [isSlideMode]);

  useEffect(() => {
    if (mobileStyle) {
      setIsLandscapeViewport(getIsLandscapeViewport());
      return;
    }

    setIsLandscapeViewport(false);
  }, [mobileStyle]);

  useEffect(() => {
    if (!isSlideMode || !mobileStyle) {
      setListenMobileViewMode(DEFAULT_LISTEN_MOBILE_VIEW_MODE);
    }
  }, [isSlideMode, mobileStyle]);

  useEffect(() => {
    const shouldIgnoreKeyboardResize = (event?: Event) =>
      mobileStyle && event?.type === 'resize' && isEditableElementFocused();

    const handleViewportChange = (event?: Event) => {
      if (shouldIgnoreKeyboardResize(event)) {
        return;
      }

      setIsLandscapeViewport(getIsLandscapeViewport());
    };
    const mediaQueryList = window.matchMedia(
      '(orientation: landscape)',
    ) as MediaQueryList & {
      addListener?: (listener: () => void) => void;
      removeListener?: (listener: () => void) => void;
    };
    const visualViewport = window.visualViewport;

    handleViewportChange();
    window.addEventListener('resize', handleViewportChange);
    window.addEventListener('orientationchange', handleViewportChange);
    visualViewport?.addEventListener('resize', handleViewportChange);

    if (typeof mediaQueryList.addEventListener === 'function') {
      mediaQueryList.addEventListener('change', handleViewportChange);
    } else {
      mediaQueryList.addListener?.(handleViewportChange);
    }

    return () => {
      window.removeEventListener('resize', handleViewportChange);
      window.removeEventListener('orientationchange', handleViewportChange);
      visualViewport?.removeEventListener('resize', handleViewportChange);

      if (typeof mediaQueryList.removeEventListener === 'function') {
        mediaQueryList.removeEventListener('change', handleViewportChange);
      } else {
        mediaQueryList.removeListener?.(handleViewportChange);
      }
    };
  }, [mobileStyle]);

  useEffect(() => {
    const root = document.getElementById('root');
    const html = document.documentElement;
    const classTargets = [html, document.body, root].filter(
      (target): target is HTMLElement => Boolean(target),
    );

    classTargets.forEach(target => {
      target.classList.toggle(
        LISTEN_MODE_VH_FALLBACK_CLASSNAME,
        shouldUseVhViewportUnit,
      );
    });

    return () => {
      classTargets.forEach(target => {
        target.classList.remove(LISTEN_MODE_VH_FALLBACK_CLASSNAME);
      });
    };
  }, [shouldUseVhViewportUnit]);

  // check the frame layout
  useEffect(() => {
    const onResize = (event?: Event) => {
      if (
        mobileStyle &&
        event?.type === 'resize' &&
        isEditableElementFocused()
      ) {
        return;
      }

      const frameLayout = calcFrameLayout('#root');
      if (frameLayout === useUiLayoutStore.getState().frameLayout) {
        return;
      }

      updateFrameLayout(frameLayout);
    };
    window.addEventListener('resize', onResize);
    onResize();
    return () => {
      window.removeEventListener('resize', onResize);
    };
  }, [mobileStyle, updateFrameLayout]);

  const {
    open: mobileNavOpen,
    onClose: onNavClose,
    onToggle: onNavToggle,
  } = useDisclosure();
  const navOpen = !mobileStyle || mobileNavOpen;
  useEffect(() => {
    if (!mobileStyle) onNavClose();
  }, [mobileStyle, onNavClose]);

  const { open: feedbackModalOpen, onClose: onFeedbackModalClose } =
    useDisclosure();

  /**
   * Lesson part
   */
  let courseId = '';
  const params = useParams();
  const searchParams = useSearchParams();
  const urlLessonId = getLessonIdFromQuery(searchParams);
  const debugEnabled = searchParams?.get('debug') === '1';
  if (params?.id?.[0]) {
    courseId = params.id[0];
  }

  const { updateCourseId } = useEnvStore.getState();

  useEffect(() => {
    const updateCourse = async () => {
      if (courseId) {
        await updateCourseId(courseId);
      }
    };
    updateCourse();
  }, [courseId, updateCourseId]);

  const {
    tree,
    selectedLessonId,
    loadTree,
    reloadTree,
    updateSelectedLesson,
    toggleCollapse,
    getCurrElement,
    updateLesson,
    updateChapterStatus,
    getChapterByLesson,
    onTryLessonSelect,
    getNextLessonId,
  } = useLessonTree(courseId);

  const {
    lessonId,
    updateLessonId,
    chapterId,
    updateChapterId,
    courseName,
    courseAvatar,
  } = useCourseStore(
    useShallow(state => ({
      courseName: state.courseName,
      courseAvatar: state.courseAvatar,
      lessonId: state.lessonId,
      updateLessonId: state.updateLessonId,
      chapterId: state.chapterId,
      updateChapterId: state.updateChapterId,
    })),
  );

  const {
    runtimeReady: profileOnboardingRuntimeReady,
    openFromMenu: openLearnerProfileFromMenu,
    dialogProps: learnerProfileDialogProps,
  } = useCourseProfileOnboardingGate({
    initialized: initialized && (!previewMode || Boolean(tree)),
    startupReady: wechatAuthorization.ready && wechatOpenIdReady,
    accountReady: !requiresWechatAccount || isUserProfileLoaded,
    isLoggedIn,
    courseName,
    learnerProfileScope,
    refreshUserInfo,
  });

  useEffect(() => {
    if (!courseName) {
      return;
    }
    if (previewMode) {
      document.title = `${t('module.preview.previewAll')} - ${courseName}`;
      return;
    }
    document.title = courseName;
  }, [courseName, previewMode, t]);

  useEffect(() => {
    if (selectedLessonId) {
      updateLessonId(selectedLessonId);
    }
  }, [selectedLessonId, updateLessonId]);

  const requestedLessonId = resolveRequestedLessonId(
    selectedLessonId,
    lessonId,
    urlLessonId,
  );

  const [outlineLoadFailed, setOutlineLoadFailed] = useState(false);
  const outlineRequestRef = useRef(0);
  const resetReloadRef = useRef(0);
  useIsomorphicLayoutEffect(
    () => () => {
      outlineRequestRef.current += 1;
      resetReloadRef.current += 1;
    },
    [courseId, previewMode],
  );

  const requestOutline = useCallback(
    async (
      load: () => Promise<LessonTree | undefined>,
      showFailure: boolean,
    ) => {
      const request = ++outlineRequestRef.current;
      let result: LessonTree | undefined = null;
      try {
        result = await load();
      } catch {
        // The request layer already reports the underlying error.
      }
      if (outlineRequestRef.current !== request || result === undefined) return;
      setOutlineLoadFailed(result === null && showFailure);
      return result;
    },
    [],
  );

  const loadData = useCallback(async () => {
    setOutlineLoadFailed(false);
    const result = await requestOutline(
      () => loadTree(chapterId, requestedLessonId),
      true,
    );
    return result === undefined ? undefined : result !== null;
  }, [chapterId, loadTree, requestOutline, requestedLessonId]);

  const hasOutline = Boolean(tree);
  const reloadOutline = useCallback(
    (targetChapterId?: string, targetLessonId?: string) =>
      requestOutline(
        () => reloadTree(targetChapterId, targetLessonId),
        !hasOutline,
      ),
    [hasOutline, reloadTree, requestOutline],
  );

  const [currentLanguage, setCurrentLanguage] = useState(i18n.language);
  useEffect(() => {
    if (hasOutline && i18n.language !== currentLanguage) {
      setCurrentLanguage(i18n.language);
      void reloadOutline();
    }
  }, [currentLanguage, hasOutline, i18n.language, reloadOutline]);

  const trackCatalogEvent = (name: string, data: Record<string, string>) => {
    try {
      void Promise.resolve(trackEvent(name, data)).catch(() => {});
    } catch {
      // Analytics delivery does not affect catalog navigation.
    }
  };
  const canRetryOutline = outlineLoadFailed && !hasOutline;
  const retryOutline = useSingleFlight(async () => {
    if (!canRetryOutline) return;
    const surface = previewMode ? 'teacher_preview' : 'published_learning';
    trackCatalogEvent('learner_lesson_catalog_retry_attempt', { surface });
    const loaded = await loadData();
    if (loaded !== undefined) {
      trackCatalogEvent('learner_lesson_catalog_retry_result', {
        surface,
        outcome: loaded ? 'success' : 'failed',
      });
    }
  });

  const [loadedChapterId, setLoadedChapterId] = useState<string | null>(null);

  useEffect(() => {
    if (!urlLessonId) {
      return;
    }
    setLoadedChapterId(null);
  }, [urlLessonId]);

  useEffect(() => {
    if (initialized && loadedChapterId !== chapterId) {
      void loadData();
      setLoadedChapterId(chapterId);
    }
  }, [chapterId, initialized, loadData, loadedChapterId]);

  const resolvedLessonId =
    selectedLessonId ??
    (tree?.catalogs.some(catalog =>
      catalog.lessons.some(lesson => lesson.id === lessonId),
    )
      ? lessonId
      : undefined);
  const lessonPdf = useLessonPdfDownloadAction(resolvedLessonId);
  const syncLessonUrl = useCallback((nextLessonId: string) => {
    if (!nextLessonId?.trim()) {
      return;
    }
    replaceCurrentUrlWithLessonId(nextLessonId);
  }, []);

  const currentLessonTitle = useMemo(() => {
    if (!tree || !resolvedLessonId) {
      return '';
    }
    for (const catalog of tree.catalogs || []) {
      const lesson = (catalog.lessons || []).find(
        entry => entry.id === resolvedLessonId,
      );
      if (lesson) {
        return lesson.name || '';
      }
    }
    return '';
  }, [resolvedLessonId, tree]);

  const currentLessonStatus = useMemo(() => {
    if (!tree || !resolvedLessonId) {
      return '';
    }
    for (const catalog of tree.catalogs || []) {
      const lesson = (catalog.lessons || []).find(
        entry => entry.id === resolvedLessonId,
      );
      if (lesson) {
        return lesson.status_value || lesson.status || '';
      }
    }
    return '';
  }, [resolvedLessonId, tree]);

  const currentLessonFollowUpMode = useMemo(() => {
    if (!tree || !resolvedLessonId) {
      return 'text' as const;
    }
    for (const catalog of tree.catalogs || []) {
      const lesson = (catalog.lessons || []).find(
        entry => entry.id === resolvedLessonId,
      );
      if (lesson) {
        if (lesson.follow_up_mode === 'live_voice') {
          return 'live_voice' as const;
        }
        if (lesson.follow_up_mode === 'disabled') {
          return 'disabled' as const;
        }
        return 'text' as const;
      }
    }
    return 'text' as const;
  }, [resolvedLessonId, tree]);

  const onLessonSelect = ({ id }) => {
    const selection = applyLessonSelection({
      lessonId: id,
      currentChapterId: chapterId,
      getChapterByLesson,
      updateSelectedLesson,
      updateLessonId,
      updateChapterId,
      syncLessonUrl,
    });

    if (!selection) {
      return;
    }

    if (mobileStyle) onNavClose();

    if (lessonId === id) {
      return;
    }
    events.dispatchEvent(
      new CustomEvent(EVENT_NAMES.GO_TO_NAVIGATION_NODE, {
        detail: {
          chapterId: selection.chapterId,
          lessonId: id,
        },
      }),
    );
  };

  const onLessonUpdate = useCallback<LessonUpdateHandler>(
    (val, options) => updateLesson(val.id, val, options),
    [updateLesson],
  );

  const onGoChapter = useCallback(
    id => {
      applyLessonSelection({
        lessonId: id,
        currentChapterId: chapterId,
        forceExpand: true,
        getChapterByLesson,
        updateSelectedLesson,
        updateLessonId,
        updateChapterId,
        syncLessonUrl,
      });
    },
    [
      chapterId,
      getChapterByLesson,
      syncLessonUrl,
      updateChapterId,
      updateLessonId,
      updateSelectedLesson,
    ],
  );

  const onChapterUpdate = useCallback(
    ({ id, status, status_value }) => {
      updateChapterStatus(id, { status, status_value });
    },
    [updateChapterStatus],
  );

  const fetchData = useCallback(async () => {
    if (tree) {
      const data = await getCurrElement();
      if (data && data.lesson) {
        updateLessonId(data.lesson.id);
        if (data.catalog) {
          updateChapterId(data.catalog.id);
        }
      }
    }
  }, [tree, getCurrElement, updateLessonId, updateChapterId]);

  useEffect(() => {
    if (!selectedLessonId || selectedLessonId === urlLessonId) {
      return;
    }

    syncLessonUrl(selectedLessonId);
  }, [selectedLessonId, syncLessonUrl, urlLessonId]);

  useEffect(() => {
    if (initialized) {
      fetchData();
    }
  }, [fetchData, initialized]);

  /**
   * Pay part
   */

  const { payModalOpen, payModalState, closePayModal, setPayModalResult } =
    useCourseStore(
      useShallow(state => ({
        payModalOpen: state.payModalOpen,
        payModalState: state.payModalState,
        closePayModal: state.closePayModal,
        setPayModalResult: state.setPayModalResult,
      })),
    );

  const onPurchased = useCallback(() => {
    void reloadOutline();
  }, [reloadOutline]);

  const _onPayModalCancel = useCallback(() => {
    closePayModal();
    setPayModalResult('cancel');
  }, [closePayModal, setPayModalResult]);

  const _onPayModalOk = useCallback(() => {
    closePayModal();
    setPayModalResult('ok');
    onPurchased();
  }, [closePayModal, onPurchased, setPayModalResult]);

  /**
   * Misc part
   */

  // const [loginOkHandlerData, setLoginOkHandlerData] = useState(null);

  const onGoToSettingPersonal = useCallback(() => {
    openLearnerProfileFromMenu();
    if (mobileStyle) {
      onNavClose();
    }
  }, [mobileStyle, onNavClose, openLearnerProfileFromMenu]);

  // const onLoginModalClose = useCallback(async () => {
  //   setLoginModalOpen(false);
  //   setLoginOkHandlerData(null);
  //   await loadData();
  //   shifu.loginTools.emitLoginModalCancel();
  // }, [loadData]);

  // const onLoginModalOk = useCallback(async () => {
  //   reloadTree();
  //   shifu.loginTools.emitLoginModalOk();
  //   if (loginOkHandlerData) {
  //     if (loginOkHandlerData.type === 'pay') {
  //       shifu.payTools.openPay({
  //         ...loginOkHandlerData.payload,
  //       });
  //     }

  //     setLoginOkHandlerData(null);
  //   }
  // }, [loginOkHandlerData, reloadTree]);

  // const onFeedbackClick = useCallback(() => {
  //   onFeedbackModalOpen();
  // }, [onFeedbackModalOpen]);

  // listen global event
  useEffect(() => {
    const resetChapterEventHandler = async e => {
      const targetLessonId = e.detail.lesson_id;
      const resetReload = ++resetReloadRef.current;
      const reloadedTree = await reloadOutline(
        e.detail.chapter_id,
        targetLessonId,
      );
      if (resetReloadRef.current !== resetReload || reloadedTree === undefined)
        return;
      updateSelectedLesson(targetLessonId, true);
      onGoChapter(targetLessonId);
      if (mobileStyle) {
        onNavClose();
      }
    };
    const eventHandler = () => {
      // setLoginModalOpen(true);
      gotoLogin();
    };

    shifu.events.addEventListener(
      shifu.EventTypes.OPEN_LOGIN_MODAL,
      eventHandler,
    );

    shifu.events.addEventListener(
      shifu.EventTypes.RESET_CHAPTER,
      resetChapterEventHandler,
    );

    return () => {
      shifu.events.removeEventListener(
        shifu.EventTypes.OPEN_LOGIN_MODAL,
        eventHandler,
      );

      shifu.events.removeEventListener(
        shifu.EventTypes.RESET_CHAPTER,
        resetChapterEventHandler,
      );
    };
  }, [
    gotoLogin,
    mobileStyle,
    onGoChapter,
    onNavClose,
    reloadOutline,
    updateSelectedLesson,
  ]);

  return (
    <div
      data-lesson-print-page='true'
      data-testid='course-chat-page'
      className={clsx(
        styles.newChatPage,
        previewMode ? styles.previewMode : '',
        lessonUpdateNoticeVisible ? styles.lessonUpdateNoticeVisible : '',
        isSlideMode ? styles.listenMode : '',
        mobileStyle ? 'flex-col' : 'h-screen flex-row',
        'flex',
      )}
    >
      <AppContext.Provider
        value={{ frameLayout, mobileStyle, isLoggedIn, userInfo, theme: '' }}
      >
        {mobileStyle ? (
          <ChatMobileHeader
            navOpen={navOpen}
            className={styles.chatMobileHeader}
            iconPopoverPayload={tree?.bannerInfo}
            onSettingClick={() => {
              onNavToggle();
              if (initialized && !outlineLoadFailed && !mobileDevice) {
                trackCatalogEvent(
                  navOpen
                    ? TRACKING_EVENTS.NAV_TOP_COLLAPSE
                    : TRACKING_EVENTS.NAV_TOP_EXPAND,
                  {},
                );
              }
            }}
            lessonUpdateNoticeVisible={lessonUpdateNoticeVisible}
            courseId={courseId}
            chapterId={chapterId}
            lessonId={resolvedLessonId}
            lessonTitle={currentLessonTitle}
            titleLanguage={tree?.titleLanguage}
          >
            {!mobileDevice && lessonPdf.lessonPdfButton}
          </ChatMobileHeader>
        ) : null}

        {!initialized ? (
          <div className='flex flex-col space-y-6 p-6 container mx-auto'>
            <Skeleton className='h-[125px] rounded-xl' />
            <div className='space-y-4'>
              <Skeleton className='h-6' />
              <Skeleton className='h-6' />
              <Skeleton className='h-6' />
              <Skeleton className='h-6 w-1/3' />
              <Skeleton className='h-6' />
              <Skeleton className='h-6' />
              <Skeleton className='h-6 w-3/4' />
            </div>
          </div>
        ) : null}

        {initialized && navOpen ? (
          <NavDrawer
            courseId={courseId}
            courseName={courseName}
            courseAvatar={courseAvatar}
            onLoginClick={() => {
              // setLoginModalOpen(true)
              gotoLogin();
            }}
            lessonTree={tree}
            selectedLessonId={selectedLessonId || ''}
            onChapterCollapse={id => toggleCollapse({ id })}
            onLessonSelect={onLessonSelect}
            onTryLessonSelect={onTryLessonSelect}
            onPersonalInfoClick={onGoToSettingPersonal}
          />
        ) : null}

        {initialized ? (
          <ChatUi
            frameLayout={frameLayout}
            {...lessonPdf}
            courseId={courseId}
            lessonId={resolvedLessonId}
            chapterId={chapterId}
            lessonTitle={currentLessonTitle}
            titleLanguage={tree?.titleLanguage}
            contentLanguage={tree?.contentLanguage}
            lessonStatus={currentLessonStatus}
            followUpMode={currentLessonFollowUpMode}
            lessonUpdate={onLessonUpdate}
            onGoChapter={onGoChapter}
            onPurchased={onPurchased}
            runtimeReady={profileOnboardingRuntimeReady && hasOutline}
            onRetryOutline={canRetryOutline ? retryOutline : undefined}
            chapterUpdate={onChapterUpdate}
            updateSelectedLesson={updateSelectedLesson}
            getNextLessonId={getNextLessonId}
            isNavOpen={navOpen}
            onListenMobileViewModeChange={setListenMobileViewMode}
            showGenerateBtn={false}
            onLessonUpdateNoticeVisibilityChange={setLessonUpdateNoticeVisible}
          />
        ) : null}

        {/* It looks like it's no longer needed. */}
        {/* {loginModalOpen ? (
          <LoginModal
            onLogin={onLoginModalOk}
            open={loginModalOpen}
            onClose={onLoginModalClose}
            destroyOnClose={true}
            onFeedbackClick={onFeedbackClick}
          />
        ) : null} */}

        {payModalOpen && showPayGuide ? (
          <MiniProgramPayGuide
            open={payModalOpen}
            onClose={_onPayModalCancel}
            titleKey={
              wechatPayUnavailable
                ? 'module.pay.externalBrowserNotSupported'
                : undefined
            }
            descriptionKey={
              wechatPayUnavailable
                ? 'module.pay.externalBrowserGuide'
                : undefined
            }
          />
        ) : null}

        {payModalOpen && !showPayGuide && mobileDevice ? (
          <MobilePaymentDialog
            open={payModalOpen}
            onCancel={_onPayModalCancel}
            onOk={_onPayModalOk}
            type={payModalState.type}
            payload={payModalState.payload}
          />
        ) : null}

        {payModalOpen && !showPayGuide && !mobileDevice ? (
          <PayModal
            open={payModalOpen}
            onCancel={_onPayModalCancel}
            onOk={_onPayModalOk}
            type={payModalState.type}
            payload={payModalState.payload}
          />
        ) : null}

        <LearnerProfileDialog
          key={learnerProfileScope}
          {...learnerProfileDialogProps}
        />

        <FeedbackModal
          open={feedbackModalOpen}
          onClose={onFeedbackModalClose}
        />
        <DebugConsoleOverlay enabled={debugEnabled} />
      </AppContext.Provider>
    </div>
  );
}
