import {
  ChatContentItemType as T,
  type ChatContentItem,
} from '@/types/chat-ui';
import {
  classifyLearnerInteraction,
  requiresInteractionRewind,
  updateInteractionItems,
} from './chat-interaction-rewind';

const items: ChatContentItem[] = [
  { element_bid: 'intro', type: T.CONTENT, content: 'Explains purpose' },
  {
    element_bid: 'q1',
    type: T.INTERACTION,
    content: '?[%{{purpose}} A|B]',
    user_input: 'A',
  },
  {
    element_bid: 'q2',
    type: T.INTERACTION,
    content: '?[%{{purpose}} A|B]',
    user_input: 'A',
  },
  { element_bid: 'later', type: T.CONTENT, content: 'Old result' },
];

it('only treats unanswered questions in the active multi-question turn as siblings', () => {
  const first = { ...items[1], generated_block_bid: 'turn', user_input: '' };
  const last = { ...items[2], generated_block_bid: 'turn' };
  const classify = (list: ChatContentItem[]) =>
    classifyLearnerInteraction(
      list,
      'q1',
      { selectedValues: ['B'] },
      { isStreaming: false },
    );
  expect(classify([first, last])).toBe('answer-sibling');
  expect(classify([first, last, items[3]])).toBe('rewind');
  expect(classify([first, { ...last, generated_block_bid: 'later' }])).toBe(
    'rewind',
  );
  expect(classify([first])).toBe('continue');
  expect(classify([{ ...first, user_input: 'A' }, last])).toBe('rewind');
  expect(classify([{ ...first, user_input: 'B' }, last])).toBe('repeat');
});

it('only suppresses a multi-select repeat when the choice order matches', () => {
  const question = {
    ...items[1],
    user_input: JSON.stringify({ selectedValues: ['A', 'B'] }),
  };
  expect(
    classifyLearnerInteraction(
      [question],
      'q1',
      { selectedValues: ['A', 'B'] },
      {
        isStreaming: false,
      },
    ),
  ).toBe('repeat');
  expect(
    classifyLearnerInteraction(
      [question],
      'q1',
      { selectedValues: ['B', 'A'] },
      {
        isStreaming: false,
      },
    ),
  ).toBe('rewind');
});

it('allows a learner to remove a duplicate choice saved by an API client', () => {
  const question = {
    ...items[1],
    user_input: JSON.stringify({
      selectedValues: ['A', 'A'],
      inputText: 'Explanation',
    }),
  };
  expect(
    classifyLearnerInteraction(
      [question],
      'q1',
      { selectedValues: ['A'], inputText: 'Explanation' },
      { isStreaming: false },
    ),
  ).toBe('rewind');
});

it('keeps the exact question and prefix with repeated variable names', () => {
  const result = updateInteractionItems(
    items,
    { variableName: 'purpose', selectedValues: ['B'] },
    'q2',
    { truncateFollowingItems: true },
  );
  expect(result.index).toBe(2);
  expect(result.items).toEqual([
    items[0],
    items[1],
    { ...items[2], user_input: 'B', readonly: false },
  ]);
  expect(items[2].user_input).toBe('A');
});

it('uses exact element identity for controls without a variable', () => {
  const result = updateInteractionItems(
    items,
    { variableName: '', inputText: 'New answer' },
    'q1',
    { truncateFollowingItems: true },
  );
  expect(result.index).toBe(1);
  expect(result.items[1].user_input).toBe('New answer');
  expect(result.items[0]).toBe(items[0]);
});

it('does not match ambiguous variables or empty names when the anchor is missing', () => {
  for (const variableName of ['', 'purpose']) {
    expect(
      updateInteractionItems(
        items,
        { variableName, inputText: 'New' },
        'missing',
        { truncateFollowingItems: true },
      ),
    ).toEqual({ items, index: -1 });
  }
});

it('retains later controls when answering a pending queue without a rewind', () => {
  expect(
    updateInteractionItems(items, { selectedValues: ['B'] }, 'q1', {
      truncateFollowingItems: false,
    }).items,
  ).toHaveLength(4);
});

it('ignores helper rows when detecting an earlier answer and preserves helpers only when requested', () => {
  const helpers: ChatContentItem[] = [
    {
      element_bid: 'helper',
      parent_element_bid: 'q1',
      type: T.LIKE_STATUS,
      content: '',
    },
  ];
  const list = [...items.slice(0, 2), ...helpers];
  expect(requiresInteractionRewind(list, 'q1')).toBe(false);
  expect(requiresInteractionRewind(items, 'q1')).toBe(true);
  expect(
    updateInteractionItems(list, { selectedValues: ['B'] }, 'q1', {
      truncateFollowingItems: true,
      preserveHelpers: true,
    }).items.at(-1),
  ).toBe(helpers[0]);
  expect(
    updateInteractionItems(list, { selectedValues: ['B'] }, 'q1', {
      truncateFollowingItems: true,
    }).items,
  ).toHaveLength(2);
});

it('preserves helpers exactly once when they straddle a sibling question', () => {
  const helper = {
    element_bid: 'like',
    parent_element_bid: 'q1',
    type: T.LIKE_STATUS,
  };
  const ask = { element_bid: 'ask', parent_element_bid: 'q1', type: T.ASK };
  const result = updateInteractionItems(
    [
      { ...items[1], generated_block_bid: 'turn' },
      helper,
      { ...items[2], generated_block_bid: 'turn' },
      ask,
      items[3],
    ],
    { selectedValues: ['B'] },
    'q1',
    {
      truncateFollowingItems: true,
      preserveHelpers: true,
      preserveSiblingQuestions: true,
    },
  );
  expect(result.items.map(item => item.element_bid)).toEqual([
    'q1',
    'like',
    'q2',
    'ask',
  ]);
});

it('preserves the learner scan while Debug ignores business-error rows', () => {
  const list: ChatContentItem[] = [
    items[0],
    items[1],
    { element_bid: 'business-error', type: T.ERROR, content: 'Request failed' },
  ];
  expect(requiresInteractionRewind(list, 'q1')).toBe(true);
  expect(
    requiresInteractionRewind(list, 'q1', {
      isStreaming: false,
      content: { selectedValues: ['A'] },
    }),
  ).toBe(false);
  expect(requiresInteractionRewind([...list, items[3]], 'q1')).toBe(true);
});

it('recognizes an edited active answer before output and ignores duplicate submissions', () => {
  const list: ChatContentItem[] = [
    items[0],
    items[1],
    { element_bid: 'loading', type: T.CONTENT, content: '' },
  ];
  expect(
    requiresInteractionRewind(list, 'q1', {
      isStreaming: true,
      content: { selectedValues: ['B'] },
    }),
  ).toBe(true);
  expect(
    requiresInteractionRewind(list, 'q1', {
      isStreaming: true,
      content: { selectedValues: ['A'] },
    }),
  ).toBe(false);
  expect(
    requiresInteractionRewind(list, 'q1', {
      isStreaming: false,
      content: { selectedValues: ['B'] },
    }),
  ).toBe(false);
  const unanswered = [{ ...items[1], user_input: '' }];
  expect(
    requiresInteractionRewind(unanswered, 'q1', {
      isStreaming: true,
      content: { selectedValues: ['B'] },
    }),
  ).toBe(false);
});
