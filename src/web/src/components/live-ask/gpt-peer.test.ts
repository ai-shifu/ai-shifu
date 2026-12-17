import { GptPeer } from './gpt-peer';
import { GptTranscript } from './gpt-transcript';

const browser = {
  RTCPeerConnection: window.RTCPeerConnection,
  AudioContext: window.AudioContext,
};

afterEach(() => {
  Object.assign(window, browser);
});

it.each(['failed', 'closed'])(
  'keeps the same GPT peer through a transient disconnection until %s',
  terminal => {
    const rtc = {
      createDataChannel: () => ({ close: jest.fn() }),
      connectionState: 'connected',
      onconnectionstatechange: jest.fn(),
      close: jest.fn(),
    };
    const connect = jest.fn(() => rtc);
    Object.assign(window, {
      RTCPeerConnection: connect,
      AudioContext: jest.fn(() => ({
        createGain: () => ({ gain: { value: 1 }, connect: jest.fn() }),
        close: async () => {},
      })),
    });
    const fail = jest.fn();
    const peer = new GptPeer(
      new GptTranscript(jest.fn(), jest.fn()),
      jest.fn(),
      fail,
    );
    const transition = (state: string) => {
      rtc.connectionState = state;
      rtc.onconnectionstatechange();
    };
    transition('disconnected');
    transition('connected');
    expect(fail).not.toHaveBeenCalled();
    expect(connect).toHaveBeenCalledTimes(1);

    transition(terminal);
    expect(fail).toHaveBeenCalledTimes(1);
    peer.close();
    transition('closed');
    expect(fail).toHaveBeenCalledTimes(1);
  },
);

type AudioTrack = {
  kind: string;
  readyState: string;
  enabled: boolean;
  level: number;
};

function createTransport() {
  const channel = {
    close: jest.fn(() => {
      channel.readyState = 'closed';
      channel.onclose?.();
    }),
    send: jest.fn(),
    onmessage: undefined as ((message: { data: string }) => void) | undefined,
    onclose: undefined as (() => void) | undefined,
    readyState: 'open',
  };
  const sender = {
    track: undefined as AudioTrack | undefined,
    replaceTrack: jest.fn(),
  };
  sender.replaceTrack.mockImplementation(async (track: AudioTrack) => {
    sender.track = track;
  });
  const rtc = {
    addTransceiver: jest.fn((track: AudioTrack) => {
      sender.track = track;
      return { sender };
    }),
    createDataChannel: () => channel,
    createOffer: async () => ({ type: 'offer', sdp: 'offer' }),
    setLocalDescription: jest.fn(),
    iceGatheringState: 'complete',
    localDescription: { sdp: 'offer' },
    close: jest.fn(),
    ontrack: undefined as ((event: { track: AudioTrack }) => void) | undefined,
  };
  const provider = (event: object) =>
    channel.onmessage!({ data: JSON.stringify(event) });
  return { rtc, channel, sender, provider };
}

function createSilentInput() {
  const track = {
    kind: 'audio',
    readyState: 'live',
    enabled: true,
    level: 0,
    stop: jest.fn(),
  };
  const destination = {
    stream: { getAudioTracks: () => [track] },
    channelCount: 2,
  };
  const source = {
    offset: { value: 1 },
    connect: jest.fn(),
    start: jest.fn(),
    stop: jest.fn(),
    disconnect: jest.fn(),
  };
  return {
    track,
    source,
    destination,
    contextMethods: {
      createConstantSource: jest.fn(() => source),
      createMediaStreamDestination: jest.fn(() => destination),
    },
  };
}

