import { GptTranscript } from './gpt-transcript';

const conversation = () => {
  const visible = new Map();
  const save = jest.fn();
  const onReportLimit = jest.fn();
  const replay = new GptTranscript(
    message => visible.set(message.messageId, message),
    save,
    onReportLimit,
  );
  const caption = (
    role: 'input' | 'output',
    delta: string,
    start: number,
    end: number,
    arrival: number,
    eventId = delta,
  ) =>
    replay.caption(
      {
        type:
          role === 'input'
            ? 'session.input_transcript.delta'
            : 'session.output_transcript.delta',
        delta,
        start_ms: start,
        end_ms: end,
        event_id: eventId,
      },
      arrival,
    );
  const sample = (
    from: number,
    to: number,
    learner: boolean | undefined,
    incoming: boolean | undefined,
    audible = incoming === true,
  ) => {
    for (let at = from; at <= to; at += 20) {
      replay.observeLearner(at, learner);
      replay.observeTeacher(at, incoming, audible, 20);
    }
  };
  return { replay, caption, sample, save, visible, onReportLimit };
};

it.each([
  { words: ['Mm-hmm.'], late: false },
  { words: ['Mm', '-hmm.'], late: false },
  { words: ['Mm', '-hmm', '.'], late: true },
])(
  'keeps the learner first during an acknowledgment fragmented as $words',
  ({ words, late }) => {
    const { replay, caption, sample, save, visible } = conversation();
    sample(0, 400, true, false);
    sample(420, 480, false, false);
    words.forEach((word, index) => {
      const interval = 180 / words.length;
      caption(
        'output',
        word,
        500 + index * interval,
        500 + (index + 1) * interval,
        (late ? 720 : 500) + index * 10,
      );
    });
    sample(500, 760, false, true);
    expect(visible.size).toBe(0);
    caption('input', 'What if', 0, 400, 760);
    const [student] = visible.values();
    expect(student).toMatchObject({
      role: 'user',
      text: 'What if',
      final: false,
    });
    sample(780, 1220, false, false);
    sample(1240, 1940, true, false);
    caption('input', ' the list is empty?', 1230, 1940, 1950);
    const [updated, acknowledgement] = visible.values();
    expect(updated).toMatchObject({
      messageId: student.messageId,
      text: 'What if the list is empty?',
    });
    expect(acknowledgement).toMatchObject({
      role: 'assistant',
      text: 'Mm-hmm.',
      final: true,
    });
    sample(1960, 2160, false, false);
    caption('output', 'Return zero.', 2180, 2320, 2180);
    sample(2180, 2400, false, true);
    replay.flush();
    expect(save).toHaveBeenCalledTimes(1);
    const [commit] = save.mock.lastCall!;
    expect(commit).toMatchObject({
      messageId: student.messageId,
      userTranscript: 'What if the list is empty?',
      replies: [
        { messageId: acknowledgement.messageId, text: 'Mm-hmm.' },
        { text: 'Return zero.' },
      ],
    });
    expect(commit.replies[1].messageId).not.toBe(acknowledgement.messageId);
  },
);

it('keeps an earlier reply prefix and the opening word of a genuine spoken interruption', () => {
  const { replay, caption, sample, save, visible } = conversation();
  sample(0, 280, true, false);
  caption('input', 'Where should I start?', 0, 280, 300);
  sample(300, 780, false, false);
  caption('output', 'First', 780, 1020, 790);
  sample(800, 1100, false, true);
  caption('output', ' gather the data.', 1020, 1700, 1060);
  expect(replay.observeLearner(1120, true)).toBe(true);
  replay.interrupt();
  sample(1120, 1500, true, true, false);
  caption('input', 'Wait,', 1100, 1320, 1450);
  caption('input', ' which data?', 1320, 1500, 1520);
  sample(1520, 1740, false, false);
  replay.interruptedAudioDrained(1740);
  caption('output', 'Use the original list.', 1800, 1980, 1780);
  sample(1800, 2080, false, true);
  const [first, prefix, second, answer] = visible.values();
  expect([first.text, prefix.text, second.text, answer.text]).toEqual([
    'Where should I start?',
    'First',
    'Wait, which data?',
    'Use the original list.',
  ]);
  replay.flush();
  expect(
    save.mock.calls.map(([commit]) => ({
      student: commit.userTranscript,
      replies: commit.replies.map(({ text }: { text: string }) => text),
      interrupted: commit.interrupted,
    })),
  ).toEqual([
    { student: 'Where should I start?', replies: ['First'], interrupted: true },
    {
      student: 'Wait, which data?',
      replies: ['Use the original list.'],
      interrupted: false,
    },
  ]);
});

