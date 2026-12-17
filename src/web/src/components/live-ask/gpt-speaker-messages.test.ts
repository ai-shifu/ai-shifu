// Adapted from OpenAI Codex, Copyright 2025 OpenAI.
// SPDX-License-Identifier: Apache-2.0
// Source: e60b55735945164ca1680d3c9d94c7ed8fdce86b,
// codex-rs/core/src/realtime_history_tests.rs. Ported to Jest for the Live web adapter.

import { SpeakerMessages } from './gpt-speaker-messages';

it.each(['user', 'assistant'] as const)(
  'streams stable segments and finishes only the %s message',
  role => {
    const messages = new SpeakerMessages();
    const other = role === 'user' ? 'assistant' : 'user';
    const first = messages.start('user', 1, 0);
    const second = messages.start('assistant', 1, 1);
    const original = role === 'user' ? first : second;
    const ongoing = role === 'user' ? second : first;
    messages.append(original, 'A bunch of stuff');
    messages.append(ongoing, 'still speaking');
    expect(
      messages.finish(
        role,
        original.messageId,
        'A bunch of stuff, including coding.',
      ),
    ).toBe(original);
    expect(original.text).toBe('A bunch of stuff, including coding.');
    expect(messages.active[other]).toBe(ongoing);
    expect(ongoing.final).toBe(false);

    const repeated = messages.start(role, 2, 200);
    messages.append(repeated, 'A bunch of stuff');
    expect(
      messages.finish(role, original.messageId, original.text),
    ).toBeUndefined();
    expect(
      messages.finish(
        role,
        repeated.messageId,
        'a substantially different upstream revision',
      ),
    ).toBe(repeated);
    expect(repeated.final).toBe(true);
    expect(messages.active[role]).toBeUndefined();
    expect(messages.active[other]).toBe(ongoing);
    expect(ongoing.final).toBe(false);
    expect(repeated.messageId).not.toBe(original.messageId);
    expect(repeated.text).toBe('A bunch of stuff');
  },
);
