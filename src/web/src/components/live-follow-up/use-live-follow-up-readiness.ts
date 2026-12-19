'use client';

import { useCallback, useEffect, useState } from 'react';
import {
  getLiveFollowUpReadiness,
  getLiveFollowUpOwner,
  LIVE_OWNER_CHANNEL,
  type LiveProvider,
} from '@/lib/live-voice-follow-up';

export type LiveReadinessState =
  | 'busy'
  | 'checking'
  | 'ready'
  | 'warming'
  | 'unavailable';

/** Probe only; never activates audio, requests permission, or mints credentials. */
export const useLiveFollowUpReadiness = (
  scope: string,
  provider?: LiveProvider,
  active = false,
) => {
  const [enabledScope, setEnabledScope] = useState<string | null>(null);
  const [revision, setRevision] = useState(0);
  const [snapshot, setSnapshot] = useState({
    scope,
    state: 'checking' as LiveReadinessState,
  });
  const prepare = useCallback(() => setEnabledScope(scope), [scope]);
  const updateReadiness = useCallback(
    (state: LiveReadinessState) => {
      // An inconclusive owner refresh cannot clear a confirmed busy panel.
      setSnapshot(previous =>
        previous.scope === scope &&
        previous.state === 'busy' &&
        state === 'checking'
          ? previous
          : { scope, state },
      );
    },
    [scope],
  );
  const refresh = useCallback(() => {
    updateReadiness('checking');
    setEnabledScope(scope);
    setRevision(value => value + 1);
  }, [scope, updateReadiness]);

  useEffect(() => {
    if (enabledScope !== scope || !scope || active) return;
    let disposed = false;
    let timer: ReturnType<typeof setTimeout> | undefined;
    let abort: AbortController | undefined;
    const probe = async () => {
      if (disposed || document.hidden) return;
      abort = new AbortController();
      const current = abort;
      const timeout = setTimeout(() => current.abort(), 5000);
      let delay = 30000;
      let ready = false;
      try {
        const result = await getLiveFollowUpReadiness(current.signal, provider);
        if (disposed || current.signal.aborted) return;
        ready = result.status === 'ready';
        let state: LiveReadinessState = ready
          ? 'ready'
          : result.status === 'warming'
            ? 'warming'
            : 'unavailable';
        if (ready && provider) {
          const owner = await getLiveFollowUpOwner(current.signal);
          if (disposed || current.signal.aborted) return;
          if (owner?.operation_status === 'pending') {
            state = 'busy';
            delay = owner.retry_after_ms ?? delay;
          } else if (owner?.operation_status === 'issued') {
            state = 'busy';
          } else if (
            owner?.operation_status !== 'missing' &&
            owner?.operation_status !== 'retired'
          ) {
            state = 'checking';
          }
        }
        updateReadiness(state);
        if (Number.isFinite(result.retry_after_ms))
          delay = Math.min(30000, Math.max(1000, result.retry_after_ms!));
      } catch {
        // Unknown ownership keeps Start gated until the next probe without
        // reporting a provider failure after its readiness check succeeded.
        if (!disposed && !document.hidden && abort === current)
          updateReadiness(ready ? 'checking' : 'unavailable');
      } finally {
        clearTimeout(timeout);
        if (abort === current) {
          abort = undefined;
          // Other devices cannot broadcast here. Reuse the readiness refresh
          // for them and for browsers without BroadcastChannel support.
          if (!disposed && !document.hidden && (!ready || provider))
            timer = setTimeout(probe, delay);
        }
      }
    };
    const visibility = () => {
      clearTimeout(timer);
      abort?.abort();
      abort = undefined;
      if (!document.hidden) void probe();
    };
    let channel: BroadcastChannel | undefined;
    if (provider) {
      try {
        channel = new BroadcastChannel(LIVE_OWNER_CHANNEL);
        channel.onmessage = visibility;
      } catch {
        /* Cross-device readiness checks still apply. */
      }
    }
    document.addEventListener('visibilitychange', visibility);
    void probe();
    return () => {
      channel?.close();
      disposed = true;
      clearTimeout(timer);
      abort?.abort();
      document.removeEventListener('visibilitychange', visibility);
    };
  }, [enabledScope, revision, scope, provider, active, updateReadiness]);

  return {
    readiness:
      snapshot.scope === scope ? snapshot.state : ('checking' as const),
    prepare,
    refresh,
  };
};
