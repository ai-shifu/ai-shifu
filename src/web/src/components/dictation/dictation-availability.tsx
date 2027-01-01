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
  const site = useContext(DictationContext);
  // A busy composer may temporarily suppress site-wide availability.
  const value = useMemo(
    () => ({
      enabled: site ? site.enabled && enabled !== false : enabled === true,
      onUnavailable: site?.onUnavailable ?? onUnavailable,
    }),
    [site, enabled, onUnavailable],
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
