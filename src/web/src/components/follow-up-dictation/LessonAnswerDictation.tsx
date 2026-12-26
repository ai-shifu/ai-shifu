import {
  useEffect,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
  type RefObject,
} from 'react';
import { createPortal, flushSync } from 'react-dom';
import type { DictationTarget } from '@/api/learning';
import { DictateButton, DictationBar } from './DictationBar';
import { useDictationEnabled } from './dictation-availability';
import { useFollowUpDictation } from './use-follow-up-dictation';
import styles from './DictationBar.module.scss';

type AnswerProps = {
  mode: 'read' | 'listen';
  target: Omit<DictationTarget, 'inputKind'>;
  attachments: readonly string[];
  uploading: boolean;
};

// MarkdownFlow owns the draft and submit handlers. Its pinned renderer exposes
// the input group in the DOM but has no slot for a supplemental action.
export function LessonAnswerDictation({
  root,
  ...props
}: AnswerProps & { root: RefObject<HTMLElement | null> }) {
  const enabled = useDictationEnabled();
  const [field, setField] = useState<HTMLTextAreaElement | null>(null);
  const { mode } = props;

  useEffect(() => {
    const host = root.current;
    if (!host || !enabled) return;
    const sync = () => {
      const scope =
        mode === 'listen'
          ? host.querySelector('.slide-player__interaction-body')
          : host;
      setField(
        scope?.querySelector<HTMLTextAreaElement>(
          '.custom-variable-container [data-slot="input-group"] textarea[data-slot="input-group-control"]:enabled:not([readonly])',
        ) ?? null,
      );
    };
    sync();
    const observer = new MutationObserver(sync);
    observer.observe(host, {
      childList: true,
      subtree: true,
      attributes: true,
      attributeFilter: ['disabled', 'readonly'],
    });
    return () => observer.disconnect();
  }, [root, mode, enabled]);

  const group = field?.closest<HTMLElement>('[data-slot="input-group"]');
  if (!enabled || !field || !group || !field.isConnected) return null;
  return createPortal(
    <AnswerControls
      {...props}
      field={field}
      group={group}
    />,
    group,
  );
}

function AnswerControls({
  group,
  field,
  mode,
  target,
  attachments,
  uploading,
}: AnswerProps & {
  group: HTMLElement;
  field: HTMLTextAreaElement;
}) {
  const container = useMemo(() => ({ current: group }), [group]);
  const draftRevision = useMemo(
    () => ({ field, attachments }),
    [field, attachments],
  );
  const dictation = useFollowUpDictation({
    enabled: !uploading,
    container,
    mode,
    target: { ...target, inputKind: 'interaction' },
    draftRevision,
    onText: (draft, send) => {
      // Commit the renderer's controlled value before its Send handler reads
      // it. The original handler supplies choices, attachments and binding.
      field.setRangeText(draft, 0, field.value.length, 'end');
      flushSync(() =>
        field.dispatchEvent(new Event('input', { bubbles: true })),
      );
      if (!send || field.value !== draft || !field.isConnected) return;
      const submit =
        group.querySelector<HTMLButtonElement>(
          'textarea ~ button[data-size="icon-sm"]',
        ) ??
        group
          .closest('.multi-select-input-row')
          ?.querySelector<HTMLButtonElement>('.multi-select-confirm-button');
      submit?.click();
    },
  });
  const active = dictation.phase !== 'idle';
  const { cancel } = dictation;
  const controls = useRef<HTMLSpanElement>(null);
  const wasActive = useRef(false);

  useLayoutEffect(() => {
    if (active) {
      const interaction = field.closest('.custom-variable-container');
      // Choices stay available while recording. Changing one invalidates the
      // pending edit and keeps the renderer's new choice intact.
      const onDraftInput = (event: Event) => {
        if (
          event.target === field ||
          (event.target instanceof HTMLInputElement &&
            event.target.type === 'checkbox')
        ) {
          cancel();
        }
      };
      interaction?.addEventListener('input', onDraftInput);
      return () => interaction?.removeEventListener('input', onDraftInput);
    }
  }, [active, cancel, field]);

  useLayoutEffect(() => {
    if (
      wasActive.current &&
      !active &&
      document.activeElement === document.body
    ) {
      controls.current
        ?.querySelector<HTMLButtonElement>('[data-dictate-button]')
        ?.focus({ preventScroll: true });
    }
    wasActive.current = active;
  }, [active]);

  return (
    <span
      ref={controls}
      className={styles.answerControls}
      data-recording={active || undefined}
    >
      {active ? (
        <DictationBar dictation={dictation} />
      ) : (
        <DictateButton
          answer
          start={dictation.start}
          disabled={uploading}
        />
      )}
    </span>
  );
}