it.each(['rejected', 'still suspended', 'pending'])(
  'keeps a paused typed peer fenced when audio restoration is %s',
  async outcome => {
    jest.useFakeTimers();
    const { rtc, channel, provider, sender } = createTransport();
    const silence = createSilentInput();
    const speaker = { gain: { value: 0 }, connect: jest.fn() };
    const context = {
      state: 'running',
      createGain: () => speaker,
      resume: jest.fn().mockResolvedValue(undefined),
      close: async () => {},
      ...silence.contextMethods,
    };
    Object.assign(window, {
      RTCPeerConnection: jest.fn(() => rtc),
      AudioContext: jest.fn(() => context),
    });
    const failure = jest.fn();
    const peer = new GptPeer(
      new GptTranscript(jest.fn(), jest.fn()),
      jest.fn(),
      failure,
    );
    try {
      await peer.offer();
      provider({ type: 'session.started' });
      peer.pause();
      context.state = 'suspended';
      if (outcome === 'rejected')
        context.resume.mockRejectedValueOnce(new Error('Audio blocked'));
      if (outcome === 'pending')
        context.resume.mockReturnValueOnce(new Promise<void>(() => {}));

      const restoration = peer.resumeAudio();
      if (outcome === 'pending') await jest.runOnlyPendingTimersAsync();
      await expect(restoration).resolves.toBe(false);
      expect(speaker.gain.value).toBe(0);
      expect(() => peer.sendTyped('{}', 'first', 'Question')).toThrow(
        'Send unavailable',
      );
      expect(channel.send).not.toHaveBeenCalled();
      expect(failure).not.toHaveBeenCalled();

      context.resume.mockImplementationOnce(async () => {
        context.state = 'running';
      });
      await expect(peer.resumeAudio()).resolves.toBe(true);
      expect(speaker.gain.value).toBe(0);
      peer.activate(false);
      peer.sendTyped('{}', 'second', 'Question');
      expect(sender.track).toBe(silence.track);
      expect(peer.hasMicrophone).toBe(false);
      expect(channel.send).toHaveBeenCalledTimes(1);
    } finally {
      peer.close();
      jest.useRealTimers();
    }
  },
);

it.each(['before', 'after'])(
  'discards a superseded permission result granted %s the next microphone attaches',
  async grantTiming => {
    const { rtc, sender, provider } = createTransport();
    const silence = createSilentInput();
    Object.assign(window, {
      RTCPeerConnection: jest.fn(() => rtc),
      AudioContext: jest.fn(() => ({
        state: 'running',
        sampleRate: 48_000,
        createGain: () => ({ gain: { value: 0 }, connect: jest.fn() }),
        createAnalyser: () => ({ getFloatTimeDomainData: jest.fn() }),
        createMediaStreamSource: () => ({
          connect: jest.fn(),
          disconnect: jest.fn(),
        }),
        resume: async () => {},
        close: async () => {},
        ...silence.contextMethods,
      })),
    });
    const old = { ...silence.track, stop: jest.fn() };
    const next = { ...silence.track, stop: jest.fn() };
    const stream = (track: typeof old) => ({
      getTracks: () => [track],
      getAudioTracks: () => [track],
    });
    let grant!: (value: ReturnType<typeof stream>) => void;
    const permission = new Promise<ReturnType<typeof stream>>(resolve => {
      grant = resolve;
    });
    const originalMediaDevices = Object.getOwnPropertyDescriptor(
      navigator,
      'mediaDevices',
    );
    Object.defineProperty(navigator, 'mediaDevices', {
      configurable: true,
      value: {
        getUserMedia: jest
          .fn()
          .mockReturnValueOnce(permission)
          .mockResolvedValueOnce(stream(next)),
      },
    });
    const peer = new GptPeer(
      new GptTranscript(jest.fn(), jest.fn()),
      jest.fn(),
      jest.fn(),
    );
    try {
      await peer.offer();
      provider({ type: 'session.started' });
      peer.pause();
      const obsolete = peer.capture();
      await peer.releaseMicrophone();
      peer.activate(false);
      expect(sender.track).toBe(silence.track);
      expect(peer.hasMicrophone).toBe(false);
      if (grantTiming === 'after') await peer.capture();

      grant(stream(old));
      await expect(obsolete).rejects.toMatchObject({ name: 'NotFoundError' });
      expect(old.stop).toHaveBeenCalledTimes(1);
      expect(sender.replaceTrack).not.toHaveBeenCalledWith(old);
      if (grantTiming === 'before') {
        expect(sender.track).toBe(silence.track);
        expect(peer.hasMicrophone).toBe(false);
        await peer.capture();
      }
      expect(sender.track).toBe(next);
      expect(peer.hasMicrophone).toBe(true);
      expect(next.stop).not.toHaveBeenCalled();
      peer.activate();
      expect(next.enabled).toBe(true);
    } finally {
      peer.close();
      if (originalMediaDevices)
        Object.defineProperty(navigator, 'mediaDevices', originalMediaDevices);
      else Reflect.deleteProperty(navigator, 'mediaDevices');
    }
  },
);

