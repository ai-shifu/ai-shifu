import { createContext, useContext, useMemo, type ReactNode } from 'react';

type Availability = {
  enabled: boolean;
  opus: boolean;
  onUnavailable?: () => void;
};

const DictationContext = createContext<Availability | null>(null);

export function DictationAvailability({
  enabled,
  opus,
  onUnavailable,
  children,
}: {
  enabled?: boolean | null;
  opus?: boolean;
  onUnavailable?: () => void;
  children: ReactNode;
}) {
  const course = useContext(DictationContext);
  // A lesson can restrict course availability. A stale record cannot restore
  // the microphone after a configuration rejection on either input.
  const value = useMemo(
    () => ({
      enabled: course ? course.enabled && enabled !== false : enabled === true,
      opus: course ? course.opus && opus !== false : opus === true,
      onUnavailable: course?.onUnavailable ?? onUnavailable,
    }),
    [course, enabled, opus, onUnavailable],
  );
  return (
    <DictationContext.Provider value={value}>
      {children}
    </DictationContext.Provider>
  );
}

export function useDictationEnabled() {
  return useContext(DictationContext)?.enabled === true;
}

export function useDictationOpus() {
  return useContext(DictationContext)?.opus === true;
}

export function useDictationRejectionHandler() {
  return useContext(DictationContext)?.onUnavailable;
}
