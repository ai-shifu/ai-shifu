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

export default function ClassroomSessionBoundary({
  children,
}: {
  children: ReactNode;
}) {
  // The classroom can contain content before the user store initializes.
  const classroomToken = useRef(tokenTool.get().token || '');
  const [closed, setClosed] = useState(false);
  const reloading = useRef(false);

  useIsomorphicLayoutEffect(() => {
    if (closed) return;
    const sessionChanged = () =>
      (tokenTool.get().token || '') !== classroomToken.current;
    if (sessionChanged()) {
      setClosed(true);
      return;
    }
    const checkSession = () => {
      if (sessionChanged()) flushSync(() => setClosed(true));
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
      (previousSession, token) => {
        const previousToken = previousSession.token || '';
        if (
          previousToken === classroomToken.current &&
          (!previousToken || previousSession.faked)
        ) {
          classroomToken.current = token;
        } else {
          setClosed(true);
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
  }, [closed]);

  useEffect(() => () => useLessonRunContentStore.getState().clearAll(), []);

  useEffect(() => {
    if (!closed || reloading.current) return;
    reloading.current = true;
    // The previous classroom's history, stream, and print effects have unmounted.
    useLessonRunContentStore.getState().clearAll();
    window.location.reload();
  }, [closed]);

  return closed ? null : children;
}
