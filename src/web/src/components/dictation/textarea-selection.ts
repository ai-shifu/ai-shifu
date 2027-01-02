import type { InputSelection } from 'markdown-flow-ui/renderer';

// Live Ask owns a native textarea. Give it the same selection operations as MarkdownFlow.
export function textareaSelection(
  ref: React.RefObject<HTMLTextAreaElement | null>,
) {
  return {
    getSelection() {
      const field = ref.current;
      if (!field?.isConnected || field.disabled || field.readOnly) return null;
      return {
        start: field.selectionStart,
        end: field.selectionEnd,
        direction: field.selectionDirection,
        focused: field.matches(':focus'),
      };
    },
    setSelection({ start, end, direction }: InputSelection) {
      const field = ref.current;
      if (!field?.isConnected || field.disabled || field.readOnly) return false;
      field.setSelectionRange(start, end, direction);
      return true;
    },
  };
}
