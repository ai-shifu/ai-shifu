import { createContext, useContext, useMemo, type ReactNode } from 'react';

type Availability = {
  enabled: boolean;
  onUnavailable?: () => void;
};

const DictationContext = createContext<Availability | null>(null);

export function DictationAvailability({
  enabled,
  onUnavailable,
  children,
}: {
  enabled?: boolean | null;
  onUnavailable?: () => void;
  children: ReactNode;
}) {
  const course = useContext(DictationContext);
  // A lesson can restrict course availability. A stale record cannot restore
  // the microphone after a configuration rejection on either input.
  const value = useMemo(
    () => ({
      enabled: course ? course.enabled && enabled !== false : enabled === true,
      onUnavailable: course?.onUnavailable ?? onUnavailable,
    }),
    [course, enabled, onUnavailable],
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

export function useDictationRejectionHandler() {
  return useContext(DictationContext)?.onUnavailable;
}