it('does not count unavailable samples as silence or unseen teacher captions as playback', () => {
  const { replay, caption, sample, save, visible } = conversation();
  sample(0, 280, true, false);
  caption('input', 'What if', 0, 280, 300);
  const [first] = visible.values();
  sample(300, 1900, undefined, true, false);
  caption('output', 'This never played.', 500, 700, 700);
  sample(1920, 2000, false, true, false);
  sample(2040, 2300, true, false);
  caption('input', ' I repeat?', 2040, 2300, 2330);
  replay.flush();
  expect(save).toHaveBeenCalledTimes(1);
  expect(save.mock.lastCall?.[0]).toMatchObject({
    messageId: first.messageId,
    userTranscript: 'What if I repeat?',
    replies: [],
  });
});

it('shows a teacher fragment spanning a brief breath only after its second audible burst plays', () => {
  const { replay, caption, sample, save } = conversation();
  replay.typed('What should I check?', 0);
  caption('output', 'First, check the list.', 210, 510, 200);
  sample(200, 320, undefined, true);
  sample(340, 390, undefined, false);
  caption('output', ' Then count it.', 520, 620, 390);
  sample(410, 490, undefined, true);
  expect(replay.visibleMessages()).toEqual([
    { role: 'user', text: 'What should I check?' },
  ]);
  sample(510, 510, undefined, true);
  expect(replay.visibleMessages()).toEqual([
    { role: 'user', text: 'What should I check?' },
    { role: 'assistant', text: 'First, check the list.' },
  ]);
  sample(530, 650, undefined, true);
  replay.flush();
  expect(save.mock.lastCall?.[0].playedAnswerTranscript).toBe(
    'First, check the list. Then count it.',
  );
});

it.each([
  { gap: 'silence', incoming: false },
  { gap: 'suppression', incoming: true },
  { gap: 'missing audio samples', incoming: undefined },
  { gap: 'missing frames', incoming: undefined },
])(
  'skips unplayed caption text over $gap and publishes later heard words',
  ({ gap, incoming }) => {
    const { replay, caption, sample, save } = conversation();
    replay.typed('How do I start?', 0);
    // Align a provider clock that leads decoded playback by 90 ms.
    caption('output', 'Start here.', 100, 190, 190);
    sample(200, 320, undefined, true);
    const interval = gap === 'silence' ? [250, 290] : [210, 420];
    caption('output', ' Skip this text.', interval[0], interval[1], 330);
    if (gap !== 'missing frames') sample(340, 440, undefined, incoming, false);
    caption('output', ' Finish here.', 430, 530, 440);
    sample(460, 650, undefined, true);
    replay.flush();
    expect(save.mock.lastCall?.[0].playedAnswerTranscript).toBe(
      'Start here. Finish here.',
    );
  },
);

it('allows a small timing drift after a measured breath only for words overlapping playback', () => {
  const { replay, caption, sample, save } = conversation();
  replay.typed('Please explain.', 0);
  caption('output', 'First step.', 100, 220, 170);
  sample(220, 380, undefined, true);
  sample(400, 540, undefined, false);
  // The original 110 ms offset places the last caption at 520–660 ms.
  // The second playback window starts at 540 ms.
  caption('output', ' Silent.', 340, 395, 540);
  caption('output', ' Mostly silent.', 396, 434, 542);
  caption('output', ' Now repeat.', 410, 550, 545);
  sample(560, 640, undefined, true);
  expect(replay.visibleMessages().at(-1)?.text).toBe('First step.');
  sample(660, 700, undefined, true);
  replay.flush();
  expect(save.mock.lastCall?.[0].playedAnswerTranscript).toBe(
    'First step. Now repeat.',
  );
});

