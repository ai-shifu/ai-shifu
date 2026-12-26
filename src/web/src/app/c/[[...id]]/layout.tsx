'use client';

import { useCallback, useEffect, useRef, useState } from 'react';
// import routes from './Router/index';
// import { useRoutes } from 'react-router-dom';
// import { ConfigProvider } from 'antd';
import { useSystemStore } from '@/store/use-system-store';
import { useTranslation } from 'react-i18next';
import { debugError, debugInfo, debugWarn } from '@/lib/debug-console';

import { useShallow } from 'zustand/react/shallow';
import { useParams, useSearchParams } from 'next/navigation';

import { getCourseInfo } from '@/api/course';
import { DictationAvailability } from '@/components/follow-up-dictation/dictation-availability';
import { useTracking } from '@/hooks/use-tracking';
import {
  EnvStoreState,
  SystemStoreState,
  CourseStoreState,
  LearningMode,
} from '@/types/store';

import { useEnvStore, useCourseStore } from '@/store';
import { UserProvider } from '@/store/UserProvider';
import { useUserStore } from '@/store/use-user-store';
import {
  CourseWechatAuthorizationProvider,
  useCourseWechatAuthorizationState,
} from './hooks/use-course-wechat-authorization';
import {
  readLearningModeFromStorage,
  writeLearningModeToStorage,
} from './components/learning-mode-storage';
import { resolveCourseLearningMode } from './components/learning-mode-preference';
import {
  buildLastLearningModeAnalytics,
  LAST_LEARNING_MODE_EVENT,
  shouldTrackLastLearningMode,
} from './components/learning-mode-analytics';
import {
  normalizeLegacyListenModeInUrl,
  parseBooleanQueryParam,
  parseLearningModeQueryParam,
} from './components/learning-mode-url';

const CLASSROOM_ACCESS_DENIAL_STATUSES = new Set([401, 403, 404]);
const COURSE_INFO_RETRY_BASE_DELAY_MS = 1000;
const COURSE_INFO_RETRY_MAX_DELAY_MS = 10000;
const classroomAccessRequestByCourseId = new Map<
  string,
  Promise<boolean | null>
>();

const isDefinitiveClassroomAccessDenial = (error: unknown) => {
  const fetchError = error as {
    code?: number | string;
    isCourseNotFound?: boolean;
    status?: number | string;
  };

  if (fetchError?.isCourseNotFound) {
    return true;
  }

  // Business-code denials can arrive inside a successful HTTP response.
  return (
    CLASSROOM_ACCESS_DENIAL_STATUSES.has(Number(fetchError?.status)) ||
    CLASSROOM_ACCESS_DENIAL_STATUSES.has(Number(fetchError?.code))
  );
};

const getClassroomAccessForCourse = (courseId: string) => {
  const existingRequest = classroomAccessRequestByCourseId.get(courseId);
  if (existingRequest) {
    return existingRequest;
  }

  const accessRequest = getCourseInfo(courseId, true, {
    skipErrorToast: true,
  })
    .then(() => true)
    .catch(error => (isDefinitiveClassroomAccessDenial(error) ? false : null))
    .finally(() => {
      classroomAccessRequestByCourseId.delete(courseId);
    });

  classroomAccessRequestByCourseId.set(courseId, accessRequest);
  return accessRequest;
};

