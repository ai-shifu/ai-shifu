import { ChatContentItemType, type ChatContentItem } from '@/types/chat-ui';
import {
  buildReadModeItemsWithAskState,
  isInCurrentReadBlock,
} from './read-mode-items';

describe('readModeItems', () => {
  it('includes sibling questions only when they share the current block', () => {
    const first = {
      type: ChatContentItemType.INTERACTION,
      element_bid: 'first',
      generated_block_bid: 'current',
    };
    const last = { ...first, element_bid: 'last' };
    expect(isInCurrentReadBlock(first, last)).toBe(true);
    expect(
      isInCurrentReadBlock({ ...first, generated_block_bid: 'older' }, last),
    ).toBe(false);
    expect(isInCurrentReadBlock(first, undefined)).toBe(false);
  });

  it('keeps only the latest answer eligible in history without block IDs', () => {
    const last = { type: ChatContentItemType.INTERACTION, element_bid: 'last' };
    expect(isInCurrentReadBlock(last, last)).toBe(true);
    expect(isInCurrentReadBlock({ ...last, element_bid: 'first' }, last)).toBe(
      false,
    );
  });

  it('converts finalized listen mode items into history-like read mode items', () => {
    const items: ChatContentItem[] = [
      {
        type: ChatContentItemType.CONTENT,
        element_bid: 'content-1',
        content: 'Finished text',
        element_type: 'text',
        shouldUseTypewriter: true,
        shouldRenderAsHistoryInReadMode: true,
      },
    ];

    const [readModeItem] = buildReadModeItemsWithAskState({
      items,
      askListByAnchorElementBid: {},
      mobileStyle: false,
    });

    expect(readModeItem?.isHistory).toBe(true);
    expect(readModeItem?.shouldUseTypewriter).toBe(false);
  });
});
