'use client';

import { useEffect, useRef, useState, type ReactNode } from 'react';
import { flushSync } from 'react-dom';
import { useIsomorphicLayoutEffect } from 'react-use';
import {
  isSessionTokenStorageEvent,
  subscribeToLocalSessionTokenChanges,
  tokenTool,
} from '@/lib/shifu/token-storage';
import { useLessonRunContentStore } from '@/store/use-lesson-run-content-store';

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

  useIsomorphicLayoutEffect(() => {
    if (closeAction) return;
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
          // Same-tab recovery owns the sign-in redirect for this session.
          closeClassroom(
            navigationPending && previousToken === classroomToken.current
              ? 'await-navigation'
              : 'reload',
          );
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