it.each([
  { overlap: false, lastWindow: 900, heard: false },
  { overlap: true, lastWindow: 920, heard: false },
  { overlap: true, lastWindow: 915, heard: true },
])(
  'counts only distinct playback within a leading caption ($overlap, $lastWindow)',
  ({ overlap, lastWindow, heard }) => {
    const { replay, caption, sample, save } = conversation();
    replay.typed('Explain it.', 0);
    caption('output', 'First.', 200, 300, 160);
    sample(200, 380, undefined, true);
    sample(400, 520, undefined, false);
    caption('output', ' Next.', 490, 850, 525);
    // A 4096-frame window at 48 kHz lasts about 85 ms. The first 105 ms
    // of playback covers 535–640. Overlapping samples can extend it to 695.
    replay.observeTeacher(620, true, true, 85);
    replay.observeTeacher(640, true, true, 85);
    replay.observeTeacher(660, false, false, 85);
    if (overlap) replay.observeTeacher(695, true, true, 85);
    sample(700, 880, undefined, false);
    replay.observeTeacher(lastWindow, true, true, 85);
    // Totals of 140 and 175 ms fall short. Exactly 180 of 360 ms qualifies.
    caption('output', ' Last.', 880, 900, 930);
    replay.observeTeacher(940, true, true, 85);
    replay.flush();
    expect(save.mock.lastCall?.[0].playedAnswerTranscript).toBe(
      heard ? 'First. Next. Last.' : 'First. Last.',
    );
  },
);

it.each([95, 120, 121])(
  'measures the %i ms gap between audible windows while muted',
  gap => {
    const { replay, caption, sample, save } = conversation();
    sample(0, 220, true, false);
    caption('input', 'What about', 0, 220, 230);
    replay.onMuteChanged(true, 260);
    sample(300, 740, undefined, true);
    sample(760, 900, undefined, false);
    const next = 740 + gap + 85;
    for (let at = next; at <= next + 300; at += 20)
      replay.observeTeacher(at, true, true, 85);
    replay.onMuteChanged(false, 1300);
    caption('input', ' a loop?', 1310, 1400, 1420);
    replay.flush();
    expect(save).toHaveBeenCalledTimes(gap > 120 ? 1 : 2);
  },
);

it('does not combine two separate short acknowledgments into one sustained answer while muted', () => {
  const { replay, caption, sample, save } = conversation();
  sample(0, 280, true, false);
  caption('input', 'What if', 0, 280, 300);
  replay.onMuteChanged(true, 320);
  caption('output', 'Mm-hmm.', 420, 720, 390);
  sample(400, 800, undefined, true);
  sample(820, 1080, undefined, false);
  caption('output', ' Uh-huh.', 1120, 1420, 1090);
  sample(1100, 1500, undefined, true);
  replay.onMuteChanged(false, 1520);
  caption('input', ' the list is empty?', 1540, 1700, 1720);
  replay.flush();
  expect(save).toHaveBeenCalledTimes(1);
  expect(save.mock.lastCall?.[0]).toMatchObject({
    userTranscript: 'What if the list is empty?',
    playedAnswerTranscript: 'Mm-hmm. Uh-huh.',
  });
});

it('does not bridge a caption across an interrupted answer', () => {
  const { replay, caption, sample, save } = conversation();
  replay.typed('How do I start?', 0);
  caption('output', 'Start here.', 200, 290, 190);
  sample(200, 320, undefined, true);
  caption('output', ' Skip this text.', 300, 510, 315);
  replay.interrupt();
  sample(340, 400, undefined, false);
  replay.interruptedAudioDrained(400);
  caption('output', 'Finish here.', 480, 570, 440);
  sample(440, 650, undefined, true);
  replay.flush();
  expect(save.mock.lastCall?.[0]).toMatchObject({
    playedAnswerTranscript: 'Start here. Finish here.',
    interrupted: true,
  });
});

it.each(['microphone', 'caption'])(
  'starts a fresh exchange when the %s detects speech after unmuting from an audible explanation',
  onset => {
    const { replay, caption, sample, save, visible } = conversation();
    sample(0, 280, true, false);
    caption('input', 'What is a', 0, 240, 265);
    replay.onMuteChanged(true, 300);
    caption('input', ' loop?', 240, 280, 360);
    caption(
      'output',
      'A loop repeats a group of instructions.',
      400,
      1180,
      390,
    );
    sample(400, 1280, undefined, true);
    caption('input', ' Muted caption.', 1000, 1140, 1290);
    expect([...visible.values()][0]).toMatchObject({
      text: 'What is a loop?',
      final: false,
    });
    replay.onMuteChanged(false, 1300);
    caption('input', ' Late muted caption.', 1140, 1260, 1305);
    caption('input', ' Expired caption.', 275, 295, 1310);
    if (onset === 'microphone') {
      expect(replay.observeLearner(1320, true)).toBe(true);
    }
    // Some of the first word can be timestamped ahead of the local meter.
    expect(caption('input', 'Can you show me?', 1240, 1340, 1490)).toBe(
      onset === 'caption' ? 1240 : undefined,
    );
    caption('input', ' Stale muted caption.', 1270, 1290, 1500);
    expect(
      [...visible.values()].map(({ role, turnIndex, text }) => [
        role,
        turnIndex,
        text,
      ]),
    ).toEqual([
      ['user', 1, 'What is a loop?'],
      ['assistant', 1, 'A loop repeats a group of instructions.'],
      ['user', 2, 'Can you show me?'],
    ]);
    replay.flush();
    expect(save.mock.calls.map(([commit]) => commit.userTranscript)).toEqual([
      'What is a loop?',
      'Can you show me?',
    ]);
  },
);

