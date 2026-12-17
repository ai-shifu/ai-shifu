import { LIVE_FOLLOW_UP_CAPACITY_SCOPES } from '@/lib/live-voice-capacity-scopes';
import mockEnglishChat from '@i18n/en-US/modules/chat.json';
import React from 'react';
import userEvent from '@testing-library/user-event';
import { fireEvent, render, screen } from '@testing-library/react';
import {
  LiveVoiceFollowUpControls,
  LiveVoiceFollowUpInput,
} from './LiveVoiceFollowUpControls';
import { mockLiveVoiceController } from './live-voice-follow-up.test-support';

jest.mock('react-i18next', () => ({
  useTranslation: () => ({
    t: (key: string, options?: { code: string; closeCode?: number }) => {
      if (key === 'module.chat.liveVoiceDiagnosticCode') {
        return mockEnglishChat.liveVoiceDiagnosticCode.replace(
          '{code}',
          options!.code,
        );
      }
      if (key === 'module.chat.liveVoiceDiagnosticWebSocketCode') {
        return mockEnglishChat.liveVoiceDiagnosticWebSocketCode
          .replace('{code}', options!.code)
          .replace('{closeCode}', String(options!.closeCode));
      }
      return key;
    },
    i18n: { language: 'en-US' },
  }),
}));
const inputProps = {
  value: '',
  mobile: false,
  onChange: jest.fn(),
  onSend: jest.fn(),
};
const target = { anchorElementBid: 'anchor', surface: 'read_content' as const };

it('removes idle instructions and the inline privacy notice', () => {
  const { container } = render(
    <LiveVoiceFollowUpControls
      controller={mockLiveVoiceController()}
      target={target}
    />,
  );
  expect(container).toBeEmptyDOMElement();
  expect(
    screen.queryByText('module.chat.liveVoiceInputHint'),
  ).not.toBeInTheDocument();
  expect(
    screen.queryByText('module.chat.liveVoicePrivacyNotice'),
  ).not.toBeInTheDocument();
});

it.each(['checking', 'warming', 'unavailable'] as const)(
  'retains admission gates but shows only actual failures (%s)',
  readiness => {
    const controller = mockLiveVoiceController({
      readiness,
      anchorElementBid: 'anchor',
      errorCode: 'server_error',
      retryable: true,
    });
    render(
      <>
        <LiveVoiceFollowUpInput
          {...inputProps}
          controller={controller}
          target={target}
        />
        <LiveVoiceFollowUpControls
          controller={controller}
          target={target}
        />
      </>,
    );
    const action = screen.getByRole('button', {
      name: 'module.chat.liveVoiceSend',
    });
    expect(action).toBeDisabled();
    expect(action.querySelector('.lucide-arrow-up')).toHaveClass('shown');
    expect(action.querySelector('.lucide-audio-lines')).toBeNull();
    fireEvent.click(action);
    fireEvent.keyDown(screen.getByRole('textbox'), { key: 'Enter' });
    expect(inputProps.onSend).not.toHaveBeenCalled();
    expect(
      screen.queryByRole('button', { name: 'module.chat.liveVoiceRetry' }),
    ).not.toBeInTheDocument();
    expect(screen.getByRole('status')).toBeEmptyDOMElement();
    expect(screen.getByRole('alert')).toHaveTextContent(
      'module.chat.liveVoiceErrors.server_error',
    );
    expect(
      screen.queryByText('module.chat.liveVoiceErrors.network_error'),
    ).not.toBeInTheDocument();
    expect(controller.startMicrophone).not.toHaveBeenCalled();
  },
);

