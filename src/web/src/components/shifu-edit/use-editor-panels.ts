import {
  useCallback,
  useLayoutEffect,
  useRef,
  useState,
  useSyncExternalStore,
} from 'react';
import { useTracking } from '@/hooks/use-tracking';
import type { EditorPanel } from './EditorSidePanel';

export const PROMPT_DEFAULT_WIDTH = 900;
export const OUTLINE_DEFAULT_WIDTH = 256;

const compactQuery = `(width <= ${PROMPT_DEFAULT_WIDTH}px)`;
const splitQuery = `(width < ${PROMPT_DEFAULT_WIDTH + OUTLINE_DEFAULT_WIDTH}px)`;

function getLayout() {
  if (window.matchMedia?.(compactQuery).matches) return 'compact';
  if (window.matchMedia?.(splitQuery).matches) return 'split';
  return 'wide';
}

function subscribe(notify: () => void) {
  const queries = [compactQuery, splitQuery].map(query =>
    window.matchMedia?.(query),
  );
  queries.forEach(query => query?.addEventListener('change', notify));
  return () =>
    queries.forEach(query => query?.removeEventListener('change', notify));
}

export function useEditorPanels(hasCourse: boolean) {
  const { trackEvent } = useTracking();
  const layout = useSyncExternalStore(subscribe, getLayout, () => 'wide');
  // Resizing changes what fits, never the teacher's explicit choices.
  const [requested, setRequested] = useState({
    catalog: true,
    simulation: false,
  });
  const [overlay, setOverlay] = useState<EditorPanel | null>(null);
  const compact = layout === 'compact';
  const catalogOverlay =
    compact || (layout === 'split' && requested.simulation);
  const catalogOpen = catalogOverlay
    ? overlay === 'catalog'
    : requested.catalog;
  const simulationOpen = compact
    ? overlay === 'simulation'
    : requested.simulation;
  const activeOverlay = (overlay === 'catalog' ? catalogOverlay : compact)
    ? overlay
    : null;
  const opener = useRef<HTMLButtonElement | null>(null);
  const catalogToggle = useRef<HTMLButtonElement>(null);
  const simulationToggle = useRef<HTMLButtonElement>(null);

  useLayoutEffect(() => {
    // An overlay promoted to a dock must not reappear on the next resize.
    if (overlay && !activeOverlay) {
      setOverlay(null);
      // Keep focus in a prompt, answer or catalog field that is still visible.
      if (document.activeElement !== document.body) opener.current = null;
    }
    if (activeOverlay || !opener.current) return;
    const button = opener.current;
    opener.current = null;
    if (!button.disabled && button.isConnected)
      button.focus({ preventScroll: true });
    else simulationToggle.current?.focus({ preventScroll: true });
  }, [activeOverlay, overlay]);

  const closePanel = useCallback((panel: EditorPanel) => {
    setRequested(prev => (prev[panel] ? { ...prev, [panel]: false } : prev));
    setOverlay(prev => (prev === panel ? null : prev));
  }, []);

  function recordAction(
    name: string,
    fields: Record<string, string | boolean>,
  ) {
    if (!hasCourse) return;
    try {
      void Promise.resolve(trackEvent(name, fields)).catch(() => {});
    } catch {
      // Panel access remains available if tracking is unavailable.
    }
  }

  function dismissCatalogBackdrop() {
    closePanel('catalog');
    recordAction('creator_editor_catalog_backdrop_close', {});
  }

  function activatePanel(
    panel: EditorPanel,
    button: HTMLButtonElement,
    entry: 'panel_control' | 'debug' = 'panel_control',
  ) {
    const floating = panel === 'catalog' ? catalogOverlay : compact;
    const open = panel === 'catalog' ? catalogOpen : simulationOpen;
    const expanded = entry === 'debug' || !open;
    if (expanded) {
      setRequested(prev => ({ ...prev, [panel]: true }));
      setOverlay(floating ? panel : null);
      opener.current = floating ? button : null;
    } else {
      closePanel(panel);
    }
    if (compact) {
      if (expanded) recordAction('creator_editor_panel_open', { panel, entry });
      else recordAction('creator_editor_panel_fold', { panel });
    } else if (entry === 'panel_control') {
      recordAction('creator_editor_panel_toggle', {
        panel,
        expanded,
        presentation: floating ? 'overlay' : 'docked',
      });
    }
  }

  return {
    layout,
    catalogOverlay,
    catalogOpen,
    simulationOpen,
    activeOverlay,
    catalogToggle,
    simulationToggle,
    activatePanel,
    closePanel,
    dismissCatalogBackdrop,
  };
}
