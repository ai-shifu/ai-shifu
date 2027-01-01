import { createContext, useContext, useMemo, type ReactNode } from 'react';

type Availability = {
  enabled: boolean;
  items?: ReadonlyMap<string, { isCurrentAttempt?: boolean }>;
  onUnavailable?: () => void;
};

const DictationContext = createContext<Availability | null>(null);

export function DictationAvailability({
  enabled,
  items,
  onUnavailable,
  children,
}: Partial<Availability> & { children: ReactNode }) {
  const site = useContext(DictationContext);
  // A busy composer may temporarily suppress site-wide availability.
  const value = useMemo(
    () => ({
      enabled: site ? site.enabled && enabled !== false : enabled === true,
      items,
      onUnavailable: site?.onUnavailable ?? onUnavailable,
    }),
    [site, enabled, items, onUnavailable],
  );
  return (
    <DictationContext.Provider value={value}>
      {children}
    </DictationContext.Provider>
  );
}

export function useDictationEnabled(elementBid?: string) {
  const state = useContext(DictationContext);
  if (!state?.enabled) return false;
  return (
    !state.items ||
    (!!elementBid && state.items.get(elementBid)?.isCurrentAttempt === true)
  );
}

export function useDictationRejectionHandler() {
  return useContext(DictationContext)?.onUnavailable;
}