it('offers voice only after Live is ready and keeps an existing call stoppable', () => {
  const controller = mockLiveVoiceController();
  const input = (voice: typeof controller, value = '') => (
    <LiveVoiceFollowUpInput
      {...inputProps}
      controller={voice}
      target={target}
      value={value}
    />
  );
  const offline = { ...controller, readiness: 'unavailable' as const };
  const { rerender } = render(input(offline));
  const action = screen.getByRole('button', {
    name: 'module.chat.liveVoiceSend',
  });
  rerender(input(controller));
  expect(action).toHaveAccessibleName('module.chat.liveVoiceStartMicrophone');
  expect(action.querySelector('.lucide-audio-lines')).toHaveClass('shown');
  expect(action).toBeEnabled();
  rerender(input(offline, '  '));
  expect(action).toHaveAccessibleName('module.chat.liveVoiceSend');
  expect(action).toBeDisabled();
  expect(action.querySelector('.lucide-audio-lines')).toBeNull();
  expect(controller.startMicrophone).not.toHaveBeenCalled();

  rerender(
    input({
      ...offline,
      anchorElementBid: 'anchor',
      state: 'speaking',
      open: true,
      microphoneMode: 'muted',
    }),
  );
  expect(action).toHaveAccessibleName('module.chat.liveVoiceEnd');
  fireEvent.click(action);
  expect(controller.end).toHaveBeenCalledTimes(1);
});

// Chrome clicks a button on each Enter keydown, including auto-repeat, unless
// that keydown is cancelled. Space clicks once, on keyup. jsdom does neither,
// so a repeated Enter has to apply the same default action. user-event already
// does that for a normal Enter or Space.
function repeatEnter(button: HTMLElement) {
  if (fireEvent.keyDown(button, { key: 'Enter', repeat: true })) {
    fireEvent.click(button);
  }
}

it('starts voice from a deliberate key on the focused start button', async () => {
  const user = userEvent.setup();
  const controller = mockLiveVoiceController();
  const onSend = jest.fn();
  const composer = (value: string) => (
    <LiveVoiceFollowUpInput
      {...inputProps}
      controller={controller}
      onSend={onSend}
      target={target}
      value={value}
    />
  );
  const { rerender } = render(composer('Question'));
  const draft = screen.getByRole('textbox');
  const action = screen.getByRole('button', {
    name: 'module.chat.liveVoiceSend',
  });

  action.focus();
  await user.keyboard('{Enter}');
  expect(onSend).toHaveBeenCalledTimes(1);
  expect(onSend).toHaveBeenCalledWith('button');
  expect(controller.startMicrophone).not.toHaveBeenCalled();

  rerender(composer(''));
  const start = screen.getByRole('button', {
    name: 'module.chat.liveVoiceStartMicrophone',
  });
  expect(start).toBe(action);
  start.focus();
  repeatEnter(start);
  expect(controller.startMicrophone).not.toHaveBeenCalled();

  await user.keyboard('{Enter}');
  expect(controller.startMicrophone).toHaveBeenCalledTimes(1);
  expect(controller.startMicrophone).toHaveBeenCalledWith(target);
  await user.keyboard(' ');
  expect(controller.startMicrophone).toHaveBeenCalledTimes(2);
  expect(controller.startMicrophone).toHaveBeenLastCalledWith(target);

  draft.focus();
  fireEvent.keyDown(draft, { key: 'Enter' });
  expect(onSend).toHaveBeenCalledTimes(1);
  expect(controller.startMicrophone).toHaveBeenCalledTimes(2);
});

it('renders compact manual controls without opening a dialog or microphone', () => {
  const controller = mockLiveVoiceController();
  render(
    <LiveVoiceFollowUpInput
      {...inputProps}
      controller={controller}
      target={target}
    />,
  );
  expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
  expect(controller.start).not.toHaveBeenCalled();
  expect(controller.startMicrophone).not.toHaveBeenCalled();
  fireEvent.click(
    screen.getByRole('button', {
      name: 'module.chat.liveVoiceStartMicrophone',
    }),
  );
  expect(controller.startMicrophone).toHaveBeenCalledWith(target);
});

it('does not call microphone-off listening and keeps errors in the original input area', () => {
  const controller = mockLiveVoiceController({
    anchorElementBid: 'anchor',
    open: true,
    state: 'listening',
    microphoneError: 'microphone_denied',
  });
  render(
    <LiveVoiceFollowUpControls
      controller={controller}
      target={target}
    />,
  );
  expect(screen.queryByRole('status')).not.toBeInTheDocument();
  expect(screen.getByRole('alert')).toHaveTextContent(
    'module.chat.liveVoiceMicrophoneOptional',
  );
  expect(screen.queryByRole('button')).not.toBeInTheDocument();
});