it.each([
  { response: 'silence', incoming: false, audible: false, responseEnd: 1100 },
  {
    response: 'missing samples',
    incoming: undefined,
    audible: false,
    responseEnd: 1100,
  },
  {
    response: 'suppressed audio',
    incoming: true,
    audible: false,
    responseEnd: 1100,
  },
  {
    response: 'a short acknowledgment',
    incoming: true,
    audible: true,
    responseEnd: 600,
  },
])(
  'continues the same learner message after muting through $response',
  ({ incoming, audible, responseEnd }) => {
    const { replay, caption, sample, save } = conversation();
    sample(0, 280, true, false);
    caption('input', 'What if', 0, 280, 300);
    replay.onMuteChanged(true, 320);
    caption('output', 'Mm', 400, 450, 400);
    caption('output', '-hmm.', 450, 540, 450);
    sample(400, responseEnd, undefined, incoming, audible);
    sample(responseEnd + 20, 1300, undefined, false);
    replay.onMuteChanged(false, 1320);
    expect(replay.observeLearner(1340, true)).toBe(false);
    caption('input', ' the list is empty?', 1340, 1540, 1550);
    replay.flush();
    expect(save).toHaveBeenCalledTimes(1);
    expect(save.mock.lastCall?.[0].userTranscript).toBe(
      'What if the list is empty?',
    );
  },
);

it('keeps distinct repeats and ignores old event IDs even after progressively saving', () => {
  const { replay, caption, sample, save, visible } = conversation();
  replay.typed('Repeat please.', 0);
  caption('output', 'Ready.', 100, 250, 90, 'one');
  sample(100, 300, undefined, true);
  sample(320, 1080, undefined, false);
  caption('output', 'Ready.', 1140, 1300, 1130, 'two');
  sample(1140, 1320, undefined, true);
  sample(1340, 2080, undefined, false);
  replay.typed('Again please.', 2100);
  expect(save).toHaveBeenCalledTimes(1);
  const [{ replies }] = save.mock.lastCall!;
  expect(replies.map(({ text }: { text: string }) => text)).toEqual([
    'Ready.',
    'Ready.',
  ]);
  expect(replies[0].messageId).not.toBe(replies[1].messageId);
  caption('output', 'Ready.', 2220, 2300, 2190, 'one');
  sample(2220, 2360, undefined, true);
  expect([...visible.values()].map(({ text }) => text)).toEqual([
    'Repeat please.',
    'Ready.',
    'Ready.',
    'Again please.',
  ]);
  replay.flush();
  expect(save.mock.lastCall?.[0]).toMatchObject({
    userTranscript: 'Again please.',
    replies: [],
  });
});

it('shows the earlier word first when playback captions briefly overtake each other', () => {
  const { replay, caption, sample, visible, save } = conversation();
  replay.typed('Count to two.', 0);
  sample(200, 300, undefined, true);
  caption('output', ' two', 200, 280, 300);
  caption('output', 'One', 100, 200, 390);
  sample(320, 540, undefined, true);
  replay.flush();
  expect([...visible.values()].map(({ text }) => text)).toEqual([
    'Count to two.',
    'One two',
  ]);
  expect(save.mock.lastCall?.[0].playedAnswerTranscript).toBe('One two');
});
it('resumes at the first storage index when only background noise preceded pause', () => {
  const { sample, replay, save } = conversation();
  sample(0, 300, true, false);
  replay.flush(320);
  replay.typed('Question', 500);
  replay.flush();
  expect(save).toHaveBeenCalledWith(
    expect.objectContaining({ turnIndex: 1, userTranscript: 'Question' }),
  );
});

