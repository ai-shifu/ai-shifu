// Adapted from OpenAI Codex, Copyright 2025 OpenAI.
// SPDX-License-Identifier: Apache-2.0
// Source: e60b55735945164ca1680d3c9d94c7ed8fdce86b,
// codex-rs/core/src/realtime_history.rs. Ported to TypeScript; display order,
// speech timestamps, and the learner-first policy belong to the Live adapter.

export type SpeakerRole = 'user' | 'assistant';

export type SpeakerMessage = {
  messageId: string;
  role: SpeakerRole;
  turnIndex: number;
  start: number;
  text: string;
  final: boolean;
};

/** The active segment slots from Codex, with one independently owned ID per role. */
export class SpeakerMessages {
  readonly active: Partial<Record<SpeakerRole, SpeakerMessage>> = {};

  start(role: SpeakerRole, turnIndex: number, start: number): SpeakerMessage {
    // Codex's add_delta uses slot_mut(role).get_or_insert_with(...).
    return (this.active[role] ??= {
      messageId: Array.from(crypto.getRandomValues(new Uint8Array(16)), byte =>
        byte.toString(16).padStart(2, '0'),
      ).join(''),
      role,
      turnIndex,
      start,
      text: '',
      final: false,
    });
  }

  append(message: SpeakerMessage, delta: string) {
    if (message.final || this.active[message.role] !== message) return;
    message.text += delta;
  }

  finish(role: SpeakerRole, messageId: string, finalText?: string) {
    const message = this.active[role];
    if (message?.messageId !== messageId) return;

    // Codex's finish_transcript_frame takes only this role's slot and appends
    // the suffix after strip_prefix. Stale completions carry the previous ID.
    if (finalText?.startsWith(message.text)) {
      message.text += finalText.slice(message.text.length);
    }
    delete this.active[role];
    message.final = true;
    return message;
  }
}