it('retains the credential cooldown and recovers through the microphone rather than a retry button', () => {
  const controller = mockLiveVoiceController({
    anchorElementBid: 'anchor',
    errorCode: 'network_error',
    retryAvailableAt: Date.now() + 30000,
  });
  const { rerender } = render(
    <>
      <LiveVoiceFollowUpInput
        {...inputProps}
        controller={controller}
        target={target}
      />
      <LiveVoiceFollowUpControls
        controller={controller}
        target={target}
      />
    </>,
  );
  expect(
    screen.queryByRole('button', { name: 'module.chat.liveVoiceRetry' }),
  ).not.toBeInTheDocument();
  expect(
    screen.getByRole('button', {
      name: 'module.chat.liveVoiceStartMicrophone',
    }),
  ).toBeDisabled();
  expect(screen.getByRole('alert')).toHaveTextContent(
    'module.chat.liveVoiceErrors.network_error',
  );
  expect(
    screen.queryByText('module.chat.liveVoiceRetryAvailableAt'),
  ).not.toBeInTheDocument();
  rerender(
    <LiveVoiceFollowUpInput
      {...inputProps}
      controller={{ ...controller, retryAvailableAt: null, retryable: true }}
      target={target}
    />,
  );
  fireEvent.click(
    screen.getByRole('button', {
      name: 'module.chat.liveVoiceStartMicrophone',
    }),
  );
  expect(controller.startMicrophone).toHaveBeenCalledWith(target);
  expect(controller.retry).not.toHaveBeenCalled();
});

it('shows no paused hint and resumes only through deliberate input', () => {
  const controller = mockLiveVoiceController({
    anchorElementBid: 'anchor',
    open: true,
    state: 'listening',
    paused: true,
  });
  render(
    <>
      <LiveVoiceFollowUpInput
        {...inputProps}
        controller={controller}
        target={target}
      />
      <LiveVoiceFollowUpControls
        controller={controller}
        target={target}
      />
    </>,
  );
  expect(screen.getByRole('status')).toBeEmptyDOMElement();
  expect(controller.start).not.toHaveBeenCalled();
  expect(controller.startMicrophone).not.toHaveBeenCalled();
  expect(controller.sendText).not.toHaveBeenCalled();
  const microphone = screen.getByRole('button', {
    name: 'module.chat.liveVoiceStartMicrophone',
  });
  expect(microphone).toBeEnabled();
  expect(microphone).not.toHaveAttribute('aria-pressed');
  fireEvent.click(microphone);
  expect(controller.startMicrophone).toHaveBeenCalledWith(target);
  expect(
    screen.queryByRole('button', { name: 'module.chat.liveVoiceEnd' }),
  ).not.toBeInTheDocument();
});

it('does not expose internal session expiry or warnings', () => {
  render(
    <LiveVoiceFollowUpControls
      controller={mockLiveVoiceController({
        anchorElementBid: 'anchor',
        warning: true,
        endReason: 'timeout',
      })}
      target={target}
    />,
  );
  expect(screen.queryByRole('status')).not.toBeInTheDocument();
  expect(
    screen.queryByText('module.chat.liveVoiceTimeWarning'),
  ).not.toBeInTheDocument();
  expect(
    screen.queryByText('module.chat.liveVoiceTimedOut'),
  ).not.toBeInTheDocument();
  expect(screen.queryByRole('alert')).not.toBeInTheDocument();
});

it('does not show pause state belonging to another input anchor', () => {
  render(
    <LiveVoiceFollowUpControls
      controller={mockLiveVoiceController({
        anchorElementBid: 'another-anchor',
        open: true,
        state: 'listening',
        paused: true,
      })}
      target={target}
    />,
  );
  expect(screen.queryByRole('status')).not.toBeInTheDocument();
  expect(
    screen.queryByRole('button', { name: 'module.chat.liveVoiceEnd' }),
  ).not.toBeInTheDocument();
});

