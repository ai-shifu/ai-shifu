import { GptLiveConnection } from './gpt-live-connection';

const setup = () => {
  const channel = {
    readyState: 'open',
    send: jest.fn(),
    onmessage: () => {},
    onclose: null as (() => void) | null,
    onerror: null as (() => void) | null,
  };
  Object.defineProperty(globalThis, 'RTCPeerConnection', {
    configurable: true,
    value: jest.fn(() => ({
      createDataChannel: () => channel,
      close: jest.fn(),
      connectionState: 'connected',
    })),
  });
  const updates: Array<{ role: string; text: string }> = [];
  let onPlayback: (active: boolean) => void = () => {};
  const audio = {
    connectPeer: (
      _peer: RTCPeerConnection,
      playback: (active: boolean) => void,
    ) => {
      onPlayback = playback;
      return () => {};
    },
    setPeerOutputMuted: jest.fn(),
  };
  const connection = new GptLiveConnection(
    audio as unknown as ConstructorParameters<typeof GptLiveConnection>[0],
    {
      ready: jest.fn(),
      failed: jest.fn(),
      active: () => true,
      update: update => updates.push({ role: update.role, text: update.text }),
      settled: jest.fn(),
      playback: jest.fn(),
    },
  );
  const receive = (
    type: string,
    delta = '',
    start_ms = 0,
    end_ms = start_ms + 100,
    client_event_id?: string,
  ) =>
    channel.onmessage(
      new MessageEvent('message', {
        data: JSON.stringify({
          type,
          delta,
          start_ms,
          end_ms,
          client_event_id,
        }),
      }),
    );
  return {
    audio,
    channel,
    connection,
    receive,
    updates,
    play: (active: boolean) => onPlayback(active),
  };
};

const assistantText = (updates: Array<{ role: string; text: string }>) =>
  updates
    .filter(update => update.role === 'assistant')
    .map(update => update.text);

describe('GPT Live caption boundaries', () => {
  const original = globalThis.RTCPeerConnection;

  afterEach(() => {
    Object.defineProperty(globalThis, 'RTCPeerConnection', {
      configurable: true,
      value: original,
    });
  });

  it('keeps a resumed answer that arrives before the learner caption', () => {
    const { audio, connection, receive, updates } = setup();
    receive('session.started');
    connection.submitText('Earlier question');
    receive('session.output_transcript.delta', 'Before pause.', 1000, 1100);

    connection.pauseOutput();
    connection.resumeOutput();
    receive(
      'session.output_transcript.delta',
      'Still the paused answer.',
      1200,
      1500,
    );
    receive('session.output_transcript.delta', 'Fresh answer.', 2300, 2600);
    expect(audio.setPeerOutputMuted).toHaveBeenLastCalledWith(true);
    expect(assistantText(updates)).not.toContain('Fresh answer.');

    receive('session.input_transcript.delta', 'New question', 1800, 2000);

    expect(assistantText(updates)).toContain('Fresh answer.');
    expect(assistantText(updates).join(' ')).not.toContain(
      'Still the paused answer.',
    );
    expect(audio.setPeerOutputMuted).toHaveBeenLastCalledWith(false);
    expect(connection.finishSession().at(-1)).toEqual(
      expect.objectContaining({
        userTranscript: 'New question',
        playedAnswerTranscript: 'Fresh answer.',
      }),
    );
  });

  it('keeps learner speech that began before the commentary acknowledgement', () => {
    const { channel, connection, receive, updates } = setup();
    receive('session.started');
    connection.submitText('Earlier question');
    receive('session.output_transcript.delta', 'Earlier answer.', 100, 400);
    expect(connection.sendText('Typed follow-up')).toBe(true);
    connection.submitText('Typed follow-up');
    const command = JSON.parse(channel.send.mock.calls.at(-1)![0] as string);

    receive('session.commentary.appended', '', 2000, 2000, command.event_id);
    receive(
      'session.input_transcript.delta',
      'spoken while waiting',
      1500,
      2300,
    );
    receive('session.output_transcript.delta', 'Old answer tail.', 1600, 1900);
    receive(
      'session.output_transcript.delta',
      'Answer to the typed question.',
      2200,
      2500,
    );

    expect(updates.map(update => update.text)).toContain(
      'spoken while waiting',
    );
    expect(assistantText(updates)).not.toContain('Old answer tail.');
    expect(assistantText(updates)).toContain('Answer to the typed question.');
  });

  it('does not save a quiet reply caption as the next typed answer', () => {
    const { audio, channel, connection, play, receive } = setup();
    receive('session.started');
    play(true);
    play(false);
    expect(connection.sendText('Typed question')).toBe(true);
    connection.submitText('Typed question');
    const command = JSON.parse(channel.send.mock.calls.at(-1)![0] as string);

    receive('session.output_transcript.delta', 'Old reply.', 100, 400);
    receive('session.commentary.appended', '', 500, 500, command.event_id);
    receive('session.output_transcript.delta', 'Old reply tail.', 400, 500);
    receive('session.output_transcript.delta', 'Typed answer.', 600, 900);

    expect(audio.setPeerOutputMuted).not.toHaveBeenCalled();
    expect(connection.finishSession()).toEqual([
      expect.objectContaining({
        userTranscript: 'Typed question',
        playedAnswerTranscript: 'Typed answer.',
      }),
    ]);
  });
});