it('realigns the first unpublished caption of a later reply after transport lag grows', () => {
  const { replay, caption, sample, visible } = conversation();
  replay.typed('First question.', 0);
  caption('output', 'First reply.', 100, 250, 100);
  sample(100, 300, undefined, true);
  sample(320, 1060, undefined, false);
  replay.typed('Second question.', 1080);
  caption('output', 'Second reply.', 1200, 1400, 1280);
  sample(1580, 1800, undefined, true);
  expect([...visible.values()].map(({ text }) => text)).toEqual([
    'First question.',
    'First reply.',
    'Second question.',
    'Second reply.',
  ]);
});

it.each([true, false])(
  'keeps a late first teacher caption below the newer visible learner message (interrupted=%s)',
  interrupted => {
    const { replay, caption, sample, save, visible } = conversation();
    sample(0, 280, true, false);
    caption('input', 'First question?', 0, 280, 300);
    sample(300, 780, false, false);
    sample(800, 1080, false, true);
    expect(replay.observeLearner(1100, true)).toBe(true);
    if (interrupted) replay.interrupt();
    caption('input', 'Second question?', 1100, 1120, 1120);
    caption('output', 'Late teacher caption.', 810, 940, 1150);
    sample(1160, 1300, true, true, !interrupted);
    replay.flush();

    expect(
      [...visible.values()].map(({ turnIndex, text }) => [turnIndex, text]),
    ).toEqual([
      [1, 'First question?'],
      [2, 'Second question?'],
      ...(interrupted ? [] : [[2, 'Late teacher caption.']]),
    ]);
    expect(
      save.mock.calls.map(([commit]) =>
        commit.replies.map(({ text }: { text: string }) => text),
      ),
    ).toEqual([[], interrupted ? [] : ['Late teacher caption.']]);
  },
);

it('retains both visible replies when another caption would overflow the aggregate save', () => {
  const { replay, caption, sample, save, visible, onReportLimit } =
    conversation();
  replay.typed('Please explain.', 0);
  const firstReply = '海'.repeat(10_000);
  const secondReply = '山'.repeat(10_000);
  caption('output', firstReply, 100, 250, 90);
  sample(100, 300, undefined, true);
  sample(320, 1080, undefined, false);
  caption('output', secondReply, 1140, 1300, 1130);
  sample(1140, 1320, undefined, true);
  expect([...visible.values()].map(({ text }) => text)).toEqual([
    'Please explain.',
    firstReply,
    secondReply,
  ]);

  caption('output', '界'.repeat(500), 1320, 1500, 1320);
  sample(1340, 1520, undefined, true);
  caption('output', 'Late caption.', 1500, 1520, 1500);
  sample(1540, 1600, undefined, true);
  expect(onReportLimit).toHaveBeenCalledTimes(1);
  replay.flush();

  expect([...visible.values()].map(({ text }) => text)).toEqual([
    'Please explain.',
    firstReply,
    secondReply,
  ]);
  expect(save.mock.calls).toHaveLength(1);
  expect(save.mock.lastCall?.[0].replies).toEqual([
    { messageId: expect.any(String), text: firstReply },
    { messageId: expect.any(String), text: secondReply },
  ]);
});

it('preflights the remaining storage slot without consuming an empty microphone reservation', () => {
  const { replay, save, visible } = conversation();
  for (let index = 1; index < 200; index++) {
    replay.typed(`Question ${index}`, index * 1000);
  }
  replay.observeLearner(200_000, true);
  expect(replay.canSubmitTyped('Last question.')).toBe(true);
  replay.typed('Last question.', 200_100);
  expect(replay.canSubmitTyped('Keep this draft.')).toBe(false);
  replay.flush();

  expect(visible.size).toBe(200);
  expect(save).toHaveBeenCalledTimes(200);
  expect(save.mock.lastCall?.[0]).toMatchObject({
    turnIndex: 200,
    userTranscript: 'Last question.',
  });
});

it('rejects a late caption from retired playback even without a previous caption offset', () => {
  const { replay, caption, sample, visible } = conversation();
  replay.typed('First question.', 0);
  sample(100, 300, undefined, true);
  sample(320, 580, undefined, false);
  replay.typed('Second question.', 600);
  caption('output', 'Retired caption.', 100, 160, 680);
  caption('output', 'Current caption.', 825, 1000, 860);
  sample(850, 1090, undefined, true);
  expect([...visible.values()].map(({ text }) => text)).toEqual([
    'First question.',
    'Second question.',
    'Current caption.',
  ]);
});