it.each(['live', 'muted'] as const)(
  'shows only the %s microphone and Send while drafting in GPT Live',
  microphoneMode => {
    const controller = mockLiveVoiceController({
      liveProvider: 'openai',
      anchorElementBid: 'anchor',
      open: true,
      state: 'listening',
      microphoneMode,
    });
    const composer = (value: string, textPending = false) => (
      <LiveVoiceFollowUpInput
        {...inputProps}
        target={target}
        controller={{ ...controller, textPending }}
        value={value}
      />
    );
    const { rerender } = render(composer('Can you show me?'));
    const mic = screen.getByRole('button', {
      name:
        microphoneMode === 'live'
          ? 'module.chat.liveVoiceMute'
          : 'module.chat.liveVoiceUnmute',
    });
    const action = screen.getByRole('button', {
      name: 'module.chat.liveVoiceSend',
    });
    expect(screen.getAllByRole('button')).toEqual([mic, action]);
    rerender(composer('Can you show me?', true));
    expect(action).toHaveAccessibleName('module.chat.liveVoiceEnd');
    repeatEnter(action);
    expect(controller.end).not.toHaveBeenCalled();
    rerender(composer(''));
    expect(action).toHaveAccessibleName('module.chat.liveVoiceEnd');
    fireEvent.click(action);
    expect(controller.end).toHaveBeenCalledTimes(1);
  },
);

it('keeps the same X and teacher ring while toggling only the microphone', () => {
  const controller = mockLiveVoiceController({
    anchorElementBid: 'anchor',
    open: true,
    state: 'speaking',
    microphoneMode: 'live',
  });
  const input = (voice: typeof controller) => (
    <LiveVoiceFollowUpInput
      {...inputProps}
      controller={voice}
      target={target}
    />
  );
  const { rerender } = render(input(controller));
  const end = screen.getByRole('button', { name: 'module.chat.liveVoiceEnd' });
  const mic = screen.getByRole('button', { name: 'module.chat.liveVoiceMute' });
  expect(mic.querySelector('svg.lucide-mic')).toHaveClass('microphoneOn');
  expect(end.querySelector('svg.lucide-x')).toBeInTheDocument();
  fireEvent.click(mic);
  expect(controller.toggleMuted).toHaveBeenCalledTimes(1);
  rerender(input({ ...controller, microphoneMode: 'muted' }));
  expect(
    screen.getByRole('button', { name: 'module.chat.liveVoiceUnmute' }),
  ).toBe(mic);
  expect(mic.querySelector('svg.lucide-mic-off')).toBeInTheDocument();
  expect(mic.querySelector('svg')).not.toHaveClass('microphoneOn');
  expect(screen.getByRole('button', { name: 'module.chat.liveVoiceEnd' })).toBe(
    end,
  );
  expect(end).toHaveClass('voiceActive');
  expect(screen.getByRole('status')).toHaveTextContent(
    'module.chat.liveVoiceActive',
  );
  fireEvent.click(mic);
  expect(controller.toggleMuted).toHaveBeenCalledTimes(2);
  expect(controller.end).not.toHaveBeenCalled();
  fireEvent.click(end);
  expect(controller.end).toHaveBeenCalledTimes(1);
  expect(controller.pause).not.toHaveBeenCalled();
  expect(controller.stopMicrophone).not.toHaveBeenCalled();
  expect(controller.startMicrophone).not.toHaveBeenCalled();
});

it('does not duplicate the microphone below the input', () => {
  render(
    <LiveVoiceFollowUpControls
      controller={mockLiveVoiceController()}
      target={target}
    />,
  );
  expect(
    screen.queryByRole('button', {
      name: 'module.chat.liveVoiceStartMicrophone',
    }),
  ).not.toBeInTheDocument();
});

it('does not label an active usable connection as failed because its background readiness probe failed', () => {
  const { container } = render(
    <LiveVoiceFollowUpControls
      controller={mockLiveVoiceController({
        anchorElementBid: 'anchor',
        state: 'listening',
        readiness: 'unavailable',
      })}
      target={target}
    />,
  );
  expect(container).toBeEmptyDOMElement();
});

