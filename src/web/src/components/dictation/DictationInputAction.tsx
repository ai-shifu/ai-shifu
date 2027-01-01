import { useLayoutEffect, useRef } from 'react';
import type { InputActionProps } from 'markdown-flow-ui/renderer';
import type { DictationTarget } from '@/api/learning';
import { DictateButton, DictationBar } from './DictationBar';
import { useDictationEnabled } from './dictation-availability';
import { useDictation } from './use-dictation';
import styles from './DictationBar.module.scss';

type Props = {
  target: Omit<DictationTarget, 'inputKind'>;
  attachments: readonly string[];
} & (
  | (InputActionProps & { mode: 'read' | 'listen' | 'text' })
  | {
      mode: 'live_voice';
      value: string;
      disabled: boolean;
      onValueChange: (draft: string) => void;
    }
);

export function DictationInputAction(props: Props) {
  const enabled = useDictationEnabled(props.target.elementBid);
  return enabled && props.target.elementBid ? (
    <InputControls {...props} />
  ) : null;
}

function InputControls(props: Props) {
  const { mode, target, attachments, value, disabled } = props;
  const answer = mode === 'read' || mode === 'listen';
  const controls = useRef<HTMLSpanElement>(null);
  const dictation = useDictation({
    enabled: !disabled,
    getField: () => controls.current?.parentElement?.querySelector('textarea'),
    mode,
    target: answer ? { ...target, inputKind: 'interaction' } : target,
    value,
    draftRevision: attachments,
    applyEdit: ({ draft, replacement }) =>
      props.mode === 'live_voice'
        ? props.onValueChange(draft)
        : props.insertText(replacement),
  });
  const active = dictation.phase !== 'idle';
  const { cancel } = dictation;
  const wasActive = useRef(false);

  useLayoutEffect(() => {
    if (!answer || !active) return;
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
  }, [active, answer, cancel]);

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
      className={styles.controls}
      data-recording={active || undefined}
    >
      {active ? (
        <DictationBar dictation={dictation} />
      ) : (
        <DictateButton
          answer={answer}
          start={dictation.start}
          disabled={disabled}
        />
      )}
    </span>
  );
}
