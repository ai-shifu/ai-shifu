import { TextEncoder, TextDecoder } from 'node:util';
Object.assign(globalThis, { TextEncoder, TextDecoder });
import { buildGptUpdate } from './gpt-typed-question';

it('sends exactly 500 formatted tokens and replaces at 501', async () => {
  // o200k_base encodes each of these words as one token and the wrapper as nine.
  const question = ' apple'.repeat(491).trim();
  const update = await buildGptUpdate('question', question);
  expect(JSON.parse(update!)).toEqual({
    type: 'session.thinking.append',
    event_id: 'question',
    delegation_id: null,
    content: 'The student typed "' + question + '". Reply aloud now.',
  });
  expect(await buildGptUpdate('long', question + ' apple')).toBeNull();
});

it('includes the escaped multilingual text in the same measured string', async () => {
  const question = '你好\n"\\🙂<|endoftext|>';
  const parsed = JSON.parse((await buildGptUpdate('first', question))!);
  expect(parsed.content).toEqual(
    'The student typed "你好\\n\\"\\\\🙂<|endoftext|>". Reply aloud now.',
  );
  expect(await buildGptUpdate('next', question.repeat(80))).toBeNull();
});

it.each([1, 2])(
  'tries loading the tokenizer at most twice after %i failed loads',
  async failures => {
    const load = jest.fn(() => {
      if (load.mock.calls.length <= failures)
        throw new Error('Chunk load failed');
      return { countTokens: () => 501 };
    });
    jest.doMock('gpt-tokenizer/encoding/o200k_base', load);
    try {
      await jest.isolateModulesAsync(async () => {
        const { buildGptUpdate } = await import('./gpt-typed-question');
        const update = buildGptUpdate('send-once', ' apple'.repeat(500));
        if (failures === 1) await expect(update).resolves.toBeNull();
        else await expect(update).rejects.toThrow('Chunk load failed');
        expect(load).toHaveBeenCalledTimes(2);
      });
    } finally {
      jest.dontMock('gpt-tokenizer/encoding/o200k_base');
    }
  },
);