it.each([
  'connecting',
  'listening',
  'speaking',
  'reconnecting',
  'ended',
] as const)(
  'shows no extra information or session actions in normal state %s',
  state => {
    const { container } = render(
      <LiveVoiceFollowUpControls
        controller={mockLiveVoiceController({
          anchorElementBid: 'anchor',
          state,
          retryable: true,
        })}
        target={target}
      />,
    );
    expect(container).toBeEmptyDOMElement();
  },
);

it.each(['checking', 'warming', 'ready'] as const)(
  'does not announce preparation (%s)',
  readiness => {
    const { container } = render(
      <LiveVoiceFollowUpControls
        controller={mockLiveVoiceController({ readiness })}
        target={target}
      />,
    );
    expect(container).toBeEmptyDOMElement();
  },
);

it('keeps capture stoppable during reconnection but gates a pending start', () => {
  const controller = mockLiveVoiceController({
    anchorElementBid: 'anchor',
    microphoneMode: 'muted',
    open: true,
    state: 'reconnecting',
    microphonePending: true,
  });
  const { rerender } = render(
    <LiveVoiceFollowUpInput
      {...inputProps}
      controller={controller}
      target={target}
    />,
  );
  const action = screen.getByRole('button', {
    name: 'module.chat.liveVoiceEnd',
  });
  expect(
    screen.getByRole('button', { name: 'module.chat.liveVoiceUnmute' }),
  ).toBeDisabled();
  expect(action).toHaveAttribute('aria-busy', 'true');
  expect(action).toBeEnabled();
  fireEvent.click(action);
  expect(controller.end).toHaveBeenCalledTimes(1);
  rerender(
    <LiveVoiceFollowUpInput
      {...inputProps}
      controller={{ ...controller, state: 'connecting', microphoneMode: 'off' }}
      target={target}
    />,
  );
  expect(action).toBeDisabled();
  fireEvent.click(action);
  expect(controller.startMicrophone).not.toHaveBeenCalled();
});

it.each([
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
  'unknown',
] as const)(
  'shows the specific %s error even when readiness is unavailable',
  errorCode => {
    render(
      <LiveVoiceFollowUpControls
        target={target}
        controller={mockLiveVoiceController({
          anchorElementBid: 'anchor',
          readiness: 'unavailable',
          state: 'ended',
          errorCode,
        })}
      />,
    );
    expect(screen.getByRole('alert')).toHaveTextContent(
      `module.chat.liveVoiceErrors.${errorCode} (${errorCode})`,
    );
  },
);

it('shows the stable reason and close code but no raw provider description', () => {
  render(
    <LiveVoiceFollowUpControls
      target={target}
      controller={mockLiveVoiceController({
        anchorElementBid: 'anchor',
        errorCode: 'network_error',
        errorDiagnostic: { stage: 'websocket', websocketCloseCode: 1006 },
      })}
    />,
  );
  expect(screen.getByRole('alert')).toHaveTextContent(
    'network_error; WebSocket 1006',
  );
  expect(screen.getByRole('alert')).toHaveTextContent(
    'module.chat.liveVoiceErrorStages.websocket',
  );
});

it.each(LIVE_FOLLOW_UP_CAPACITY_SCOPES)(
  'shows capacity scope %s in the existing alert',
  scope => {
    render(
      <LiveVoiceFollowUpControls
        controller={mockLiveVoiceController({
          anchorElementBid: 'anchor',
          errorCode: 'capacity_exceeded',
          errorDiagnostic: {
            stage: 'session_create',
            reason: 'capacity_exceeded',
            capacityScopes: [scope],
          },
        })}
        target={target}
      />,
    );
    expect(screen.getByRole('alert')).toHaveTextContent(
      `module.chat.liveVoiceCapacityScopes.${scope}`,
    );
    expect(screen.getByRole('alert')).toHaveTextContent('(capacity_exceeded)');
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
  },
);

