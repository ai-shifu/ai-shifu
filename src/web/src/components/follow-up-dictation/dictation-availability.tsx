import { createContext, useContext, type ReactNode } from 'react';

const DictationEnabled = createContext<boolean | undefined>(undefined);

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
  return useContext(DictationEnabled) === true;
}
