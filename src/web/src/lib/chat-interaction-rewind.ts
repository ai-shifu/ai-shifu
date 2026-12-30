import type { OnSendContentParams } from 'markdown-flow-ui/renderer';
import { ChatContentItemType, type ChatContentItem } from '@/types/chat-ui';
import { resolveInteractionSubmission } from './interaction-user-input';

/** Rendering helpers do not advance the lesson's interaction position. */
const resolveLastActionableElement = (
  items: ChatContentItem[],
  lessonOnly = false,
) =>
  [...items]
    .reverse()
    .find(
      item =>
        item?.element_bid &&
        item.element_bid !== 'loading' &&
        (lessonOnly
          ? item.type === ChatContentItemType.CONTENT ||
            item.type === ChatContentItemType.INTERACTION
          : item.type !== ChatContentItemType.LIKE_STATUS &&
            item.type !== ChatContentItemType.ASK),
    );

/** Count answered siblings too, so the last pending answer keeps its identity. */
export const resolveSiblingBlockBid = (
  items: ChatContentItem[],
  elementBid?: string,
) => {
  const question = elementBid
    ? items.find(item => item.element_bid === elementBid)
    : resolveLastActionableElement(items, true);
  const blockBid = question?.generated_block_bid;
  if (!blockBid || question.type !== ChatContentItemType.INTERACTION) return;
  const hasSibling = items.some(
    item =>
      item.type === ChatContentItemType.INTERACTION &&
      item.generated_block_bid === blockBid &&
      item.element_bid &&
      item.element_bid !== question.element_bid,
  );
  return hasSibling ? blockBid : undefined;
};

export const requiresInteractionRewind = (
  items: ChatContentItem[],
  elementBid: string,
  debugRun?: { isStreaming: boolean; content: OnSendContentParams },
) => {
  // Keep the learner scan unchanged; Debug ignores non-lesson status rows.
  const last = resolveLastActionableElement(
    items,
    Boolean(debugRun),
  )?.element_bid;
  if (last && last !== elementBid) return true;
  if (!debugRun?.isStreaming) return false;
  const previousAnswer = items.find(
    item => item.element_bid === elementBid,
  )?.user_input;
  // Before the first output, the answered control is still the last item.
  // A changed answer replaces that run; an identical click remains blocked.
  return (
    Boolean(previousAnswer) &&
    previousAnswer !== resolveInteractionSubmission(debugRun.content).userInput
  );
};

/** Learner answers may be legacy text or structured defaults restored from history. */
export const classifyLearnerInteraction = (
  items: ChatContentItem[],
  elementBid: string,
  content: OnSendContentParams,
  {
    isStreaming,
    beforeSubmission,
  }: { isStreaming: boolean; beforeSubmission?: string },
): 'continue' | 'answer-sibling' | 'repeat' | 'rewind' => {
  const question = items.find(
    item =>
      item.element_bid === elementBid &&
      item.type === ChatContentItemType.INTERACTION,
  );
  const previous = beforeSubmission ?? question?.user_input;
  const submission = resolveInteractionSubmission(content);
  if (
    !previous?.trim() &&
    submission.values.length &&
    question?.generated_block_bid &&
    question.generated_block_bid === resolveSiblingBlockBid(items)
  ) {
    return 'answer-sibling';
  }
  if (previous?.trim() && submission.values.length) {
    let identical = previous.trim() === submission.userInput;
    try {
      const saved = JSON.parse(previous) as OnSendContentParams | null;
      if (saved && Array.isArray(saved.selectedValues)) {
        // History may contain duplicate choices from another client.
        const savedChoices = saved.selectedValues
          .map(value => `${value ?? ''}`.trim())
          .filter(Boolean);
        const oldValues = [
          ...savedChoices,
          ...resolveInteractionSubmission(saved).values.filter(
            value => !savedChoices.includes(value),
          ),
        ];
        identical =
          oldValues.length === submission.values.length &&
          oldValues.every((value, i) => value === submission.values[i]);
      }
    } catch {
      // Older lesson history stores the joined answer as plain text.
    }
    // An unconfirmed edit may already have changed the saved answer.
    if (identical && beforeSubmission === undefined) return 'repeat';
    if (!isStreaming) return 'rewind';
  }
  return requiresInteractionRewind(items, elementBid) ? 'rewind' : 'continue';
};

/** Both learner and Debug preserve the chosen control and replace its suffix. */
export const updateInteractionItems = (
  items: ChatContentItem[],
  content: OnSendContentParams,
  elementBid: string,
  {
    truncateFollowingItems,
    preserveHelpers = false,
    preserveSiblingQuestions = false,
  }: {
    truncateFollowingItems: boolean;
    preserveHelpers?: boolean;
    preserveSiblingQuestions?: boolean;
  },
): { items: ChatContentItem[]; index: number } => {
  const next = [...items];
  let index = next.findIndex(item => item.element_bid === elementBid);
  const variableName = content.variableName;
  if (index < 0 && variableName) {
    const matches = next.flatMap((item, i) =>
      item.content?.includes(variableName) ? [i] : [],
    );
    if (matches.length === 1) index = matches[0];
  }
  if (index < 0) return { items: next, index };
  next[index] = {
    ...next[index],
    readonly: false,
    user_input: resolveInteractionSubmission(content).userInput,
  };
  if (truncateFollowingItems) {
    // Rewinding an answer replaces subsequent turns. The other questions
    // were asked together, regardless of the order in which they were answered.
    let end = index;
    const blockBid = next[index].generated_block_bid;
    if (preserveSiblingQuestions && blockBid) {
      for (let i = next.length - 1; i > index; i--) {
        if (
          next[i].type === ChatContentItemType.INTERACTION &&
          next[i].generated_block_bid === blockBid
        ) {
          end = i;
          break;
        }
      }
    }
    const helpers = preserveHelpers
      ? next
          .slice(index + 1)
          .filter(
            item =>
              item.parent_element_bid === elementBid &&
              (item.type === ChatContentItemType.LIKE_STATUS ||
                item.type === ChatContentItemType.ASK),
          )
      : [];
    next.length = end + 1;
    next.push(...helpers);
  }
  return { items: next, index };
};
