import { useLayoutEffect, useRef } from 'react';
import { DictateButton, DictationBar } from './DictationBar';
import { useDictationEnabled } from './dictation-availability';
import { useDictation, type DictationInputProps } from './use-dictation';
import styles from './DictationBar.module.scss';

export function DictationInputAction(props: DictationInputProps) {
  const enabled = useDictationEnabled();
  return enabled && props.target.elementBid ? (
    <InputControls {...props} />
  ) : null;
}

function InputControls(props: DictationInputProps) {
  const button = useRef<HTMLButtonElement>(null);
  const dictation = useDictation(props);
  const active = dictation.phase !== 'idle';
  const wasActive = useRef(false);
  useLayoutEffect(() => {
    if (
      wasActive.current &&
      !active &&
      document.activeElement === document.body
    ) {
      button.current?.focus({ preventScroll: true });
    }
    wasActive.current = active;
  }, [active]);

  return (
    <span
      className={styles.controls}
      data-recording={active || undefined}
    >
      {active ? (
        <DictationBar dictation={dictation} />
      ) : (
        <DictateButton
          buttonRef={button}
          answer={dictation.isAnswer}
          start={dictation.start}
          disabled={props.disabled}
        />
      )}
    </span>
  );
}
