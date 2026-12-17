import {
  buildLiveVoiceAskTextAnalytics,
  buildLiveVoiceAskMuteAnalytics,
  LIVE_VOICE_ASK_MUTE_CHANGE_EVENT,
  buildLiveVoiceAskMicrophoneAnalytics,
  buildLiveVoiceAskPauseAnalytics,
  buildLiveVoiceAskResumeAnalytics,
  LIVE_VOICE_ASK_TEXT_SUBMIT_EVENT,
  LIVE_VOICE_ASK_MICROPHONE_RESULT_EVENT,
  LIVE_VOICE_ASK_PAUSE_EVENT,
  LIVE_VOICE_ASK_PAUSE_REASONS,
  LIVE_VOICE_ASK_RESUME_EVENT,
  buildLiveVoiceAskAttemptAnalytics,
  buildLiveVoiceAskResultAnalytics,
  buildLiveVoiceAskSessionEndAnalytics,
  normalizeLiveVoiceAskEndReason,
  normalizeLiveVoiceAskErrorCode,
  shouldTrackLiveVoiceAsk,
  LIVE_VOICE_ASK_ATTEMPT_EVENT,
  LIVE_VOICE_ASK_END_REASONS,
  LIVE_VOICE_ASK_ERROR_CODES,
  LIVE_VOICE_ASK_RESULT_EVENT,
  LIVE_VOICE_ASK_RENEWAL_ATTEMPT_EVENT,
  LIVE_VOICE_ASK_RENEWAL_RESULT_EVENT,
  LIVE_VOICE_ASK_SESSION_END_EVENT,
} from './live-voice-ask-analytics';

const baseInput = {
  shifuBid: 'course-1',
  outlineBid: 'lesson-1',
  learningMode: 'listen' as const,
  surface: 'listen_player' as const,
};

it('allowlists new typed-input and microphone operation events', () => {
  expect(LIVE_VOICE_ASK_TEXT_SUBMIT_EVENT).toBe(
    'learner_voice_follow_up_text_submit',
  );
  expect(LIVE_VOICE_ASK_MICROPHONE_RESULT_EVENT).toBe(
    'learner_voice_follow_up_microphone_result',
  );
  const extra = {
    ...baseInput,
    prompt: 'private',
    text: 'question',
    model: 'model',
    voice: 'voice',
    token: 'secret',
    url: 'https://private.invalid',
  };
  const text = buildLiveVoiceAskTextAnalytics({
    ...extra,
    submissionMethod: 'keyboard',
    interrupted: true,
  });
  expect(text).toEqual({
    shifu_bid: 'course-1',
    outline_bid: 'lesson-1',
    learning_mode: 'listen',
    surface: 'listen_player',
    submission_method: 'keyboard',
    interrupted: true,
  });
  expectNoProhibitedFields(text);
  expect(LIVE_VOICE_ASK_MUTE_CHANGE_EVENT).toBe(
    'learner_voice_follow_up_mute_change',
  );
  const mute = buildLiveVoiceAskMuteAnalytics(extra, true);
  expect(mute).toEqual({
    shifu_bid: 'course-1',
    outline_bid: 'lesson-1',
    learning_mode: 'listen',
    surface: 'listen_player',
    muted: true,
  });
  expectNoProhibitedFields(mute);
  for (const outcome of ['success', 'failed', 'cancelled'] as const) {
    const microphone = buildLiveVoiceAskMicrophoneAnalytics({
      ...extra,
      enabled: true,
      outcome,
      errorCode: 'microphone_denied',
    });
    expect(microphone).toEqual({
      shifu_bid: 'course-1',
      outline_bid: 'lesson-1',
      learning_mode: 'listen',
      surface: 'listen_player',
      enabled: true,
      outcome,
      error_code: 'microphone_denied',
    });
    expectNoProhibitedFields(microphone);
  }
});

const prohibitedFields = [
  'model',
  'voice',
  'voice_id',
  'audio',
  'transcript',
  'prompt',
  'anchor_element_bid',
  'live_session_bid',
  'session_bid',
  'ws_path',
  'url',
  'ticket',
  'token',
  'api_key',
  'error',
  'error_message',
  'provider_response',
  'request_bid',
  'admission_revision',
  'credential_count',
] as const;

const expectNoProhibitedFields = (payload: Record<string, unknown>) => {
  prohibitedFields.forEach(field => {
    expect(payload).not.toHaveProperty(field);
  });
};

