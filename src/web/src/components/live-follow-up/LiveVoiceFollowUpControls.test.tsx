import { LIVE_FOLLOW_UP_CAPACITY_SCOPES } from '@/lib/live-voice-capacity-scopes';
import mockEnglishChat from '@i18n/en-US/modules/chat.json';
import React from 'react';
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
    expect(
      screen.getByRole('button', {
        name: 'module.chat.liveVoiceStartMicrophone',
      }),
    ).toBeDisabled();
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
  expect(microphone).toHaveAttribute('aria-pressed', 'false');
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

it('keeps microphone state and deliberate off analytics on the input action', () => {
  const controller = mockLiveVoiceController({
    anchorElementBid: 'anchor',
    open: true,
    state: 'listening',
    muted: false,
  });
  render(
    <LiveVoiceFollowUpInput
      {...inputProps}
      controller={controller}
      target={target}
    />,
  );
  const microphone = screen.getByRole('button', {
    name: 'module.chat.liveVoiceStopMicrophone',
  });
  expect(microphone).toHaveAttribute('aria-pressed', 'true');
  fireEvent.click(microphone);
  expect(controller.stopMicrophone).toHaveBeenCalledWith(true);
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
    muted: false,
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
  const action = screen.getByRole('button');
  expect(action).toHaveAttribute('aria-busy', 'true');
  expect(action).toBeEnabled();
  fireEvent.click(action);
  expect(controller.stopMicrophone).toHaveBeenCalledWith(true);
  rerender(
    <LiveVoiceFollowUpInput
      {...inputProps}
      controller={{ ...controller, state: 'connecting', muted: true }}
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
      muted: false,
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
    const action = screen.getByRole('button');
    const level = () => Number(action.style.getPropertyValue('--voice-level'));
    tick!(0);
    const quiet = level();
    tick!(1500);
    expect(level()).toBeGreaterThan(quiet);
    readVoiceLevel.mockReturnValue(1);
    tick!(1516);
    const speaking = level();
    expect(speaking).toBeGreaterThan(0.15);
    rerender(composer({ ...controller, state: 'speaking' }));
    tick!(1532);
    expect(level()).toBeGreaterThan(speaking);
    expect(screen.getByRole('button')).toBe(action);
    media.matches = true;
    media.dispatchEvent(new Event('change'));
    expect(cancel).toHaveBeenCalledWith(10);
    expect(action.style.getPropertyValue('--voice-level')).toBe('');
    expect(action).toHaveClass('voiceActive');
    media.matches = false;
    media.dispatchEvent(new Event('change'));
    tick!(1600);
    expect(level()).toBeGreaterThan(0);
    unmount();
    expect(action.style.getPropertyValue('--voice-level')).toBe('');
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
