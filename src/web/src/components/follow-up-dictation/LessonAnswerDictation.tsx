import { useEffect, useMemo, useState, type RefObject } from 'react';
import { createPortal, flushSync } from 'react-dom';
import type { DictationTarget } from '@/api/learning';
import { useDictationEnabled } from '@/components/follow-up-dictation/dictation-availability';
import { DictateButton, DictationBar } from './DictationBar';
import { useFollowUpDictation } from './use-follow-up-dictation';
import styles from './DictationBar.module.scss';

type AnswerProps = {
  mode: 'read' | 'listen';
  target: DictationTarget;
  uploading: boolean;
};

// MarkdownFlow owns the answer draft, binding, choices and images. It doesn't
// expose an action slot. Mount only our controls inside the existing group.
export function LessonAnswerDictation({
  root,
  ...props
}: AnswerProps & {
  root: RefObject<HTMLElement | null>;
}) {
  const enabled = useDictationEnabled();
  const [field, setField] = useState<HTMLTextAreaElement | null>(null);
  const { mode } = props;
  // The parent assigns the renderer root ref during its own layout pass.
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
          '.custom-variable-container [data-slot="input-group"] textarea[data-slot="input-group-control"]:enabled',
        ) ?? null,
      );
    };
    sync();
    // Slides can mount or replace their interaction after the shell renders.
    const changes = new MutationObserver(sync);
    changes.observe(host, {
      childList: true,
      subtree: true,
      attributes: true,
      attributeFilter: ['disabled'],
    });
    return () => changes.disconnect();
  }, [root, mode, enabled]);
  const group = field?.closest<HTMLElement>('[data-slot="input-group"]');
  if (!enabled || !field || !group) return null;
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
  uploading,
}: AnswerProps & {
  group: HTMLElement;
  field: HTMLTextAreaElement;
}) {
  const container = useMemo(() => ({ current: group }), [group]);
  const dictation = useFollowUpDictation({
    enabled: !uploading,
    container,
    mode,
    target: { ...target, inputKind: 'interaction' },
    onText: (draft, send) => {
      // Use the renderer’s own input and Send handlers, including validation.
      // Commit the input event before Send reads its controlled React value.
      field.setRangeText(draft, 0, field.value.length, 'end');
      flushSync(() =>
        field.dispatchEvent(new Event('input', { bubbles: true })),
      );
      if (send && field.value === draft && field.isConnected) {
        const submit =
          group.querySelector<HTMLButtonElement>(
            'textarea ~ button[data-size="icon-sm"]',
          ) ??
          group
            .closest('.multi-select-input-row')
            ?.querySelector<HTMLButtonElement>('.multi-select-confirm-button');
        submit?.click();
      }
    },
  });
  const active = dictation.phase !== 'idle';
  return (
    <span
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
