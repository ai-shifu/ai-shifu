import { useLayoutEffect, useRef } from 'react';
import type { InputActionProps } from 'markdown-flow-ui/renderer';
import type { DictationTarget } from '@/api/learning';
import { DictateButton, DictationBar } from './DictationBar';
import { useDictationEnabled } from './dictation-availability';
import { useDictation } from './use-dictation';
import styles from './DictationBar.module.scss';

type AnswerProps = InputActionProps & {
  mode: 'read' | 'listen';
  target: Omit<DictationTarget, 'inputKind'>;
  attachments: readonly string[];
};

export function LessonAnswerDictation(props: AnswerProps) {
  return useDictationEnabled() ? <AnswerControls {...props} /> : null;
}

function AnswerControls({
  mode,
  target,
  attachments,
  value,
  disabled,
  insertText,
}: AnswerProps) {
  const controls = useRef<HTMLSpanElement>(null);
  const dictation = useDictation({
    enabled: !disabled,
    getField: () => controls.current?.parentElement?.querySelector('textarea'),
    mode,
    target: { ...target, inputKind: 'interaction' },
    value,
    draftRevision: attachments,
    applyEdit: ({ replacement }) => insertText(replacement),
  });
  const active = dictation.phase !== 'idle';
  const { cancel } = dictation;
  const wasActive = useRef(false);

  useLayoutEffect(() => {
    if (!active) return;
    // Stop capture immediately on a choice change, before a late insertion
    // would be rejected by the renderer.
    const choices = controls.current?.closest('.multi-select-container');
    const onChoice = (event: Event) => {
      if (
        event.target instanceof HTMLInputElement &&
        event.target.type === 'checkbox'
      )
        cancel();
    };
    choices?.addEventListener('input', onChoice);
    return () => choices?.removeEventListener('input', onChoice);
  }, [active, cancel]);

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
          disabled={disabled}
        />
      )}
    </span>
  );
}
