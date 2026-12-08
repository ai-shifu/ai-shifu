'use client';

import { useEffect, useRef, useState, type ReactNode } from 'react';
import { flushSync } from 'react-dom';
import { useIsomorphicLayoutEffect } from 'react-use';
import {
  getPendingClassroomSignIn,
  rememberClassroomSignIn,
} from '@/lib/shifu/classroom-sign-in';
import {
  isSessionTokenStorageEvent,
  subscribeToLocalSessionTokenChanges,
  tokenTool,
} from '@/lib/shifu/token-storage';
import { tracking } from '@/lib/tracking';
import { useLessonRunContentStore } from '@/store/use-lesson-run-content-store';
import { parseBooleanQueryParam } from './[[...id]]/components/learning-mode-url';

type CloseAction = 'reload' | 'await-navigation';

export default function ClassroomSessionBoundary({
  children,
}: {
  children: ReactNode;
}) {
  // The classroom can contain content before the user store initializes.
  const classroomToken = useRef(tokenTool.get().token || '');
  const [closeAction, setCloseAction] = useState<CloseAction | null>(null);
  const reloading = useRef(false);
  const resumingSignIn = useRef(false);

  useIsomorphicLayoutEffect(() => {
    if (closeAction === 'reload') return;
    const resumeSignIn = (
      returnPath: string,
      trigger: 'classroom_entry' | 'history_restore',
    ) => {
      if (resumingSignIn.current) return;
      resumingSignIn.current = true;
      const preview = new URLSearchParams(window.location.search).get(
        'preview',
      );
      if (!parseBooleanQueryParam(preview ?? undefined)) {
        try {
          void tracking('learner_classroom_sign_in_resumed', { trigger }).catch(
            () => {},
          );
        } catch {
          // Continue to sign-in if tracking is unavailable.
        }
      }
      window.location.replace(
        `/login?redirect=${encodeURIComponent(returnPath)}`,
      );
    };

    if (closeAction === 'await-navigation') {
      const restoreFromHistory = (event: PageTransitionEvent) => {
        if (!event.persisted) return;
        const returnPath = getPendingClassroomSignIn();
        if (returnPath) {
          resumeSignIn(returnPath, 'history_restore');
        } else {
          // A previously closed document cannot render under a new session.
          setCloseAction('reload');
        }
      };
      window.addEventListener('pageshow', restoreFromHistory);
      return () => window.removeEventListener('pageshow', restoreFromHistory);
    }

    const returnPath = getPendingClassroomSignIn();
    if (returnPath) {
      setCloseAction('await-navigation');
      resumeSignIn(returnPath, 'classroom_entry');
      return;
    }

    const closeClassroom = (action: CloseAction) => {
      setCloseAction(current => current ?? action);
    };
    const sessionChanged = () =>
      (tokenTool.get().token || '') !== classroomToken.current;
    if (sessionChanged()) {
      closeClassroom('reload');
      return;
    }
    const checkSession = () => {
      if (sessionChanged()) flushSync(() => closeClassroom('reload'));
    };
    const onStorage = (event: StorageEvent) => {
      if (isSessionTokenStorageEvent(event)) checkSession();
    };
    const onVisibilityChange = () => {
      if (document.visibilityState === 'visible') checkSession();
    };
    // A local guest can bootstrap, recover or sign in without leaving the
    // classroom. An account departure invalidates its private lesson state.
    const unsubscribe = subscribeToLocalSessionTokenChanges(
      (previousSession, token, navigationPending) => {
        const previousToken = previousSession.token || '';
        if (
          previousToken === classroomToken.current &&
          (!previousToken || previousSession.faked)
        ) {
          classroomToken.current = token;
        } else {
          // Same-tab recovery owns the first redirect. Remember it for a
          // subsequent refresh or history restore of this classroom.
          const recoveryWillNavigate =
            navigationPending && previousToken === classroomToken.current;
          if (recoveryWillNavigate) rememberClassroomSignIn();
          closeClassroom(recoveryWillNavigate ? 'await-navigation' : 'reload');
        }
      },
    );
    window.addEventListener('storage', onStorage);
    window.addEventListener('pageshow', checkSession);
    window.addEventListener('focus', checkSession);
    window.addEventListener('beforeprint', checkSession);
    document.addEventListener('visibilitychange', onVisibilityChange);
    return () => {
      unsubscribe();
      window.removeEventListener('storage', onStorage);
      window.removeEventListener('pageshow', checkSession);
      window.removeEventListener('focus', checkSession);
      window.removeEventListener('beforeprint', checkSession);
      document.removeEventListener('visibilitychange', onVisibilityChange);
    };
  }, [closeAction]);

  useEffect(() => () => useLessonRunContentStore.getState().clearAll(), []);

  useEffect(() => {
    if (!closeAction || reloading.current) return;
    // The previous classroom's history, stream, and print effects have unmounted.
    useLessonRunContentStore.getState().clearAll();
    if (closeAction === 'reload') {
      reloading.current = true;
      window.location.reload();
    }
  }, [closeAction]);

  return closeAction ? null : children;
}