it('starts and submits typed questions with no microphone and correlates delivery by request', async () => {
  const {
    channel: { send: sent },
    rtc,
    sender,
    provider,
  } = createTransport();
  const silence = createSilentInput();
  Object.assign(window, {
    RTCPeerConnection: jest.fn(() => rtc),
    AudioContext: jest.fn(() => ({
      state: 'running',
      createGain: () => ({ gain: { value: 1 }, connect: jest.fn() }),
      resume: async () => {},
      close: async () => {},
      ...silence.contextMethods,
    })),
  });
  const show = jest.fn();
  const failure = jest.fn();
  const onTypedReceipt = jest.fn();
  const onTypedError = jest.fn();
  const peer = new GptPeer(
    new GptTranscript(show, jest.fn()),
    jest.fn(),
    failure,
    { onTypedReceipt, onTypedError },
  );
  expect(await peer.offer()).toBe('offer');
  expect(rtc.addTransceiver).toHaveBeenCalledWith(silence.track, {
    direction: 'sendrecv',
  });
  expect(sender.track).toBe(silence.track);
  expect(silence.source.offset.value).toBe(0);
  expect(silence.source.connect).toHaveBeenCalledWith(silence.destination);
  expect(silence.source.start).toHaveBeenCalledTimes(1);
  expect(sender.replaceTrack).not.toHaveBeenCalled();
  provider({ type: 'session.started' });
  peer.activate(false);
  expect(peer.hasMicrophone).toBe(false);
  peer.registerTyped('initial', 'My first question');
  expect(sent).not.toHaveBeenCalled();
  provider({ type: 'session.thinking.appended', client_event_id: 'initial' });
  expect(onTypedReceipt).not.toHaveBeenCalled();
  const wire = JSON.stringify({
    type: 'session.thinking.append',
    event_id: 'next',
    delegation_id: null,
    content: 'Next question. Reply aloud now.',
  });
  sent.mockImplementationOnce(() => {
    throw new Error('disconnected');
  });
  expect(() => peer.sendTyped(wire, 'next', 'Next question')).toThrow(
    'disconnected',
  );
  expect(show.mock.calls.map(([message]) => message.text)).toEqual([
    'My first question',
  ]);
  peer.sendTyped(wire, 'next', 'Next question');
  peer.sendTyped(wire, 'next', 'Next question');
  provider({ type: 'session.thinking.appended', client_event_id: 'next' });
  provider({ type: 'session.thinking.appended', client_event_id: 'next' });
  provider({ type: 'error', error: { client_event_id: 'stale' } });
  provider({ type: 'error', error: { client_event_id: 'next' } });
  expect(onTypedError).not.toHaveBeenCalled();
  peer.sendTyped(
    wire.replace('"next"', '"rejected"'),
    'rejected',
    'A rejected question',
  );
  peer.sendTyped(
    wire.replace('"next"', '"latest"'),
    'latest',
    'Latest question',
  );
  provider({ type: 'error', error: { client_event_id: 'rejected' } });
  provider({ type: 'error', error: { client_event_id: 'rejected' } });
  provider({ type: 'session.thinking.appended', client_event_id: 'rejected' });
  expect(failure).not.toHaveBeenCalled();
  expect(onTypedReceipt).toHaveBeenCalledTimes(1);
  expect(onTypedError).toHaveBeenCalledTimes(1);
  expect(onTypedError).toHaveBeenCalledWith('rejected');
  expect(sent).toHaveBeenCalledTimes(4);
  expect(show.mock.calls.map(([message]) => message.text)).toEqual([
    'My first question',
    'Next question',
    'A rejected question',
    'Latest question',
  ]);
  peer.close();
  expect(silence.track.stop).toHaveBeenCalledTimes(1);
  expect(silence.source.stop).toHaveBeenCalledTimes(1);
  expect(silence.source.disconnect).toHaveBeenCalledTimes(1);
});