it('uses the same level for either speaker, stops sampling for reduced motion and cleans up on exit', () => {
  const previous = Object.getOwnPropertyDescriptor(window, 'matchMedia');
  const media = Object.assign(new EventTarget(), { matches: false });
  Object.defineProperty(window, 'matchMedia', {
    configurable: true,
    value: () => media,
  });
  let tick: FrameRequestCallback;
  const request = jest
    .spyOn(window, 'requestAnimationFrame')
    .mockImplementation(cb => {
      tick = cb;
      return 10;
    });
  const cancel = jest
    .spyOn(window, 'cancelAnimationFrame')
    .mockImplementation(() => {});
  try {
    const readVoiceLevel = jest.fn(() => 0);
    const controller = mockLiveVoiceController({
      readVoiceLevel,
      open: true,
      microphoneMode: 'live',
      state: 'listening',
      anchorElementBid: 'anchor',
    });
    const composer = (voice: typeof controller) => (
      <LiveVoiceFollowUpInput
        {...inputProps}
        target={target}
        controller={voice}
      />
    );
    const { rerender, unmount } = render(composer(controller));
    const action = screen.getByRole('button', {
      name: 'module.chat.liveVoiceEnd',
    });
    const level = () => Number(action.style.getPropertyValue('--voice-level'));
    const silence = () =>
      Number(action.style.getPropertyValue('--voice-silence'));
    // A full silent breath is about 2px of diameter change on desktop.
    tick!(0);
    expect(silence()).toBe(1);
    expect(level()).toBe(0);
    tick!(625);
    expect(level()).toBeCloseTo(0.16);
    tick!(1250);
    expect(level()).toBeCloseTo(0.32);
    tick!(2500);
    expect(level()).toBe(0);

    // At the crest of a breath, speech still uses the original response.
    readVoiceLevel.mockReturnValue(1);
    tick!(4500);
    expect(silence()).toBe(0);
    expect(level()).toBeCloseTo(0.473, 3);
    rerender(
      composer({ ...controller, state: 'speaking', microphoneMode: 'muted' }),
    );
    tick!(4516);
    expect(level()).toBeCloseTo(0.673, 3);

    // A gap between syllables should decay normally before breathing resumes.
    readVoiceLevel.mockReturnValue(0);
    tick!(4532);
    expect(silence()).toBe(0);
    expect(level()).toBeCloseTo(0.61);
    for (let t = 4548; t < 6250; t += 16) tick!(t);
    tick!(6250);
    expect(silence()).toBe(1);
    expect(level()).toBeCloseTo(0.32);
    expect(
      screen.getByRole('button', { name: 'module.chat.liveVoiceEnd' }),
    ).toBe(action);
    media.matches = true;
    media.dispatchEvent(new Event('change'));
    expect(cancel).toHaveBeenCalledWith(10);
    expect(action.style.getPropertyValue('--voice-level')).toBe('');
    expect(action.style.getPropertyValue('--voice-silence')).toBe('');
    expect(action).toHaveClass('voiceActive');
    media.matches = false;
    media.dispatchEvent(new Event('change'));
    tick!(6350);
    expect(level()).toBeGreaterThan(0);
    unmount();
    expect(action.style.getPropertyValue('--voice-level')).toBe('');
    expect(action.style.getPropertyValue('--voice-silence')).toBe('');
    request.mockClear();
    media.dispatchEvent(new Event('change'));
    expect(request).not.toHaveBeenCalled();
  } finally {
    request.mockRestore();
    cancel.mockRestore();
    if (previous) Object.defineProperty(window, 'matchMedia', previous);
    else Reflect.deleteProperty(window, 'matchMedia');
  }
});

it('keeps a second passage blocked while the first owns a paused session', () => {
  const controller = mockLiveVoiceController({
    open: true,
    paused: true,
    anchorElementBid: 'other',
    state: 'listening',
  });
  render(
    <LiveVoiceFollowUpInput
      {...inputProps}
      controller={controller}
      target={target}
    />,
  );
  expect(screen.getByText('module.chat.liveVoiceBusy')).toBeVisible();
  const start = screen.getByRole('button', {
    name: 'module.chat.liveVoiceStartMicrophone',
  });
  expect(start).toBeDisabled();
  fireEvent.click(start);
  expect(controller.startMicrophone).not.toHaveBeenCalled();
  expect(controller.close).not.toHaveBeenCalled();
});
