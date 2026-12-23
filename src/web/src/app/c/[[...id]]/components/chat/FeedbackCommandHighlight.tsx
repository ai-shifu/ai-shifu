import { useLayoutEffect, useRef } from 'react';
import styles from './AskBlock.module.scss';

interface FeedbackCommandHighlightProps {
  command: string;
  draft: string;
  hint?: string;
  locale: string;
}

export default function FeedbackCommandHighlight({
  command,
  draft,
  hint,
  locale,
}: FeedbackCommandHighlightProps) {
  const mirrorRef = useRef<HTMLDivElement>(null);

  useLayoutEffect(() => {
    const mirror = mirrorRef.current;
    const composer = mirror?.parentElement;
    const textarea = composer?.querySelector('textarea');
    if (!mirror || !composer || !textarea) return;

    const syncScroll = () => {
      mirror.scrollTop = textarea.scrollTop;
      mirror.scrollLeft = textarea.scrollLeft;
    };
    const alignMirror = () => {
      const composerBounds = composer.getBoundingClientRect();
      const inputBounds = textarea.getBoundingClientRect();
      const inputStyle = getComputedStyle(textarea);
      // Attachments, translated controls, and the viewport can move the text area.
      Object.assign(mirror.style, {
        top: `${inputBounds.top - composerBounds.top + textarea.clientTop}px`,
        left: `${inputBounds.left - composerBounds.left + textarea.clientLeft}px`,
        width: `${textarea.clientWidth}px`,
        height: `${textarea.clientHeight}px`,
        color: inputStyle.color,
        direction: inputStyle.direction,
        font: inputStyle.font,
        letterSpacing: inputStyle.letterSpacing,
        padding: inputStyle.padding,
        tabSize: inputStyle.tabSize,
        textAlign: inputStyle.textAlign,
      });
      syncScroll();
    };

    alignMirror();
    const observer =
      typeof ResizeObserver === 'undefined'
        ? undefined
        : new ResizeObserver(alignMirror);
    observer?.observe(composer);
    observer?.observe(textarea);
    textarea.addEventListener('scroll', syncScroll);
    return () => {
      textarea.removeEventListener('scroll', syncScroll);
      observer?.disconnect();
    };
  }, [locale]);

  return (
    <div
      ref={mirrorRef}
      className={styles.feedbackMirror}
      aria-hidden='true'
    >
      {hint ? (
        <div className={styles.feedbackHintLine}>
          <span className={styles.reportCommand}>{command}</span>
          <span className={styles.feedbackPlaceholder}>{hint}</span>
        </div>
      ) : (
        <>
          <span className={styles.reportCommand}>{command}</span>
          {draft.slice(command.length)}
        </>
      )}
    </div>
  );
}
