import { createContext, useContext, type ReactNode } from 'react';
import { useEnvStore } from '@/store/env-store';

const DictationEnabled = createContext<boolean | undefined>(undefined);

// A resumed lesson can have an older published model than the course page.
// Older servers only send the deployment flag in runtime configuration.
export function DictationAvailability({
  enabled,
  children,
}: {
  enabled?: boolean | null;
  children: ReactNode;
}) {
  const parent = useContext(DictationEnabled);
  return (
    <DictationEnabled.Provider value={enabled ?? parent}>
      {children}
    </DictationEnabled.Provider>
  );
}

export function useDictationEnabled() {
  const scoped = useContext(DictationEnabled);
  const deployment = useEnvStore(state => state.followUpDictationEnabled);
  return scoped ?? deployment;
}