it('drains old audio independently of the receipt and keeps an enabled microphone across Send', async () => {
  let now = 0;
  let nextFrame: FrameRequestCallback | undefined;
  const clock = jest.spyOn(performance, 'now').mockImplementation(() => now);
  const animation = jest
    .spyOn(window, 'requestAnimationFrame')
    .mockImplementation(frame => {
      nextFrame = frame;
      return 1;
    });
  const decoder = jest
    .spyOn(window.HTMLMediaElement.prototype, 'play')
    .mockResolvedValue();
  const output = { kind: 'audio', readyState: 'live', enabled: true, level: 0 };
  const clone = { ...output, stop: jest.fn() };
  const microphone = {
    ...output,
    stop: jest.fn(),
    clone: jest.fn(() => clone),
  };
  const originalStream = window.MediaStream;
  const originalMediaDevices = Object.getOwnPropertyDescriptor(
    navigator,
    'mediaDevices',
  );
  class Stream {
    constructor(readonly tracks: Array<typeof output>) {}
    getTracks() {
      return this.tracks;
    }
    getAudioTracks() {
      return this.tracks;
    }
  }
  const { rtc, channel, sender, provider } = createTransport();
  const successor = createTransport();
  const silence = createSilentInput();
  const successorSilence = createSilentInput();
  const speaker = { gain: { value: 0 }, connect: jest.fn() };
  const successorSpeaker = { gain: { value: 0 }, connect: jest.fn() };
  const createContext = (
    gain: typeof speaker,
    silentInput: typeof silence,
  ) => ({
    sampleRate: 48_000,
    state: 'running',
    createGain: () => gain,
    createAnalyser: () => ({
      fftSize: 0,
      getFloatTimeDomainData: jest.fn(),
    }),
    createMediaStreamSource: ({ tracks }: Stream) => ({
      connect: (node: {
        getFloatTimeDomainData?: (data: Float32Array) => void;
      }) => {
        if (node.getFloatTimeDomainData) {
          node.getFloatTimeDomainData = data =>
            data.fill(tracks[0].enabled ? tracks[0].level : 0);
        }
      },
      disconnect: jest.fn(),
    }),
    resume: async () => {},
    close: async () => {},
    ...silentInput.contextMethods,
  });
  Object.assign(window, {
    MediaStream: Stream,
    RTCPeerConnection: jest
      .fn()
      .mockReturnValueOnce(rtc)
      .mockReturnValueOnce(successor.rtc),
    AudioContext: jest
      .fn()
      .mockImplementationOnce(() => createContext(speaker, silence))
      .mockImplementationOnce(() =>
        createContext(successorSpeaker, successorSilence),
      ),
  });
  const getUserMedia = jest.fn(async () => new Stream([microphone]));
  Object.defineProperty(navigator, 'mediaDevices', {
    configurable: true,
    value: { getUserMedia },
  });

  const onAudibleReply = jest.fn();
  const onSpokenQuestion = jest.fn();
  const transcript = new GptTranscript(jest.fn(), jest.fn());
  const onMuteChanged = jest.spyOn(transcript, 'onMuteChanged');
  const peer = new GptPeer(transcript, jest.fn(), jest.fn(), {
    onAudibleReply,
    onSpokenQuestion,
  });
  const frame = (at: number) => {
    now = at;
    nextFrame?.(at);
  };
  let replacement: GptPeer | undefined;
  try {
    await peer.offer();
    rtc.ontrack!({ track: output });
    provider({ type: 'session.started' });
    peer.activate(false);
    peer.registerTyped('initial', 'Say something.');
    output.level = 0.4;
    frame(20);
    expect(onAudibleReply).toHaveBeenLastCalledWith('initial');
    expect(peer.audibleNow).toBe(true);
    expect(getUserMedia).not.toHaveBeenCalled();

    getUserMedia.mockRejectedValueOnce(
      new DOMException('Denied', 'NotAllowedError'),
    );
    await expect(peer.capture()).rejects.toMatchObject({
      name: 'NotAllowedError',
    });
    expect(peer.audibleNow).toBe(true);
    expect(peer.hasMicrophone).toBe(false);
    expect(sender.track).toBe(silence.track);

    await peer.capture();
    peer.activate();
    expect(sender.replaceTrack).toHaveBeenCalledWith(microphone);
    expect(microphone.enabled).toBe(true);
    frame(40);
    expect(peer.audibleNow).toBe(true);
    expect(peer.toggle()).toBe(true);
    expect(microphone.enabled).toBe(false);
    expect(peer.audibleNow).toBe(true);
    expect(onMuteChanged).toHaveBeenLastCalledWith(true, 40);
    expect(peer.toggle()).toBe(false);
    expect(microphone.enabled).toBe(true);
    expect(onMuteChanged).toHaveBeenLastCalledWith(false, 40);
    expect(channel.send).not.toHaveBeenCalled();

    provider({
      type: 'session.output_transcript.delta',
      delta: 'Old answer, including its queued continuation.',
      start_ms: 0,
      end_ms: 1030,
    });
    peer.sendTyped('{}', 'follow-up', 'Say the next thing.');
    // Queued analyser windows can still contain sound from before Send.
    microphone.level = 0.3;
    frame(50);
    frame(70);
    microphone.level = 0;
    expect(onSpokenQuestion).not.toHaveBeenCalled();
    expect(microphone.enabled).toBe(true);
    expect(peer.audibleNow).toBe(false);
    expect(speaker.gain.value).toBe(0);
    provider({
      type: 'session.thinking.appended',
      client_event_id: 'follow-up',
    });
    for (let at = 80; at <= 500; at += 20) frame(at);
    expect(onAudibleReply).toHaveBeenCalledTimes(1);
    expect(peer.audibleNow).toBe(false);

    output.level = 0;
    for (let at = 520; at <= 760; at += 20) frame(at);
    output.level = 0.4;
    for (let at = 780; at <= 980; at += 20) frame(at);
    expect(peer.audibleNow).toBe(false);
    expect(onAudibleReply).toHaveBeenCalledTimes(1);

    output.level = 0;
    for (let at = 1000; at <= 1080; at += 20) frame(at);
    output.level = 0.4;
    frame(1100);
    expect(peer.audibleNow).toBe(true);
    expect(onAudibleReply).toHaveBeenCalledTimes(2);
    expect(onAudibleReply).toHaveBeenLastCalledWith('follow-up');

    output.level = 0;
    frame(1120);
    microphone.level = 0.3;
    frame(1140);
    provider({
      type: 'session.input_transcript.delta',
      delta: 'I was saying',
      start_ms: 1130,
      end_ms: 1150,
    });
    frame(1160);
    peer.sendTyped('{}', 'switch', 'Switch to typing.');
    frame(1180);
    provider({
      type: 'session.input_transcript.delta',
      delta: ' more words from the same breath',
      start_ms: 1170,
      end_ms: 1210,
    });
    expect(transcript.visibleMessages()).toEqual([
      { role: 'user', text: 'Switch to typing.' },
    ]);
    microphone.level = 0;
    for (let at = 1220; at <= 1360; at += 20) frame(at);
    microphone.level = 0.3;
    frame(1380);
    provider({
      type: 'session.input_transcript.delta',
      delta: 'A fresh spoken question.',
      start_ms: 1380,
      end_ms: 1440,
    });
    expect(transcript.visibleMessages()).toEqual([
      { role: 'user', text: 'A fresh spoken question.' },
    ]);
    expect(onSpokenQuestion).toHaveBeenCalledTimes(2);
    output.level = 0.4;
    frame(1400);
    expect(onAudibleReply).toHaveBeenCalledTimes(2);

    microphone.level = 0;
    for (let at = 1420; at <= 1960; at += 20) frame(at);
    expect(peer.audibleNow).toBe(true);
    provider({
      type: 'session.input_transcript.delta',
      delta: 'Wait, one more thing?',
      start_ms: 1950,
      end_ms: 1960,
    });
    expect(peer.audibleNow).toBe(false);
    expect(onSpokenQuestion).toHaveBeenCalledTimes(3);
    const replacedTranscript = new GptTranscript(jest.fn(), jest.fn());
    const replacementReady = jest.fn();
    const replacementFailed = jest.fn();
    replacement = new GptPeer(
      replacedTranscript,
      replacementReady,
      replacementFailed,
    );
    await replacement.copyMicrophone(peer);
    await replacement.offer();
    // The learner starts speaking after the clone was created.
    microphone.level = 0.3;
    clone.level = 0.3;
    frame(1980);
    peer.holdForValidation();
    peer.close();
    expect(microphone.stop).toHaveBeenCalledTimes(1);
    expect(rtc.close).toHaveBeenCalledTimes(1);
    expect(channel.readyState).toBe('closed');
    expect(successor.rtc.close).not.toHaveBeenCalled();
    expect(successor.channel.readyState).toBe('open');

    successor.provider({ type: 'session.started' });
    expect(replacementReady).toHaveBeenCalledTimes(1);
    expect(replacementFailed).not.toHaveBeenCalled();
    replacement.registerTyped('replacement', 'A long typed question.');
    replacement.activate();
    expect(successor.sender.track).toBe(clone);
    expect(clone.enabled).toBe(true);
    successor.provider({
      type: 'session.input_transcript.delta',
      delta: 'Leftover speech.',
      start_ms: 0,
      end_ms: 20,
    });
    expect(replacedTranscript.visibleMessages()).toEqual([
      { role: 'user', text: 'A long typed question.' },
    ]);
    clone.level = 0;
    for (let at = 2000; at <= 2140; at += 20) frame(at);
    clone.level = 0.3;
    frame(2160);
    successor.provider({
      type: 'session.input_transcript.delta',
      delta: 'A new question after the pause.',
      start_ms: 180,
      end_ms: 240,
    });
    expect(replacedTranscript.visibleMessages()).toEqual([
      { role: 'user', text: 'A new question after the pause.' },
    ]);
    // Muting cuts off the old speech after a typed interruption.
    // Waiting for measured quiet on unmute would swallow the next words.
    replacement.sendTyped('{}', 'while-speaking', 'Switch again.');
    expect(replacement.toggle()).toBe(true);
    frame(2360);
    expect(replacement.toggle()).toBe(false);
    frame(2380);
    successor.provider({
      type: 'session.input_transcript.delta',
      delta: 'Right after unmute.',
      start_ms: 400,
      end_ms: 440,
    });
    expect(replacedTranscript.visibleMessages()).toEqual([
      { role: 'user', text: 'Right after unmute.' },
    ]);
    replacement.holdForValidation();
    expect(replacement.hasMicrophone).toBe(true);
    replacement.pause();
    expect(replacement.hasMicrophone).toBe(false);
    expect(clone.stop).toHaveBeenCalledTimes(1);
    expect(successor.sender.track).toBe(successorSilence.track);
    expect(successorSilence.source.start).toHaveBeenCalledTimes(1);
    replacement.activate(false);
    expect(replacement.hasMicrophone).toBe(false);
    replacement.sendTyped('{}', 'after-pause', 'Continue typing.');
    expect(successor.channel.send).toHaveBeenCalledTimes(2);
  } finally {
    replacement?.close();
    peer.close();
    clock.mockRestore();
    decoder.mockRestore();
    animation.mockRestore();
    window.MediaStream = originalStream;
    if (originalMediaDevices)
      Object.defineProperty(navigator, 'mediaDevices', originalMediaDevices);
    else Reflect.deleteProperty(navigator, 'mediaDevices');
  }
});
