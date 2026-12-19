// Count the plain content the Live model receives, including JSON escaping
// inside the instruction. The data-channel envelope is transport metadata.
export async function buildGptUpdate(eventId: string, question: string) {
  const content = `The student typed ${JSON.stringify(question)}. Reply aloud now.`;
  // A BPE token contains at least one byte. Avoid loading the vocabulary
  // for short questions. Treat special-token strings as ordinary user text.
  if (new TextEncoder().encode(content).length > 500) {
    // A lazy chunk can fail in transit. Retry only the load, before dispatch.
    const loadEncoding = () => import('gpt-tokenizer/encoding/o200k_base');
    const { countTokens } = await loadEncoding().catch(loadEncoding);
    if (countTokens(content, { disallowedSpecial: new Set() }) > 500)
      return null;
  }
  return JSON.stringify({
    type: 'session.thinking.append',
    event_id: eventId,
    delegation_id: null,
    content,
  });
}