describe('live voice Ask analytics contract', () => {
  it('groups explicit takeover and automatic recovery without leaking ownership or content', () => {
    const fixture = (
      ['user_start', 'takeover', 'expiry', 'connection_lost'] as const
    ).map(reason => ({
      attempt: buildLiveVoiceAskAttemptAnalytics(baseInput, reason),
      result: buildLiveVoiceAskResultAnalytics({
        ...baseInput,
        connectionReason: reason,
        outcome: 'success',
        errorCode: 'none',
      }),
    }));
    for (const [index, reason] of [
      'user_start',
      'takeover',
      'expiry',
      'connection_lost',
    ].entries()) {
      expect(fixture[index].attempt).toEqual({
        shifu_bid: 'course-1',
        outline_bid: 'lesson-1',
        learning_mode: 'listen',
        surface: 'listen_player',
        connection_reason: reason,
      });
      expect(fixture[index].result).toEqual({
        ...fixture[index].attempt,
        outcome: 'success',
        error_code: 'none',
      });
      expectNoProhibitedFields(fixture[index].attempt);
      expectNoProhibitedFields(fixture[index].result);
    }
    const recovery = fixture.filter(
      row => row.attempt.connection_reason === 'connection_lost',
    );
    expect(
      recovery.filter(row => row.result.outcome === 'success'),
    ).toHaveLength(1);
    for (const outcome of ['failed', 'cancelled'] as const) {
      expect(
        buildLiveVoiceAskResultAnalytics({
          ...baseInput,
          connectionReason: 'takeover',
          outcome,
          errorCode: 'network_error',
        }),
      ).toEqual({
        ...fixture[1].attempt,
        outcome,
        error_code: 'network_error',
      });
    }
  });
  it('keeps automatic renewal out of explicit connection adoption counts', () => {
    expect(LIVE_VOICE_ASK_RENEWAL_ATTEMPT_EVENT).toBe(
      'learner_voice_follow_up_renewal_attempt',
    );
    expect(LIVE_VOICE_ASK_RENEWAL_RESULT_EVENT).toBe(
      'learner_voice_follow_up_renewal_result',
    );
    const fixture = [
      [
        LIVE_VOICE_ASK_ATTEMPT_EVENT,
        buildLiveVoiceAskAttemptAnalytics(baseInput),
      ],
      [
        LIVE_VOICE_ASK_RESULT_EVENT,
        buildLiveVoiceAskResultAnalytics({
          ...baseInput,
          outcome: 'success',
          errorCode: 'none',
        }),
      ],
      ...(['success', 'failed'] as const).flatMap(outcome => [
        [
          LIVE_VOICE_ASK_RENEWAL_ATTEMPT_EVENT,
          buildLiveVoiceAskAttemptAnalytics(baseInput),
        ],
        [
          LIVE_VOICE_ASK_RENEWAL_RESULT_EVENT,
          buildLiveVoiceAskResultAnalytics({
            ...baseInput,
            outcome,
            errorCode: outcome === 'success' ? 'none' : 'network_error',
          }),
        ],
      ]),
    ] as Array<[string, Record<string, unknown>]>;
    const count = (name: string, outcome?: string) =>
      fixture.filter(
        ([event, data]) =>
          event === name && (!outcome || data.outcome === outcome),
      ).length;
    expect(
      count(LIVE_VOICE_ASK_RESULT_EVENT, 'success') /
        count(LIVE_VOICE_ASK_ATTEMPT_EVENT),
    ).toBe(1);
    expect(
      count(LIVE_VOICE_ASK_RENEWAL_RESULT_EVENT, 'success') /
        count(LIVE_VOICE_ASK_RENEWAL_ATTEMPT_EVENT),
    ).toBe(0.5);
    fixture.forEach(([, data]) => expectNoProhibitedFields(data));
  });
  it('allowlists pause reasons and resume dimensions without private input', () => {
    expect(LIVE_VOICE_ASK_PAUSE_EVENT).toBe('learner_voice_follow_up_pause');
    expect(LIVE_VOICE_ASK_RESUME_EVENT).toBe('learner_voice_follow_up_resume');
    expect(LIVE_VOICE_ASK_PAUSE_REASONS).toEqual([
      'panel_closed',
      'page_hidden',
      'audio_replaced',
      'microphone_off',
    ]);
    const extra = {
      ...baseInput,
      prompt: 'private',
      text: 'private question',
      model: 'private model',
      voice: 'private voice',
      token: 'private credential',
      url: 'https://private.invalid',
      reason: 'panel_closed' as const,
    };
    for (const reason of LIVE_VOICE_ASK_PAUSE_REASONS) {
      const pause = buildLiveVoiceAskPauseAnalytics({ ...extra, reason });
      expect(pause).toEqual({
        shifu_bid: 'course-1',
        outline_bid: 'lesson-1',
        learning_mode: 'listen',
        surface: 'listen_player',
        reason,
      });
      expectNoProhibitedFields(pause);
    }
    const resume = buildLiveVoiceAskResumeAnalytics(extra);
    expect(resume).toEqual({
      shifu_bid: 'course-1',
      outline_bid: 'lesson-1',
      learning_mode: 'listen',
      surface: 'listen_player',
    });
    expectNoProhibitedFields(resume);
  });

  it('supports the documented aggregate consumer without counting microphone-off as adoption', () => {
    const attempts = Array.from({ length: 3 }, () =>
      buildLiveVoiceAskAttemptAnalytics(baseInput),
    );
    const results = (['success', 'success', 'failed'] as const).map(outcome =>
      buildLiveVoiceAskResultAnalytics({
        ...baseInput,
        outcome,
        errorCode: 'none',
      }),
    );
    const text = (['keyboard', 'button'] as const).map(submissionMethod =>
      buildLiveVoiceAskTextAnalytics({
        ...baseInput,
        submissionMethod,
        interrupted: submissionMethod === 'button',
      }),
    );
    const microphone = (['success', 'failed', 'cancelled'] as const).map(
      outcome =>
        buildLiveVoiceAskMicrophoneAnalytics({
          ...baseInput,
          enabled: true,
          outcome,
          errorCode: 'none',
        }),
    );
    microphone.push(
      buildLiveVoiceAskMicrophoneAnalytics({
        ...baseInput,
        enabled: false,
        outcome: 'success',
        errorCode: 'none',
      }),
    );
    const ends = [true, false].map(hadExchange =>
      buildLiveVoiceAskSessionEndAnalytics({
        ...baseInput,
        hadExchange,
        durationMs: 1000,
        endReason: 'user_end',
      }),
    );
    const pauses = (['panel_closed', 'page_hidden'] as const).map(reason =>
      buildLiveVoiceAskPauseAnalytics({ ...baseInput, reason }),
    );
    const resumes = [buildLiveVoiceAskResumeAnalytics(baseInput)];
    expect(text).toHaveLength(2);
    expect(microphone.filter(row => row.enabled)).toHaveLength(3);
    expect(
      microphone.filter(row => row.enabled && row.outcome === 'success'),
    ).toHaveLength(1);
    expect(
      results.filter(row => row.outcome === 'success').length / attempts.length,
    ).toBe(2 / 3);
    expect(ends.filter(row => row.had_exchange).length / ends.length).toBe(
      1 / 2,
    );
    expect(pauses).toHaveLength(2);
    expect(resumes).toHaveLength(1);
    expect(resumes.length / pauses.length).toBe(1 / 2);
    expect(attempts).toHaveLength(3);
    expect(results).toHaveLength(3);
    expect(ends).toHaveLength(2);

    // The rotation release cohort includes locally accepted replacements,
    // including server quota rejection. Internal status work adds no events.
    attempts.push(
      buildLiveVoiceAskAttemptAnalytics(baseInput),
      buildLiveVoiceAskAttemptAnalytics(baseInput),
    );
    results.push(
      buildLiveVoiceAskResultAnalytics({
        ...baseInput,
        outcome: 'success',
        errorCode: 'none',
      }),
      buildLiveVoiceAskResultAnalytics({
        ...baseInput,
        outcome: 'failed',
        errorCode: 'capacity_exceeded',
      }),
    );
    ends.push(
      buildLiveVoiceAskSessionEndAnalytics({
        ...baseInput,
        hadExchange: false,
        durationMs: 1000,
        endReason: 'user_end',
      }),
    );
    expect(attempts).toHaveLength(5);
    expect(results.filter(row => row.outcome === 'failed')).toHaveLength(2);
    expect(
      results.filter(row => row.outcome === 'success').length / attempts.length,
    ).toBe(3 / 5);
    expect(ends).toHaveLength(3);
    [...attempts, ...results, ...ends].forEach(expectNoProhibitedFields);
  });

  it('uses stable version-one event names', () => {
    expect(LIVE_VOICE_ASK_ATTEMPT_EVENT).toBe(
      'learner_voice_follow_up_attempt',
    );
    expect(LIVE_VOICE_ASK_RESULT_EVENT).toBe('learner_voice_follow_up_result');
    expect(LIVE_VOICE_ASK_SESSION_END_EVENT).toBe(
      'learner_voice_follow_up_session_end',
    );
  });

  it('uses the exact reviewed attempt payload', () => {
    const payload = buildLiveVoiceAskAttemptAnalytics(baseInput);
    expect(payload).toEqual({
      shifu_bid: 'course-1',
      outline_bid: 'lesson-1',
      learning_mode: 'listen',
      surface: 'listen_player',
    });
    expect(Object.keys(payload).sort()).toEqual(
      ['learning_mode', 'outline_bid', 'shifu_bid', 'surface'].sort(),
    );
    expectNoProhibitedFields(payload);
  });

  it.each([
    ['success', 'none'],
    ['failed', 'microphone_denied'],
    ['cancelled', 'none'],
  ] as const)('adds only bounded %s result fields', (outcome, errorCode) => {
    const payload = buildLiveVoiceAskResultAnalytics({
      ...baseInput,
      outcome,
      errorCode,
    });
    expect(payload).toEqual({
      shifu_bid: 'course-1',
      outline_bid: 'lesson-1',
      learning_mode: 'listen',
      surface: 'listen_player',
      outcome,
      error_code: errorCode,
    });
    expect(Object.keys(payload).sort()).toEqual(
      [
        'error_code',
        'learning_mode',
        'outcome',
        'outline_bid',
        'shifu_bid',
        'surface',
      ].sort(),
    );
    expectNoProhibitedFields(payload);
  });

  it('rounds duration and reports only the reviewed session outcome', () => {
    const payload = buildLiveVoiceAskSessionEndAnalytics({
      ...baseInput,
      durationMs: 1234.6,
      hadExchange: true,
      endReason: 'user_end',
    });
    expect(payload).toEqual({
      shifu_bid: 'course-1',
      outline_bid: 'lesson-1',
      learning_mode: 'listen',
      surface: 'listen_player',
      duration_ms: 1235,
      had_exchange: true,
      end_reason: 'user_end',
    });
    expect(Object.keys(payload).sort()).toEqual(
      [
        'duration_ms',
        'end_reason',
        'had_exchange',
        'learning_mode',
        'outline_bid',
        'shifu_bid',
        'surface',
      ].sort(),
    );
    expectNoProhibitedFields(payload);
  });

  it.each([
    [Number.NaN, 0],
    [Number.POSITIVE_INFINITY, 0],
    [-42, 0],
  ])('normalizes non-deliverable duration %s to %s', (durationMs, expected) => {
    expect(
      buildLiveVoiceAskSessionEndAnalytics({
        ...baseInput,
        durationMs,
        hadExchange: false,
        endReason: 'connection_error',
      }).duration_ms,
    ).toBe(expected);
  });

  it('includes guest/member learning and excludes preview and classroom', () => {
    expect(
      shouldTrackLiveVoiceAsk({
        previewMode: false,
        learningMode: 'read',
      }),
    ).toBe(true);
    expect(
      shouldTrackLiveVoiceAsk({
        previewMode: false,
        learningMode: 'listen',
      }),
    ).toBe(true);
    expect(
      shouldTrackLiveVoiceAsk({
        previewMode: true,
        learningMode: 'read',
      }),
    ).toBe(false);
    expect(
      shouldTrackLiveVoiceAsk({
        previewMode: false,
        learningMode: 'classroom',
      }),
    ).toBe(false);
  });

  it('bounds untrusted server enums', () => {
    expect(LIVE_VOICE_ASK_ERROR_CODES).toEqual([
      'none',
      'microphone_denied',
      'microphone_unavailable',
      'microphone_busy',
      'audio_unavailable',
      'session_create_failed',
      'session_expired',
      'capacity_exceeded',
      'origin_rejected',
      'configuration_error',
      'network_error',
      'websocket_failed',
      'server_error',
      'reply_timeout',
      'restart_limit',
      'text_failed',
      'unknown',
    ]);
    expect(LIVE_VOICE_ASK_END_REASONS).toEqual([
      'user_end',
      'user_close',
      'timeout',
      'page_hidden',
      'lesson_changed',
      'connection_closed',
      'connection_error',
      'server_end',
      'server_timeout',
      'replaced',
    ]);
    expect(normalizeLiveVoiceAskErrorCode('capacity_reached')).toBe(
      'capacity_exceeded',
    );
    expect(normalizeLiveVoiceAskErrorCode('upstream_unavailable')).toBe(
      'server_error',
    );
    expect(normalizeLiveVoiceAskErrorCode('private upstream error')).toBe(
      'unknown',
    );
    expect(normalizeLiveVoiceAskEndReason('private upstream reason')).toBe(
      'server_end',
    );
  });
});