export default function ChatLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  const initializedLearningModeStorageCoursesRef = useRef<Set<string>>(
    new Set(),
  );
  const initialStoredLearningModesRef = useRef<
    Map<string, LearningMode | null>
  >(new Map());
  const { i18n, t } = useTranslation();
  const { trackEvent } = useTracking();
  const routeParams = useParams<{ id?: string[] }>();
  const searchParams = useSearchParams();

  const envDataInitialized = useEnvStore(
    (state: EnvStoreState) => state.runtimeConfigLoaded,
  );

  const {
    updateChannel,
    channel,
    wechatCode,
    updateWechatCode,
    setShowVip,
    updateLanguage,
    previewMode,
    skip,
    updatePreviewMode,
    updateSkip,
    updateShowLearningModeToggle,
    canUseClassroomMode,
    updateCanUseClassroomMode,
    updateLearningMode,
  } = useSystemStore() as SystemStoreState;

  // Use the original browser language without conversion
  const browserLanguage = navigator.language || navigator.languages?.[0];

  const [language] = useState(browserLanguage);
  const [classroomAccessCourseId, setClassroomAccessCourseId] = useState<
    string | null
  >(null);
  const [loadedCourseVersion, setLoadedCourseVersion] = useState<string | null>(
    null,
  );

  const courseId = useEnvStore((state: EnvStoreState) => state.courseId);
  const updateCourseId = useEnvStore(
    (state: EnvStoreState) => state.updateCourseId,
  );
  const enableWxcode = useEnvStore(
    (state: EnvStoreState) => state.enableWxcode,
  );
  const appId = useEnvStore((state: EnvStoreState) => state.appId);

  const {
    courseTtsEnabled,
    courseDefaultListenModeEnabled,
    courseSettingsCourseId,
    updateCourseName,
    updateCourseDescription,
    updateCourseAvatar,
    updateCourseSettings,
    updateIsCurrentUserCourseOwner,
  } = useCourseStore(
    useShallow((state: CourseStoreState) => ({
      courseTtsEnabled: state.courseTtsEnabled,
      courseDefaultListenModeEnabled: state.courseDefaultListenModeEnabled,
      courseSettingsCourseId: state.courseSettingsCourseId,
      updateCourseName: state.updateCourseName,
      updateCourseDescription: state.updateCourseDescription,
      updateCourseAvatar: state.updateCourseAvatar,
      updateCourseSettings: state.updateCourseSettings,
      updateIsCurrentUserCourseOwner: state.updateIsCurrentUserCourseOwner,
    })),
  );

  const { userInfo, initUser, isInitialized, isLoggedIn } = useUserStore();

  useEffect(() => {
    if (!envDataInitialized) return;
    if (userInfo?.language) {
      updateLanguage(userInfo.language);
    } else {
      updateLanguage(browserLanguage);
    }
  }, [browserLanguage, updateLanguage, envDataInitialized, userInfo]);

  // const [loading, setLoading] = useState<boolean>(true);
  const queryCode = searchParams?.get('code') || '';
  const wechatAuthorization = useCourseWechatAuthorizationState({
    runtimeConfigLoaded: envDataInitialized,
    enabled:
      typeof enableWxcode === 'string' && enableWxcode.toLowerCase() === 'true',
    appId: appId || '',
    queryCode,
    wechatCode,
    updateWechatCode,
  });
  const queryCourseId = searchParams?.get('courseId') || '';
  const queryLessonId = searchParams?.get('lessonid') || '';
  const queryChannel = searchParams?.get('channel') || '';
  const queryPreview = searchParams?.get('preview') || '';
  const querySkip = searchParams?.get('skip') || '';
  const queryListen = searchParams?.get('listen') || '';
  const queryMode = searchParams?.get('mode') || '';
  const routeCourseId = Array.isArray(routeParams?.id) ? routeParams.id[0] : '';
  const storageCourseId = routeCourseId || queryCourseId || courseId;
  const outlineBid = queryLessonId;
  const currChannel = queryChannel;
  const isPreviewMode = parseBooleanQueryParam(queryPreview) ?? false;
  const isSkipMode = parseBooleanQueryParam(querySkip) ?? false;
  const listenModeParam = parseBooleanQueryParam(queryListen);
  const urlModeParam = parseLearningModeQueryParam(queryMode);
  const hasListenModeOverride = listenModeParam !== null;
  const [courseDictationEnabled, setCourseDictationEnabled] = useState(false);
  const [courseDictationOpus, setCourseDictationOpus] = useState(false);
  const hideCourseDictation = useCallback(
    () => setCourseDictationEnabled(false),
    [],
  );
  const courseVersion = JSON.stringify([storageCourseId, isPreviewMode]);
  const canUseClassroomModeForCourse =
    classroomAccessCourseId === storageCourseId ? canUseClassroomMode : null;
  const courseSettingsMatchStorage =
    courseSettingsCourseId === storageCourseId &&
    loadedCourseVersion === courseVersion;
  const courseTtsEnabledForMode = courseSettingsMatchStorage
    ? courseTtsEnabled
    : null;
  const courseDefaultListenModeEnabledForMode = courseSettingsMatchStorage
    ? courseDefaultListenModeEnabled
    : null;
  const isCourseListenModeAvailable = courseTtsEnabledForMode === true;
  const hasListenModeUrlOverride = urlModeParam === 'listen';
  const hasClassroomModeUrlOverride = urlModeParam === 'classroom';
  const showLearningModeToggle =
    courseTtsEnabledForMode === null
      ? listenModeParam === true ||
        hasListenModeUrlOverride ||
        hasClassroomModeUrlOverride ||
        canUseClassroomModeForCourse === true
      : isCourseListenModeAvailable ||
        hasListenModeUrlOverride ||
        hasClassroomModeUrlOverride ||
        canUseClassroomModeForCourse === true;

  const queryStateReady =
    channel === currChannel &&
    previewMode === isPreviewMode &&
    skip === isSkipMode;

  useEffect(() => {
    if (channel !== currChannel) {
      updateChannel(currChannel);
    }

    if (previewMode !== isPreviewMode) {
      updatePreviewMode(isPreviewMode);
    }

    if (skip !== isSkipMode) {
      updateSkip(isSkipMode);
    }
  }, [
    channel,
    currChannel,
    isPreviewMode,
    isSkipMode,
    previewMode,
    skip,
    updateChannel,
    updatePreviewMode,
    updateSkip,
  ]);

  useEffect(() => {
    const fetchCourseInfo = async () => {
      if (!envDataInitialized) return;
      if (queryCourseId) {
        await updateCourseId(queryCourseId);
      }
    };
    fetchCourseInfo();
  }, [envDataInitialized, updateCourseId, courseId, queryCourseId]);

  useEffect(() => {
    updateShowLearningModeToggle(showLearningModeToggle);
  }, [showLearningModeToggle, updateShowLearningModeToggle]);

  useEffect(() => {
    normalizeLegacyListenModeInUrl({
      listenModeParam,
      urlModeParam,
    });
  }, [listenModeParam, urlModeParam]);

  useEffect(() => {
    if (
      classroomAccessCourseId !== storageCourseId &&
      canUseClassroomMode !== null
    ) {
      updateCanUseClassroomMode(null);
    }
  }, [
    canUseClassroomMode,
    classroomAccessCourseId,
    storageCourseId,
    updateCanUseClassroomMode,
  ]);

  useEffect(() => {
    if (!envDataInitialized || !storageCourseId) {
      setClassroomAccessCourseId(null);
      updateCanUseClassroomMode(null);
      return;
    }

    if (isPreviewMode) {
      setClassroomAccessCourseId(null);
      updateCanUseClassroomMode(null);
      return;
    }

    if (!isInitialized) {
      setClassroomAccessCourseId(storageCourseId);
      updateCanUseClassroomMode(null);
      return;
    }

    if (!isLoggedIn) {
      setClassroomAccessCourseId(storageCourseId);
      updateCanUseClassroomMode(false);
      return;
    }

    let canceled = false;
    setClassroomAccessCourseId(storageCourseId);
    updateCanUseClassroomMode(null);

    getClassroomAccessForCourse(storageCourseId)
      .then(canUseClassroom => {
        if (!canceled) {
          setClassroomAccessCourseId(storageCourseId);
          updateCanUseClassroomMode(canUseClassroom);
        }
      })
      .catch(() => {
        if (!canceled) {
          setClassroomAccessCourseId(storageCourseId);
          updateCanUseClassroomMode(null);
        }
      });

    return () => {
      canceled = true;
    };
  }, [
    envDataInitialized,
    isInitialized,
    isLoggedIn,
    isPreviewMode,
    storageCourseId,
    updateCanUseClassroomMode,
  ]);

  useEffect(() => {
    if (
      !storageCourseId ||
      initializedLearningModeStorageCoursesRef.current.has(storageCourseId)
    ) {
      return;
    }

    // URL overrides and preview routes never count as storage restoration.
    if (hasListenModeOverride || urlModeParam !== null || isPreviewMode) {
      initializedLearningModeStorageCoursesRef.current.add(storageCourseId);
      return;
    }

    const storedLearningMode = readLearningModeFromStorage(storageCourseId);
    if (!initialStoredLearningModesRef.current.has(storageCourseId)) {
      initialStoredLearningModesRef.current.set(
        storageCourseId,
        storedLearningMode,
      );
    }
    const initialStoredLearningMode =
      initialStoredLearningModesRef.current.get(storageCourseId) ?? null;

    // Capability data can arrive after the stored preference. Wait to classify
    // the analytics restoration, but reject it if an explicit selection changes
    // storage in the meantime.
    if (storedLearningMode !== initialStoredLearningMode) {
      initializedLearningModeStorageCoursesRef.current.add(storageCourseId);
      return;
    }
    if (
      (storedLearningMode === 'listen' && courseTtsEnabledForMode === null) ||
      (storedLearningMode === 'classroom' &&
        canUseClassroomModeForCourse === null)
    ) {
      return;
    }

    const resolvedLearningMode = resolveCourseLearningMode({
      courseTtsEnabled: courseTtsEnabledForMode,
      courseDefaultListenModeEnabled: courseDefaultListenModeEnabledForMode,
      canUseClassroomMode: canUseClassroomModeForCourse,
      hasListenModeOverride,
      listenModeParam,
      urlModeParam,
      storedLearningMode,
    });
    initializedLearningModeStorageCoursesRef.current.add(storageCourseId);

    if (
      storedLearningMode === null ||
      !shouldTrackLastLearningMode({
        previewMode: isPreviewMode,
        storedLearningMode,
        resolvedLearningMode,
      })
    ) {
      return;
    }
    void trackEvent(
      LAST_LEARNING_MODE_EVENT,
      buildLastLearningModeAnalytics({
        shifuBid: storageCourseId,
        outlineBid,
        learningMode: resolvedLearningMode,
      }),
    );
  }, [
    canUseClassroomModeForCourse,
    courseDefaultListenModeEnabledForMode,
    courseTtsEnabledForMode,
    hasListenModeOverride,
    isPreviewMode,
    listenModeParam,
    outlineBid,
    storageCourseId,
    trackEvent,
    urlModeParam,
  ]);

  useEffect(() => {
    const storedLearningMode = readLearningModeFromStorage(storageCourseId);
    const nextLearningMode = resolveCourseLearningMode({
      courseTtsEnabled: courseTtsEnabledForMode,
      courseDefaultListenModeEnabled: courseDefaultListenModeEnabledForMode,
      canUseClassroomMode: canUseClassroomModeForCourse,
      hasListenModeOverride,
      listenModeParam,
      urlModeParam,
      storedLearningMode,
    });
    const currentLearningMode = useSystemStore.getState().learningMode;

    if (currentLearningMode === nextLearningMode) {
      return;
    }

    updateLearningMode(nextLearningMode);
  }, [
    courseTtsEnabledForMode,
    courseDefaultListenModeEnabledForMode,
    canUseClassroomModeForCourse,
    hasListenModeOverride,
    listenModeParam,
    storageCourseId,
    updateLearningMode,
    urlModeParam,
  ]);

  useEffect(() => {
    if (!storageCourseId) {
      return;
    }

    const requestedMode =
      urlModeParam ??
      (listenModeParam === null ? null : listenModeParam ? 'listen' : 'read');
    if (requestedMode === null) {
      return;
    }
    if (requestedMode === 'listen' && !isCourseListenModeAvailable) {
      return;
    }
    if (
      requestedMode === 'classroom' &&
      canUseClassroomModeForCourse !== true
    ) {
      return;
    }

    if (readLearningModeFromStorage(storageCourseId) !== requestedMode) {
      // Persist the chosen mode. A fallback for this version must not replace it.
      writeLearningModeToStorage(storageCourseId, requestedMode);
    }
  }, [
    canUseClassroomModeForCourse,
    isCourseListenModeAvailable,
    listenModeParam,
    storageCourseId,
    urlModeParam,
  ]);

  useEffect(() => {
    let canceled = false;
    let retryTimeoutId: ReturnType<typeof setTimeout> | null = null;

    // The course store outlives this route. Clear the previous course's copy
    // before loading the next one so share surfaces never expose stale text.
    updateCourseDescription('');

    const fetchCourseInfo = async (attempt = 0) => {
      if (!envDataInitialized) return;
      if (storageCourseId) {
        const isRetry = attempt > 0;
        if (!isRetry) {
          updateIsCurrentUserCourseOwner(null);
          updateCourseSettings(null, {
            ttsEnabled: null,
            defaultListenModeEnabled: null,
          });
        }
        debugInfo('[course-info] request start', {
          courseId: storageCourseId,
          previewMode: isPreviewMode,
          attempt,
          path:
            typeof window !== 'undefined'
              ? `${window.location.pathname}${window.location.search}`
              : '',
        });
        try {
          const resp = await getCourseInfo(
            storageCourseId,
            isPreviewMode,
            isRetry
              ? {
                  skipErrorToast: true,
                }
              : undefined,
          );
          if (canceled) {
            return;
          }
          debugInfo('[course-info] request success', {
            courseId: storageCourseId,
            previewMode: isPreviewMode,
            courseName: resp.course_name,
            coursePrice: resp.course_price,
            ttsEnabled: resp.course_tts_enabled,
            defaultListenModeEnabled: resp.default_listen_mode_enabled,
          });
          setShowVip(resp.course_price > 0);
          updateCourseName(resp.course_name);
          updateCourseDescription(resp.course_desc ?? '');
          updateCourseAvatar(resp.course_avatar);
          updateCourseSettings(storageCourseId, {
            ttsEnabled: resp.course_tts_enabled ?? null,
            defaultListenModeEnabled: resp.default_listen_mode_enabled ?? null,
          });
          setCourseDictationEnabled(resp.course_dictation_enabled);
          setCourseDictationOpus(resp.course_dictation_opus);
          setLoadedCourseVersion(courseVersion);
          updateIsCurrentUserCourseOwner(resp.course_is_owner === true);
          if (isPreviewMode) {
            setClassroomAccessCourseId(storageCourseId);
            updateCanUseClassroomMode(true);
          }
          const titleSuffix = t('common.core.brandName');
          document.title = `${resp.course_name} - ${titleSuffix}`;
          const metaDescription = document.querySelector(
            'meta[name="description"]',
          );
          if (metaDescription) {
            metaDescription.setAttribute('content', resp.course_desc);
          } else {
            const newMetaDescription = document.createElement('meta');
            newMetaDescription.setAttribute('name', 'description');
            newMetaDescription.setAttribute('content', resp.course_desc);
            document.head.appendChild(newMetaDescription);
          }
          const metaKeywords = document.querySelector('meta[name="keywords"]');
          if (metaKeywords) {
            metaKeywords.setAttribute('content', resp.course_keywords);
          } else {
            const newMetaKeywords = document.createElement('meta');
            newMetaKeywords.setAttribute('name', 'keywords');
            newMetaKeywords.setAttribute('content', resp.course_keywords);
            document.head.appendChild(newMetaKeywords);
          }
        } catch (error) {
          const isCourseNotFound = Boolean(
            (error as { isCourseNotFound?: boolean })?.isCourseNotFound,
          );
          if (canceled) {
            return;
          }
          debugError('[course-info] request failed', {
            courseId: storageCourseId,
            previewMode: isPreviewMode,
            isCourseNotFound,
            errorMessage:
              error instanceof Error ? error.message : String(error),
            businessCode: (error as { code?: number | string })?.code ?? '',
            httpStatus: (error as { status?: number | string })?.status ?? '',
          });
          if (isCourseNotFound) {
            window.location.href = '/404';
            return;
          }
          if (isDefinitiveClassroomAccessDenial(error)) {
            debugWarn('[course-info] stop retry after access denial', {
              courseId: storageCourseId,
              attempt,
              error,
            });
            return;
          }

          // Keep users on page for transient failures instead of forcing 404.
          debugWarn('[course-info] skip 404 redirect for non-notfound error', {
            courseId: storageCourseId,
            attempt,
            error,
          });
          const retryDelay = Math.min(
            COURSE_INFO_RETRY_BASE_DELAY_MS * 2 ** Math.min(attempt, 4),
            COURSE_INFO_RETRY_MAX_DELAY_MS,
          );
          retryTimeoutId = setTimeout(() => {
            retryTimeoutId = null;
            if (!canceled) {
              void fetchCourseInfo(attempt + 1);
            }
          }, retryDelay);
          // TODO(lesson-mobile-404): sequence OAuth/checkWxcode/user init and course-info
          // requests to eliminate race windows on weak mobile networks.
        }
      }
    };
    fetchCourseInfo();
    return () => {
      canceled = true;
      if (retryTimeoutId !== null) {
        clearTimeout(retryTimeoutId);
      }
    };
  }, [
    courseVersion,
    storageCourseId,
    envDataInitialized,
    setShowVip,
    t,
    updateCourseName,
    updateCourseDescription,
    updateCourseAvatar,
    updateCourseSettings,
    updateIsCurrentUserCourseOwner,
    updateCanUseClassroomMode,
    isPreviewMode,
  ]);

  const userLanguage = userInfo?.language;

  useEffect(() => {
    if (!envDataInitialized) {
      return;
    }

    // FIX: if userLanguage is set, use userLanguage
    if (userLanguage) {
      i18n.changeLanguage(userLanguage);
      return;
    }

    i18n.changeLanguage(language);
    updateLanguage(language);
  }, [envDataInitialized, i18n, language, updateLanguage, userLanguage]);

  useEffect(() => {
    if (!envDataInitialized) return;
    if (!wechatAuthorization.ready) return;
    initUser();
  }, [envDataInitialized, wechatAuthorization.ready, initUser]);

  if (!queryStateReady) {
    return null;
  }

  return (
    <CourseWechatAuthorizationProvider value={wechatAuthorization}>
      <UserProvider key={courseVersion}>
        <DictationAvailability
          enabled={courseSettingsMatchStorage && courseDictationEnabled}
          opus={courseDictationOpus}
          onUnavailable={hideCourseDictation}
        >
          {children}
        </DictationAvailability>
      </UserProvider>
    </CourseWechatAuthorizationProvider>
  );
}
