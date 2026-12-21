import React from 'react';
import userEvent from '@testing-library/user-event';
import {
  act,
  fireEvent,
  render,
  screen,
  waitFor,
} from '@testing-library/react';
import englishCore from '@i18n/en-US/common/core.json';
import chineseCore from '@i18n/zh-CN/common/core.json';
import AskBlock from './AskBlock';
import { useEnvStore } from '@/store/env-store';
import { DictationAvailability } from '@/components/follow-up-dictation/dictation-availability';
import { AppContext } from '../app-context';
import { BLOCK_TYPE, SSE_OUTPUT_TYPE } from '@/api/learning';
import { toast, toastOnce } from '@/hooks/use-toast';
import { useAskStateStore } from './use-ask-state-store';
import { mockLiveVoiceController } from '@/components/live-follow-up/live-voice-follow-up.test-support';

const mockTrackEvent = jest.fn();
let mockLanguage = 'zh-CN';

jest.mock('react-i18next', () => ({
  useTranslation: () => ({
    t: (key: string) => {
      const catalog = mockLanguage === 'zh-CN' ? chineseCore : englishCore;
      switch (key) {
        case 'common.core.expand':
          return catalog.expand;
        case 'common.core.collapse':
          return catalog.collapse;
        case 'common.core.close':
          return catalog.close;
        default:
          return key;
      }
    },
    i18n: {
      language: mockLanguage,
      resolvedLanguage: mockLanguage,
    },
  }),
}));

jest.mock('i18next', () => ({
  t: (key: string) => key,
}));

// Production embeds locale metadata through Next config; Jest has no build env.
jest.mock('@/lib/i18n-locales', () => ({
  isRtlLocale: (locale: string) => ['ar-SA', 'ur-PK'].includes(locale),
}));

jest.mock('@/lib/markdown-utils', () => ({
  fixMarkdownStream: (_previous: string, delta: string) => delta,
}));

jest.mock('markdown-flow-ui/renderer', () => ({
  ContentRender: ({
    content,
    locale,
    lang,
    enableTypewriter,
    typewriterPacing,
    typingSpeed,
  }: {
    content: string;
    locale?: string;
    lang?: string;
    enableTypewriter?: boolean;
    typewriterPacing?: 'fixed' | 'content-aware';
    typingSpeed?: number;
  }) => (
    <div
      data-testid='follow-up-answer'
      data-locale={locale}
      lang={lang}
      data-typewriter={String(Boolean(enableTypewriter))}
      data-typewriter-pacing={typewriterPacing}
      data-typing-speed={typingSpeed}
    >
      {content}
    </div>
  ),
  MarkdownFlowInput: ({
    disabled,
    locale,
    lang,
    value,
    onChange,
    onSend,
    sendShortcut,
    textareaClassName,
  }: {
    disabled?: boolean;
    locale?: string;
    lang?: string;
    value: string;
    onChange: (event: React.ChangeEvent<HTMLTextAreaElement>) => void;
    onSend: () => void;
    sendShortcut?: 'enter' | 'none';
    textareaClassName?: string;
  }) => (
    <div
      data-testid='ask-input-wrapper'
      data-locale={locale}
      lang={lang}
      data-send-shortcut={sendShortcut}
    >
      <textarea
        disabled={disabled}
        aria-label='ask-input'
        className={textareaClassName}
        value={value}
        onChange={onChange}
        onKeyDown={event => {
          if (
            sendShortcut === 'enter' &&
            event.key === 'Enter' &&
            !event.shiftKey &&
            !event.nativeEvent.isComposing
          ) {
            onSend();
          }
        }}
      />
      <button onClick={onSend}>send</button>
    </div>
  ),
}));

jest.mock('@/hooks/use-toast', () => ({
  toast: jest.fn(),
  toastOnce: jest.fn(),
}));

jest.mock('@/hooks/use-tracking', () => ({
  useTracking: () => ({ trackEvent: mockTrackEvent }),
}));

jest.mock('next/image', () => {
  return function MockImage({ alt, src }: { alt?: string; src?: string }) {
    return (
      <img
        alt={alt || ''}
        src={src || ''}
      />
    );
  };
});

jest.mock('@/assets/learner/light/icon-shifu.svg', () => ({
  __esModule: true,
  default: '/icon_shifu.svg',
}));

let mockIsCurrentUserCourseOwner: boolean | null = false;

jest.mock('@/store/use-course-store', () => ({
  useCourseStore: (
    selector?: (state: {
      courseAvatar: string;
      isCurrentUserCourseOwner: boolean | null;
    }) => unknown,
  ) => {
    const state = {
      courseAvatar: '',
      get isCurrentUserCourseOwner() {
        return mockIsCurrentUserCourseOwner;
      },
    };
    return selector ? selector(state) : state;
  },
}));

const mockSystemState: {
  showLearningModeToggle: boolean;
  learningMode: 'read' | 'listen' | 'classroom';
} = {
  showLearningModeToggle: true,
  learningMode: 'read',
};

jest.mock('@/store/use-system-store', () => ({
  useSystemStore: (selector?: (state: typeof mockSystemState) => unknown) => {
    return selector ? selector(mockSystemState) : mockSystemState;
  },
}));

const mockCheckIsRunning = jest.fn();
const mockGetRunMessage = jest.fn();
const mockTranscribe = jest.fn();
const mockPermission = jest.fn();
const mockActivate = jest.fn();
jest.mock('@/components/live-follow-up/live-voice-follow-up-audio', () => ({
  LiveVoiceFollowUpAudio: {
    requestMicrophone: (...args: unknown[]) => mockPermission(...args),
    activate: (...args: unknown[]) => mockActivate(...args),
  },
}));

jest.mock('@/api/learning', () => ({
  transcribeFollowUp: (...args: unknown[]) => mockTranscribe(...args),
  BLOCK_TYPE: {
    CONTENT: 'content',
    INTERACTION: 'interaction',
    ASK: 'ask',
    ANSWER: 'answer',
    ERROR: 'error_message',
  },
  SSE_INPUT_TYPE: {
    NORMAL: 'normal',
    ASK: 'ask',
  },
  SSE_OUTPUT_TYPE: {
    ELEMENT: 'element',
    CONTENT: 'content',
    ERROR: 'error',
    BREAK: 'break',
    ASK: 'ask',
    TEXT_END: 'done',
    HEARTBEAT: 'heartbeat',
  },
  checkIsRunning: (...args: unknown[]) => mockCheckIsRunning(...args),
  getRunMessage: (...args: unknown[]) => mockGetRunMessage(...args),
}));

type Listener = (event?: Event) => void;

class MockRunSource {
  readyState = 0;

  private listeners = new Map<string, Listener[]>();

  addEventListener = jest.fn((type: string, listener: Listener) => {
    const existing = this.listeners.get(type) ?? [];
    existing.push(listener);
    this.listeners.set(type, existing);
  });

  close = jest.fn(() => {
    this.readyState = 2;
    this.emit('readystatechange');
  });

  emit(type: string, event?: Event) {
    for (const listener of this.listeners.get(type) ?? []) {
      listener(event);
    }
  }
}

describe('AskBlock', () => {
  it('uses the selected language for both fullscreen states and closes the mobile panel', () => {
    const onToggleAskExpanded = jest.fn();
    const mobilePanel = () => (
      <AppContext.Provider
        value={{
          isLoggedIn: false,
          mobileStyle: true,
          userInfo: null,
          theme: 'light',
          frameLayout: 0,
        }}
      >
        <AskBlock
          className='listen-slide-ask-block'
          shifu_bid='course-1'
          outline_bid='lesson-1'
          element_bid='element-1'
          isExpanded
          onToggleAskExpanded={onToggleAskExpanded}
        />
      </AppContext.Provider>
    );
    mockLanguage = 'en-US';
    try {
      const { rerender } = render(mobilePanel());
      fireEvent.click(screen.getByRole('button', { name: 'Expand' }));
      expect(
        screen.getByRole('button', { name: 'Collapse' }),
      ).toBeInTheDocument();
      mockLanguage = 'zh-CN';
      rerender(mobilePanel());
      fireEvent.click(screen.getByRole('button', { name: '收起' }));
      expect(screen.getByRole('button', { name: '展开' })).toBeInTheDocument();
      fireEvent.click(screen.getByRole('button', { name: '关闭' }));
      expect(onToggleAskExpanded).toHaveBeenCalledWith('element-1');
    } finally {
      mockLanguage = 'zh-CN';
    }
  });

  it('uses the selected language for the desktop panel close control', () => {
    const onToggleAskExpanded = jest.fn();
    render(
      <AppContext.Provider
        value={{
          isLoggedIn: false,
          mobileStyle: false,
          userInfo: null,
          theme: 'light',
          frameLayout: 0,
        }}
      >
        <AskBlock
          className='listen-slide-ask-block'
          shifu_bid='course-1'
          outline_bid='lesson-1'
          element_bid='element-1'
          isExpanded
          onToggleAskExpanded={onToggleAskExpanded}
        />
      </AppContext.Provider>,
    );
    fireEvent.click(screen.getByRole('button', { name: '关闭' }));
    expect(onToggleAskExpanded).toHaveBeenCalledWith('element-1');
  });

  it('disables unready Live input while retaining its draft and history', () => {
    const controller = mockLiveVoiceController();
    const props = {
      shifu_bid: 'course-1',
      outline_bid: 'lesson-1',
      element_bid: 'element-1',
      isExpanded: true,
      followUpMode: 'live_voice' as const,
    };
    const { rerender } = render(
      <AskBlock
        {...props}
        liveVoice={controller}
      />,
    );
    fireEvent.change(screen.getByRole('textbox'), {
      target: { value: 'Keep my draft' },
    });
    rerender(
      <AskBlock
        {...props}
        liveVoice={{ ...controller, readiness: 'warming' }}
      />,
    );
    expect(screen.getByRole('textbox')).toBeDisabled();
    expect(screen.getByRole('textbox')).toHaveValue('Keep my draft');
    expect(controller.sendText).not.toHaveBeenCalled();
    expect(
      mockTrackEvent.mock.calls.map(([, payload]) => payload.state),
    ).toEqual(['ready', 'warming']);
    rerender(
      <AskBlock
        {...props}
        liveVoice={controller}
      />,
    );
    expect(screen.getByRole('textbox')).toBeEnabled();
    expect(screen.getByRole('textbox')).toHaveValue('Keep my draft');
    expect(mockTrackEvent).toHaveBeenCalledTimes(2);
  });

  it.each([
    { preview_mode: true },
    { isExpanded: false },
    { liveVoice: undefined },
    { followUpMode: 'disabled' as const },
  ])('does not count unexposed or excluded readiness (%j)', overrides => {
    render(
      <AskBlock
        shifu_bid='course-1'
        outline_bid='lesson-1'
        element_bid='element-1'
        isExpanded
        followUpMode='live_voice'
        liveVoice={mockLiveVoiceController({ readiness: 'warming' })}
        {...overrides}
      />,
    );
    expect(mockTrackEvent).not.toHaveBeenCalled();
  });

  it('counts an active listen input as ready even while the service probe is warming', () => {
    render(
      <AskBlock
        shifu_bid='course-1'
        outline_bid='lesson-1'
        element_bid='element-1'
        isExpanded
        followUpMode='live_voice'
        liveVoiceSurface='listen_player'
        liveVoice={mockLiveVoiceController({
          readiness: 'warming',
          anchorElementBid: 'element-1',
          state: 'listening',
        })}
      />,
    );
    expect(screen.getByRole('textbox')).toBeEnabled();
    expect(mockTrackEvent).toHaveBeenCalledWith(
      'learner_voice_follow_up_readiness',
      {
        shifu_bid: 'course-1',
        outline_bid: 'lesson-1',
        learning_mode: 'listen',
        surface: 'listen_player',
        state: 'ready',
        initial: true,
      },
    );
  });

  it.each([
    { followUpMode: 'text' as const },
    { followUpMode: 'live_voice' as const, readonlyHistory: true },
    { followUpMode: 'live_voice' as const, printMode: true },
  ])(
    'does not probe ordinary or readonly follow-up surfaces (%j)',
    overrides => {
      const controller = mockLiveVoiceController();
      render(
        <AskBlock
          shifu_bid='course-1'
          outline_bid='lesson-1'
          element_bid='element-1'
          isExpanded
          liveVoice={controller}
          {...overrides}
        />,
      );
      expect(controller.prepare).not.toHaveBeenCalled();
      expect(mockTrackEvent).not.toHaveBeenCalled();
    },
  );
  it.each(['ar-SA', 'ur-PK'])(
    'mirrors the shared Live action in %s',
    language => {
      mockLanguage = language;
      render(
        <AskBlock
          shifu_bid='course-1'
          outline_bid='lesson-1'
          element_bid='element-1'
          isExpanded
          followUpMode='live_voice'
          liveVoice={mockLiveVoiceController()}
        />,
      );
      const composer = screen.getByRole('textbox').closest('[dir]');
      expect(composer).toHaveAttribute('dir', 'rtl');
      expect(composer).toContainElement(
        screen.getByRole('button', {
          name: 'module.chat.liveVoiceStartMicrophone',
        }),
      );
    },
  );

  it('leaves the ordinary text input without a voice adornment', () => {
    render(
      <AskBlock
        shifu_bid='course-1'
        outline_bid='lesson-1'
        element_bid='element-1'
        isExpanded
      />,
    );
    expect(screen.getAllByRole('textbox')).toHaveLength(1);
    expect(screen.getByTestId('ask-input-wrapper')).toContainElement(
      screen.getByRole('textbox'),
    );
    expect(
      screen.queryByRole('button', {
        name: 'module.chat.liveVoiceStartMicrophone',
      }),
    ).not.toBeInTheDocument();
  });

  it('leaves unknown follow-up language unset with Spanish MarkdownFlow controls', () => {
    mockLanguage = 'es-ES';
    render(
      <AskBlock
        shifu_bid='course-1'
        outline_bid='lesson-1'
        element_bid='element-1'
        isExpanded
        askList={[{ type: BLOCK_TYPE.ANSWER, content: 'English reply' }]}
      />,
    );

    expect(screen.getByTestId('ask-input-wrapper')).toHaveAttribute(
      'data-locale',
      'es-ES',
    );
    expect(screen.getByTestId('ask-input-wrapper')).toHaveAttribute('lang', '');
    expect(screen.getByTestId('follow-up-answer')).toHaveAttribute(
      'data-locale',
      'es-ES',
    );
    expect(screen.getByTestId('follow-up-answer')).toHaveAttribute('lang', '');
  });

  it.each([false, true])(
    'switches one Live action between voice and text without opening the microphone (mobile=%s)',
    async mobileStyle => {
      const liveVoice = mockLiveVoiceController();
      render(
        <AppContext.Provider value={{ mobileStyle } as any}>
          <AskBlock
            shifu_bid='course-1'
            outline_bid='lesson-1'
            element_bid='element-1'
            isExpanded
            followUpMode='live_voice'
            liveVoice={liveVoice}
          />
        </AppContext.Provider>,
      );
      expect(screen.getAllByRole('textbox')).toHaveLength(1);
      expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
      expect(liveVoice.start).not.toHaveBeenCalled();
      expect(liveVoice.startMicrophone).not.toHaveBeenCalled();
      expect(liveVoice.prepare).toHaveBeenCalledTimes(1);
      const composer = screen.getByRole('textbox').closest('[dir]');
      expect(composer).toHaveAttribute('dir', 'ltr');
      expect(composer).toContainElement(
        screen.getByRole('button', {
          name: 'module.chat.liveVoiceStartMicrophone',
        }),
      );
      const action = screen.getByRole('button');
      const draft = screen.getByRole('textbox');
      fireEvent.keyDown(draft, { key: 'Enter' });
      expect(liveVoice.startMicrophone).not.toHaveBeenCalled();
      action.focus();
      const user = userEvent.setup();
      await user.keyboard('{Enter}');
      await user.keyboard(' ');
      expect(liveVoice.startMicrophone).toHaveBeenCalledTimes(2);
      expect(liveVoice.startMicrophone).toHaveBeenCalledWith({
        anchorElementBid: 'element-1',
        surface: 'read_content',
      });
      // A repeated Enter would click again in Chrome unless this keydown is cancelled.
      if (fireEvent.keyDown(action, { key: 'Enter', repeat: true })) {
        fireEvent.click(action);
      }
      expect(liveVoice.startMicrophone).toHaveBeenCalledTimes(2);
      liveVoice.startMicrophone.mockClear();
      fireEvent.change(draft, { target: { value: '   ' } });
      fireEvent.keyDown(draft, { key: 'Enter' });
      expect(liveVoice.sendText).not.toHaveBeenCalled();
      expect(liveVoice.startMicrophone).not.toHaveBeenCalled();
      expect(action).toHaveAccessibleName(
        'module.chat.liveVoiceStartMicrophone',
      );
      fireEvent.change(draft, { target: { value: 'Draft' } });
      expect(action).toHaveAccessibleName('module.chat.liveVoiceSend');
      fireEvent.keyDown(draft, { key: 'Enter', shiftKey: true });
      fireEvent.keyDown(draft, { key: 'Enter', isComposing: true });
      fireEvent.keyDown(draft, { key: 'Enter', keyCode: 229 });
      if (mobileStyle) fireEvent.keyDown(draft, { key: 'Enter' });
      expect(liveVoice.sendText).not.toHaveBeenCalled();
      fireEvent.change(draft, { target: { value: '' } });
      expect(action).toHaveAccessibleName(
        'module.chat.liveVoiceStartMicrophone',
      );
      fireEvent.change(screen.getByRole('textbox'), {
        target: { value: 'Typed question' },
      });
      expect(liveVoice.stopMicrophone).toHaveBeenCalled();
      if (mobileStyle) fireEvent.click(action);
      else
        fireEvent.keyDown(screen.getByRole('textbox'), {
          key: 'Enter',
          code: 'Enter',
        });
      await waitFor(() =>
        expect(liveVoice.sendText).toHaveBeenCalledWith(
          { anchorElementBid: 'element-1', surface: 'read_content' },
          'Typed question',
          mobileStyle ? 'button' : 'keyboard',
        ),
      );
      expect(mockGetRunMessage).not.toHaveBeenCalled();
      expect(mockTrackEvent).toHaveBeenCalledTimes(1);
      expect(mockTrackEvent).toHaveBeenCalledWith(
        'learner_voice_follow_up_readiness',
        {
          shifu_bid: 'course-1',
          outline_bid: 'lesson-1',
          learning_mode: 'read',
          surface: 'read_content',
          state: 'ready',
          initial: true,
        },
      );
      await waitFor(() => expect(screen.getByRole('textbox')).toHaveValue(''));
      expect(screen.getByRole('button')).toBe(action);
      expect(action).toHaveAccessibleName(
        'module.chat.liveVoiceStartMicrophone',
      );
      expect(liveVoice.startMicrophone).not.toHaveBeenCalled();
    },
  );

  it.each([
    { mobileStyle: false, slide: false },
    { mobileStyle: true, slide: false },
    { mobileStyle: false, slide: true },
    { mobileStyle: true, slide: true },
  ])(
    'indicates only this active voice session through speech and silence (%j)',
    ({ mobileStyle, slide }) => {
      const controller = mockLiveVoiceController();
      const surface = slide ? 'listen_player' : 'read_content';
      const panel = (voice: typeof controller) => (
        <AppContext.Provider value={{ mobileStyle } as any}>
          <AskBlock
            shifu_bid='course-1'
            outline_bid='lesson-1'
            element_bid='element-1'
            className={slide ? 'listen-slide-ask-block' : undefined}
            isExpanded
            askList={[{ type: BLOCK_TYPE.ANSWER, content: 'Earlier reply' }]}
            followUpMode='live_voice'
            liveVoiceSurface={surface}
            liveVoice={voice}
          />
        </AppContext.Provider>
      );
      const { rerender } = render(panel(controller));
      expect(screen.queryByLabelText('module.chat.dictationStart')).toBeNull();
      const status = screen.getByRole('status');
      expect(status).toBeEmptyDOMElement();
      expect(status).toHaveClass('sr-only');
      fireEvent.click(
        screen.getByRole('button', {
          name: 'module.chat.liveVoiceStartMicrophone',
        }),
      );
      expect(controller.startMicrophone).toHaveBeenCalledTimes(1);
      expect(controller.startMicrophone).toHaveBeenCalledWith({
        anchorElementBid: 'element-1',
        surface,
      });
      const active = {
        ...controller,
        anchorElementBid: 'element-1',
        open: true,
        microphoneMode: 'live' as const,
        state: 'listening' as const,
      };
      rerender(panel(active));
      expect(status).toHaveTextContent('module.chat.liveVoiceActive');
      expect(
        screen.getByRole('button', {
          name: 'module.chat.liveVoiceEnd',
        }),
      ).toHaveClass('voiceActive');
      rerender(panel({ ...active, inputActive: true }));
      expect(
        screen.getByRole('button', {
          name: 'module.chat.liveVoiceEnd',
        }),
      ).toHaveClass('voiceActive');
      fireEvent.click(
        screen.getByRole('button', { name: 'module.chat.liveVoiceMute' }),
      );
      expect(controller.toggleMuted).toHaveBeenCalledTimes(1);
      rerender(
        panel({ ...active, state: 'speaking', microphoneMode: 'muted' }),
      );
      expect(
        screen.getByRole('button', { name: 'module.chat.liveVoiceUnmute' }),
      ).toBeEnabled();
      expect(
        screen.getByRole('button', {
          name: 'module.chat.liveVoiceEnd',
        }),
      ).toHaveClass('voiceActive');
      fireEvent.click(
        screen.getByRole('button', {
          name: 'module.chat.liveVoiceEnd',
        }),
      );
      expect(controller.end).toHaveBeenCalledTimes(1);
      for (const inactive of [
        { ...active, paused: true },
        { ...active, microphoneMode: 'off' as const },
        { ...active, state: 'ended' as const },
        { ...active, anchorElementBid: 'other' },
        controller,
      ]) {
        rerender(panel(inactive));
        expect(status).toBeEmptyDOMElement();
        expect(status.parentElement?.querySelector('.voiceActive')).toBeNull();
      }
      expect(controller.startMicrophone).toHaveBeenCalledTimes(1);
    },
  );

  it('retains the draft on failed Live delivery and never uses credit/SSE gating', async () => {
    mockIsCurrentUserCourseOwner = null;
    const liveVoice = mockLiveVoiceController({
      sendText: jest.fn().mockResolvedValue(false),
    });
    render(
      <AskBlock
        shifu_bid='course-1'
        outline_bid='lesson-1'
        element_bid='element-1'
        isExpanded
        followUpMode='live_voice'
        liveVoice={liveVoice}
      />,
    );
    fireEvent.change(screen.getByRole('textbox'), {
      target: { value: 'Keep this draft' },
    });
    fireEvent.click(
      screen.getByRole('button', { name: 'module.chat.liveVoiceSend' }),
    );
    await waitFor(() => expect(liveVoice.sendText).toHaveBeenCalledTimes(1));
    expect(screen.getByRole('textbox')).toHaveValue('Keep this draft');
    expect(mockGetRunMessage).not.toHaveBeenCalled();
  });

  it('pauses only its own Live session when the original panel collapses', () => {
    const liveVoice = mockLiveVoiceController({
      anchorElementBid: 'element-1',
      open: true,
      state: 'listening',
    });
    const props = {
      shifu_bid: 'course-1',
      outline_bid: 'lesson-1',
      element_bid: 'element-1',
      followUpMode: 'live_voice' as const,
      liveVoice,
    };
    const { rerender } = render(
      <AskBlock
        {...props}
        isExpanded
      />,
    );
    rerender(
      <AskBlock
        {...props}
        isExpanded={false}
      />,
    );
    expect(liveVoice.pause).toHaveBeenCalledTimes(1);
    expect(liveVoice.close).not.toHaveBeenCalled();
  });

  it('renders Live history with the existing bubbles and no typewriter', () => {
    render(
      <AskBlock
        shifu_bid='course-1'
        outline_bid='lesson-1'
        element_bid='element-1'
        isExpanded
        followUpMode='live_voice'
        readonlyHistory
        askList={[
          {
            type: 'ask',
            content: 'Question',
            element_bid: 'ask-1',
            interaction_mode: 'live_voice',
          },
          {
            type: 'answer',
            content: 'Spoken answer',
            element_bid: 'answer-1',
            interaction_mode: 'live_voice',
            shouldUseTypewriter: false,
          },
        ]}
      />,
    );
    expect(screen.getByText('Question')).toBeInTheDocument();
    expect(screen.getByTestId('follow-up-answer')).toHaveAttribute(
      'data-typewriter',
      'false',
    );
    expect(screen.queryByRole('textbox')).not.toBeInTheDocument();
  });
  let activeRun:
    | {
        source: MockRunSource;
        onMessage: (response: {
          type: string;
          content?: string | Record<string, unknown>;
          is_terminal?: boolean;
        }) => Promise<void> | void;
      }
    | undefined;

  beforeEach(() => {
    jest.clearAllMocks();
    mockLanguage = 'zh-CN';
    activeRun = undefined;
    mockSystemState.showLearningModeToggle = true;
    mockSystemState.learningMode = 'read';
    mockIsCurrentUserCourseOwner = false;
    useAskStateStore.getState().clearLessonScope();
    mockCheckIsRunning.mockResolvedValue({
      is_running: false,
      running_time: 0,
    });
    mockGetRunMessage.mockImplementation(
      (
        _shifuBid: string,
        _outlineBid: string,
        _previewMode: boolean,
        _body: Record<string, unknown>,
        _creditInsufficientAudience: string,
        onMessage: (response: {
          type: string;
          content?: string | Record<string, unknown>;
          is_terminal?: boolean;
        }) => Promise<void> | void,
      ) => {
        const source = new MockRunSource();
        activeRun = { source, onMessage };
        return source;
      },
    );
  });

  describe('follow-up dictation', () => {
    const props = {
      shifu_bid: 'course-1',
      outline_bid: 'lesson-1',
      element_bid: 'element-1',
      isExpanded: true,
    };
    const start = 'module.chat.dictationStart';
    const stop = 'module.chat.dictationStop';
    const send = 'module.chat.liveVoiceSend';
    const micStop = jest.fn();
    const graph = {
      stop: jest.fn().mockResolvedValue(undefined),
      finishCapture: jest.fn().mockResolvedValue(undefined),
      attachMicrophone: jest.fn(),
      setAuthorizationDeadline: jest.fn(),
    };
    let input: (frame: ArrayBuffer) => void;
    const speak = async () => {
      fireEvent.click(screen.getByLabelText(start));
      await screen.findByLabelText(stop);
      input(new Int16Array(16000).fill(2048).buffer);
    };
    const results = () =>
      mockTrackEvent.mock.calls.filter(([name]) =>
        name.startsWith('learner_follow_up_dictation_'),
      );

    beforeEach(() => {
      useEnvStore.setState({ followUpDictationEnabled: true });
      mockTranscribe.mockReset().mockResolvedValue({ text: 'ice float?' });
      mockPermission.mockResolvedValue({
        getTracks: () => [{ stop: micStop }],
        getAudioTracks: () => [],
      });
      mockActivate.mockImplementation(async callbacks => {
        input = callbacks.onInputFrame;
        return graph;
      });
    });
    afterEach(() => useEnvStore.setState({ followUpDictationEnabled: false }));

    it('respects a disabled attempt even on a course with dictation enabled', () => {
      render(
        <DictationAvailability enabled>
          <DictationAvailability enabled={false}>
            <AskBlock {...props} />
          </DictationAvailability>
        </DictationAvailability>,
      );
      expect(screen.queryByLabelText(start)).toBeNull();
      expect(screen.getByLabelText('ask-input')).toBeEnabled();
    });

    it('keeps typing available without offering dictation on a display-only anchor', () => {
      render(
        <AskBlock
          {...props}
          hasDictationAnchor={false}
        />,
      );
      expect(screen.queryByLabelText(start)).toBeNull();
      const input = screen.getByLabelText('ask-input');
      fireEvent.change(input, { target: { value: 'My question' } });
      expect(input).toHaveValue('My question');
      expect(mockPermission).not.toHaveBeenCalled();
      expect(results()).toEqual([]);
    });

    it('only requests permission on click, keeps pauses in one clip and stops into the cursor without asking', async () => {
      render(<AskBlock {...props} />);
      const field = screen.getByLabelText('ask-input') as HTMLTextAreaElement;
      fireEvent.change(field, { target: { value: 'Why does here' } });
      field.setSelectionRange(8, 8);
      expect(mockPermission).not.toHaveBeenCalled();
      await speak();
      input(new Int16Array(32000).buffer);
      expect(screen.queryByRole('textbox')).toBeNull();
      expect(field).toBeInTheDocument();
      expect(screen.queryByText(/\d:\d\d/)).toBeNull();
      expect(mockTranscribe).not.toHaveBeenCalled();
      expect(results()).toEqual([
        ['learner_follow_up_dictation_attempt', { mode: 'text' }],
      ]);
      fireEvent.click(screen.getByLabelText(stop));
      expect(
        await screen.findByRole('textbox', { name: 'ask-input' }),
      ).toHaveValue('Why does ice float? here');
      expect(mockGetRunMessage).not.toHaveBeenCalled();
      expect(micStop).toHaveBeenCalled();
      expect(mockTranscribe).toHaveBeenCalledTimes(1);
      expect(results()).toEqual([
        ['learner_follow_up_dictation_attempt', { mode: 'text' }],
        [
          'learner_follow_up_dictation_result',
          { mode: 'text', action: 'stop', outcome: 'success' },
        ],
      ]);
    });

    it('waits for transcription and sends the combined question once even when tracking fails', async () => {
      let complete!: (response: { text: string }) => void;
      mockTranscribe.mockReturnValue(
        new Promise(resolve => {
          complete = resolve;
        }),
      );
      mockTrackEvent.mockImplementationOnce(() => {
        throw Error('tracking failed');
      });
      render(<AskBlock {...props} />);
      fireEvent.change(screen.getByLabelText('ask-input'), {
        target: { value: 'Why does' },
      });
      await speak();
      const arrow = screen.getByLabelText(send);
      fireEvent.click(arrow);
      fireEvent.click(arrow);
      await waitFor(() => expect(mockTranscribe).toHaveBeenCalledTimes(1));
      expect(mockGetRunMessage).not.toHaveBeenCalled();
      await act(async () => complete({ text: 'ice float?' }));
      expect(mockGetRunMessage).toHaveBeenCalledTimes(1);
      expect(mockGetRunMessage.mock.calls[0][3].input).toBe(
        'Why does ice float?',
      );
      expect(results().at(-1)).toEqual([
        'learner_follow_up_dictation_result',
        { mode: 'text', action: 'send', outcome: 'success' },
      ]);
    });

    it('uses Live text transport in a voice-enabled lesson and excludes active and muted calls', async () => {
      const live = mockLiveVoiceController();
      const view = render(
        <AskBlock
          {...props}
          followUpMode='live_voice'
          liveVoice={live}
        />,
      );
      const field = screen.getByRole('textbox');
      await speak();
      expect(field).toBeInTheDocument();
      expect(screen.queryByRole('textbox')).toBeNull();
      expect(
        screen.queryByRole('button', {
          name: 'module.chat.liveVoiceStartMicrophone',
        }),
      ).toBeNull();
      fireEvent.click(screen.getByLabelText(send));
      await waitFor(() =>
        expect(live.sendText).toHaveBeenCalledWith(
          { anchorElementBid: 'element-1', surface: 'read_content' },
          'ice float?',
          'button',
        ),
      );
      expect(live.startMicrophone).not.toHaveBeenCalled();
      expect(mockGetRunMessage).not.toHaveBeenCalled();
      for (const microphoneMode of ['live', 'muted'] as const) {
        view.rerender(
          <AskBlock
            {...props}
            followUpMode='live_voice'
            liveVoice={{
              ...live,
              open: true,
              paused: false,
              state: 'listening',
              anchorElementBid: 'element-1',
              microphoneMode,
            }}
          />,
        );
        expect(screen.queryByLabelText(start)).toBeNull();
      }
      view.rerender(
        <AskBlock
          {...props}
          followUpMode='live_voice'
          liveVoice={live}
        />,
      );
      expect(screen.getByLabelText(start)).toBeEnabled();
    });

    it('waits for the teacher and session setup, then allows a typed follow-up with the mic off', async () => {
      const user = userEvent.setup();
      const live = mockLiveVoiceController({
        open: true,
        anchorElementBid: 'element-1',
        microphoneMode: 'off',
      });
      const composer = (state: typeof live.state) => (
        <AskBlock
          {...props}
          followUpMode='live_voice'
          liveVoice={{ ...live, state }}
        />
      );
      const view = render(composer('connecting'));
      for (const state of ['connecting', 'speaking', 'reconnecting'] as const) {
        view.rerender(composer(state));
        expect(screen.queryByLabelText(start)).toBeNull();
      }
      view.rerender(composer('listening'));
      expect(screen.getByLabelText(start)).toBeEnabled();

      const question = 'Why does ice float?';
      await act(async () => user.type(screen.getByRole('textbox'), question));
      await act(async () =>
        user.click(screen.getByRole('button', { name: send })),
      );
      expect(live.sendText).toHaveBeenCalledTimes(1);
      expect(live.sendText).toHaveBeenCalledWith(
        { anchorElementBid: 'element-1', surface: 'read_content' },
        question,
        'button',
      );
      expect(live.startMicrophone).not.toHaveBeenCalled();
      expect(mockPermission).not.toHaveBeenCalled();
    });

    it('announces preparation before permission and keeps keyboard focus on Cancel after Stop', async () => {
      let grant!: (stream: unknown) => void;
      mockPermission.mockReturnValueOnce(
        new Promise(resolve => {
          grant = resolve;
        }),
      );
      mockTranscribe.mockReturnValueOnce(new Promise(() => {}));
      render(<AskBlock {...props} />);
      fireEvent.click(screen.getByLabelText(start));
      expect(screen.getByRole('status')).toHaveTextContent(
        'module.chat.dictationPreparing',
      );
      expect(screen.queryByLabelText(stop)).toBeNull();
      await act(async () =>
        grant({
          getTracks: () => [{ stop: micStop }],
          getAudioTracks: () => [],
        }),
      );
      expect(screen.getByRole('status')).toHaveTextContent(
        'module.chat.dictationRecording',
      );
      input(new Int16Array(16000).fill(2048).buffer);
      const button = screen.getByLabelText(stop);
      button.focus();
      await userEvent.setup().keyboard('{Enter}');
      expect(screen.getByRole('status')).toHaveTextContent(
        'module.chat.dictationPending',
      );
      const discard = screen.getByLabelText('module.chat.dictationCancel');
      expect(discard).toHaveFocus();
      fireEvent.click(discard);
      expect(mockGetRunMessage).not.toHaveBeenCalled();
    });

    it('explains an hourly limit separately and keeps the draft', async () => {
      mockTranscribe.mockRejectedValueOnce(
        Object.assign(new Error('quota'), { code: 4024 }),
      );
      render(<AskBlock {...props} />);
      fireEvent.change(screen.getByLabelText('ask-input'), {
        target: { value: 'unsent' },
      });
      await speak();
      fireEvent.click(screen.getByLabelText(send));
      await waitFor(() =>
        expect(toast).toHaveBeenCalledWith({
          variant: 'destructive',
          title: 'server.learn.dictationRateLimited',
        }),
      );
      expect(screen.getByLabelText('ask-input')).toHaveValue('unsent');
      expect(mockGetRunMessage).not.toHaveBeenCalled();
    });

    it('discards the recording with the left X and restores the draft without uploading', async () => {
      render(<AskBlock {...props} />);
      fireEvent.change(screen.getByLabelText('ask-input'), {
        target: { value: 'Keep this draft' },
      });
      (
        screen.getByLabelText('ask-input') as HTMLTextAreaElement
      ).setSelectionRange(5, 9);
      await speak();
      const discard = screen.getByLabelText('module.chat.dictationCancel');
      expect(discard.querySelector('svg')).not.toBeNull();
      expect(discard.textContent).toBe('');
      expect(
        discard.compareDocumentPosition(screen.getByLabelText(stop)) &
          Node.DOCUMENT_POSITION_FOLLOWING,
      ).toBeTruthy();
      fireEvent.click(discard);
      expect(micStop).toHaveBeenCalled();
      const restored = screen.getByLabelText(
        'ask-input',
      ) as HTMLTextAreaElement;
      expect(restored).toHaveValue('Keep this draft');
      expect([restored.selectionStart, restored.selectionEnd]).toEqual([5, 9]);
      expect(mockTranscribe).not.toHaveBeenCalled();
      expect(mockGetRunMessage).not.toHaveBeenCalled();
      expect(results().at(-1)).toEqual([
        'learner_follow_up_dictation_result',
        { mode: 'text', action: 'none', outcome: 'cancelled' },
      ]);
    });

    it('ignores even a successful reply after X cancels a pending Send', async () => {
      let complete!: (response: { text: string }) => void;
      mockTranscribe.mockReturnValue(
        new Promise(resolve => {
          complete = resolve;
        }),
      );
      render(<AskBlock {...props} />);
      await speak();
      fireEvent.click(screen.getByLabelText(send));
      await waitFor(() => expect(mockTranscribe).toHaveBeenCalledTimes(1));
      fireEvent.click(screen.getByLabelText('module.chat.dictationCancel'));
      expect(mockTranscribe.mock.calls[0][2].aborted).toBe(true);
      await act(async () => complete({ text: 'discarded' }));
      expect(screen.getByLabelText('ask-input')).toHaveValue('');
      expect(mockGetRunMessage).not.toHaveBeenCalled();
      expect(results()).toHaveLength(2);
    });

    it('stops at two minutes even when the microphone sends no more frames', async () => {
      jest.useFakeTimers({
        doNotFake: ['requestAnimationFrame', 'cancelAnimationFrame'],
      });
      try {
        let complete!: (response: { text: string }) => void;
        mockTranscribe.mockReturnValueOnce(
          new Promise(resolve => {
            complete = resolve;
          }),
        );
        render(<AskBlock {...props} />);
        await act(async () => {
          fireEvent.click(screen.getByLabelText(start));
        });
        screen.getByLabelText(stop).focus();
        input(new Int16Array(16000).fill(2048).buffer);
        await act(async () => {
          await jest.advanceTimersByTimeAsync(119999);
        });
        expect(mockTranscribe).not.toHaveBeenCalled();
        await act(async () => {
          await jest.advanceTimersByTimeAsync(1);
        });
        expect(mockTranscribe).toHaveBeenCalledTimes(1);
        expect(
          screen.getByLabelText('module.chat.dictationCancel'),
        ).toHaveFocus();
        await act(async () => complete({ text: 'ice float?' }));
        expect(screen.getByLabelText('ask-input')).toHaveValue('ice float?');
        expect(mockGetRunMessage).not.toHaveBeenCalled();
      } finally {
        jest.useRealTimers();
      }
    });

    it('returns a full two-minute recording for editing without sending it', async () => {
      render(<AskBlock {...props} />);
      await speak();
      act(() => input(new Int16Array(119 * 16000).buffer));
      expect(
        await screen.findByRole('textbox', { name: 'ask-input' }),
      ).toHaveValue('ice float?');
      expect(mockTranscribe).toHaveBeenCalledTimes(1);
      expect(mockGetRunMessage).not.toHaveBeenCalled();
    });

    it('discards late replies on collapse, including after the same block reopens', async () => {
      let complete!: (response: { text: string }) => void;
      mockTranscribe.mockReturnValue(
        new Promise(resolve => {
          complete = resolve;
        }),
      );
      const view = render(<AskBlock {...props} />);
      await speak();
      fireEvent.click(screen.getByLabelText(send));
      await waitFor(() => expect(mockTranscribe).toHaveBeenCalledTimes(1));
      view.rerender(
        <AskBlock
          {...props}
          isExpanded={false}
        />,
      );
      expect(mockTranscribe.mock.calls[0][2].aborted).toBe(true);
      view.rerender(<AskBlock {...props} />);
      await act(async () => complete({ text: 'stale question' }));
      expect(screen.getByLabelText('ask-input')).toHaveValue('');
      expect(mockGetRunMessage).not.toHaveBeenCalled();
      expect(results().at(-1)).toEqual([
        'learner_follow_up_dictation_result',
        { mode: 'text', action: 'send', outcome: 'cancelled' },
      ]);
    });

    it.each([
      ['silence', 'stop'],
      ['silence', 'send'],
      ['short', 'stop'],
      ['empty', 'stop'],
      ['empty', 'send'],
    ])('quietly restores the draft after %s on %s', async (reason, action) => {
      render(<AskBlock {...props} />);
      fireEvent.change(screen.getByLabelText('ask-input'), {
        target: { value: 'unsent' },
      });
      mockTranscribe.mockResolvedValueOnce({ text: ' ' });
      fireEvent.click(screen.getByLabelText(start));
      await screen.findByLabelText(stop);
      const samples = new Int16Array(reason === 'short' ? 100 : 16000);
      input(samples.fill(reason === 'silence' ? 0 : 2048).buffer);
      fireEvent.click(screen.getByLabelText(action === 'stop' ? stop : send));
      await waitFor(() => expect(results()).toHaveLength(2));
      expect(screen.getByLabelText('ask-input')).toHaveValue('unsent');
      expect(mockTranscribe).toHaveBeenCalledTimes(reason === 'empty' ? 1 : 0);
      expect(mockGetRunMessage).not.toHaveBeenCalled();
      expect(micStop).toHaveBeenCalled();
      expect(toast).not.toHaveBeenCalled();
      expect(results()[1]).toEqual([
        'learner_follow_up_dictation_result',
        { mode: 'text', action, outcome: 'cancelled' },
      ]);
    });

    it.each(['denied', 'network'])(
      'preserves the original question without sending on %s',
      async reason => {
        render(<AskBlock {...props} />);
        fireEvent.change(screen.getByLabelText('ask-input'), {
          target: { value: 'unsent' },
        });
        if (reason === 'denied')
          mockPermission.mockRejectedValueOnce(Error('denied'));
        if (reason === 'network')
          mockTranscribe.mockRejectedValueOnce(Error('private error'));
        fireEvent.click(screen.getByLabelText(start));
        if (reason !== 'denied') {
          await screen.findByLabelText(stop);
          input(new Int16Array(16000).fill(2048).buffer);
          fireEvent.click(screen.getByLabelText(send));
        }
        await waitFor(() => expect(results()).toHaveLength(2));
        expect(screen.getByLabelText('ask-input')).toHaveValue('unsent');
        expect(mockGetRunMessage).not.toHaveBeenCalled();
        expect(results()[1]).toEqual([
          'learner_follow_up_dictation_result',
          {
            mode: 'text',
            action: reason === 'denied' ? 'none' : 'send',
            outcome: 'failed',
          },
        ]);
        expect(toast).toHaveBeenCalledTimes(1);
        if (reason === 'denied') expect(mockTranscribe).not.toHaveBeenCalled();
      },
    );

    it('omits preview analytics, lets the learner cancel and handles late permission', async () => {
      let grant!: (stream: unknown) => void;
      mockPermission.mockReturnValueOnce(
        new Promise(resolve => {
          grant = resolve;
        }),
      );
      render(
        <AskBlock
          {...props}
          preview_mode
        />,
      );
      fireEvent.click(screen.getByLabelText(start));
      fireEvent.click(screen.getByLabelText('module.chat.dictationCancel'));
      await act(async () => grant({ getTracks: () => [{ stop: micStop }] }));
      expect(micStop).toHaveBeenCalled();
      expect(mockTranscribe).not.toHaveBeenCalled();
      expect(results()).toEqual([]);
    });
  });

  it('tracks an accepted desktop Enter submission with a privacy-safe payload', async () => {
    render(
      <AppContext.Provider
        value={{
          isLoggedIn: false,
          mobileStyle: false,
          userInfo: null,
          theme: 'light',
          frameLayout: 0,
        }}
      >
        <AskBlock
          isExpanded={true}
          shifu_bid='shifu-1'
          outline_bid='lesson-1'
          element_bid='block-1'
          askList={[]}
        />
      </AppContext.Provider>,
    );

    fireEvent.change(screen.getByLabelText('ask-input'), {
      target: { value: 'private question' },
    });
    fireEvent.keyDown(screen.getByLabelText('ask-input'), { key: 'Enter' });

    await waitFor(() => expect(activeRun).toBeDefined());

    expect(mockTrackEvent).toHaveBeenCalledWith('learner_follow_up_submit', {
      surface: 'learner_desktop',
      submission_method: 'keyboard',
    });
    expect(mockTrackEvent.mock.calls[0][1]).not.toHaveProperty('content');
    expect(mockTrackEvent.mock.calls[0][1]).not.toHaveProperty('shifu_bid');
  });

  it('tracks an accepted mobile button submission and isolates tracking failures', async () => {
    mockTrackEvent.mockImplementationOnce(() => {
      throw new Error('tracking unavailable');
    });

    render(
      <AppContext.Provider
        value={{
          isLoggedIn: false,
          mobileStyle: true,
          userInfo: null,
          theme: 'light',
          frameLayout: 0,
        }}
      >
        <AskBlock
          isExpanded={true}
          shifu_bid='shifu-1'
          outline_bid='lesson-1'
          element_bid='block-1'
          askList={[]}
        />
      </AppContext.Provider>,
    );

    fireEvent.change(screen.getByLabelText('ask-input'), {
      target: { value: 'private question' },
    });
    fireEvent.click(screen.getByRole('button', { name: 'send' }));

    await waitFor(() => expect(activeRun).toBeDefined());
    expect(mockTrackEvent).toHaveBeenCalledWith('learner_follow_up_submit', {
      surface: 'learner_mobile',
      submission_method: 'button',
    });
  });

  it.each([
    ['desktop', false, 'enter'],
    ['mobile', true, 'none'],
  ] as const)(
    'uses the %s input shortcut policy',
    (_surface, mobileStyle, expectedShortcut) => {
      render(
        <AppContext.Provider
          value={{
            isLoggedIn: false,
            mobileStyle,
            userInfo: null,
            theme: 'light',
            frameLayout: 0,
          }}
        >
          <AskBlock
            isExpanded={true}
            shifu_bid='shifu-1'
            outline_bid='lesson-1'
            element_bid='block-1'
            askList={[]}
          />
        </AppContext.Provider>,
      );

      expect(screen.getByTestId('ask-input-wrapper')).toHaveAttribute(
        'data-send-shortcut',
        expectedShortcut,
      );
    },
  );

  it('renders Live voice history inline on mobile without a text input or panel', () => {
    const onToggleAskExpanded = jest.fn();
    render(
      <AppContext.Provider
        value={{
          isLoggedIn: false,
          mobileStyle: true,
          userInfo: null,
          theme: 'light',
          frameLayout: 0,
        }}
      >
        <AskBlock
          isExpanded={false}
          readonlyHistory
          shifu_bid='shifu-1'
          outline_bid='lesson-1'
          element_bid='block-1'
          onToggleAskExpanded={onToggleAskExpanded}
          askList={[
            { type: BLOCK_TYPE.ASK, content: 'Transcribed question' },
            { type: BLOCK_TYPE.ANSWER, content: 'Transcribed answer' },
          ]}
        />
      </AppContext.Provider>,
    );

    expect(screen.getByText('Transcribed question')).toBeInTheDocument();
    expect(screen.getByText('Transcribed answer')).toBeInTheDocument();
    expect(screen.queryByLabelText('ask-input')).not.toBeInTheDocument();
    expect(
      screen.queryByRole('button', { name: '关闭' }),
    ).not.toBeInTheDocument();
    fireEvent.click(screen.getByText('Transcribed question'));
    expect(onToggleAskExpanded).not.toHaveBeenCalled();
    expect(document.body.style.overflow).toBe('');
  });

  it.each(['read', 'listen'] as const)(
    'sends follow-up requests without TTS in %s mode',
    async learningMode => {
      mockSystemState.learningMode = learningMode;

      render(
        <AppContext.Provider
          value={{
            isLoggedIn: false,
            mobileStyle: false,
            userInfo: null,
            theme: 'light',
            frameLayout: 0,
          }}
        >
          <AskBlock
            isExpanded={true}
            shifu_bid='shifu-1'
            outline_bid='lesson-1'
            element_bid='block-1'
            askList={[]}
          />
        </AppContext.Provider>,
      );

      fireEvent.change(screen.getByLabelText('ask-input'), {
        target: { value: 'follow up question' },
      });
      fireEvent.click(screen.getByRole('button', { name: 'send' }));

      await waitFor(() => expect(activeRun).toBeDefined());
      expect(mockGetRunMessage.mock.calls[0][3]).toMatchObject({
        input: 'follow up question',
        input_type: 'ask',
        listen: false,
        reload_generated_block_bid: 'block-1',
        reload_element_bid: 'block-1',
      });

      await act(async () => {
        await activeRun?.onMessage({
          type: SSE_OUTPUT_TYPE.CONTENT,
          content: 'answer chunk',
        });
      });

      expect(screen.getByText('follow up question')).toBeInTheDocument();
      expect(screen.getByText('answer chunk')).toBeInTheDocument();

      await act(async () => {
        await activeRun?.onMessage({
          type: SSE_OUTPUT_TYPE.TEXT_END,
          is_terminal: true,
        });
      });

      await waitFor(() => expect(activeRun?.source.close).toHaveBeenCalled());
      expect(
        useAskStateStore.getState().askListByAnchorElementBid['block-1'],
      ).toHaveLength(2);
    },
  );

  it('does not start a preview follow-up before ownership is resolved', async () => {
    mockIsCurrentUserCourseOwner = null;

    render(
      <AppContext.Provider
        value={{
          isLoggedIn: false,
          mobileStyle: false,
          userInfo: null,
          theme: 'light',
          frameLayout: 0,
        }}
      >
        <AskBlock
          isExpanded={true}
          shifu_bid='shifu-1'
          outline_bid='lesson-1'
          element_bid='block-1'
          askList={[]}
          preview_mode={true}
        />
      </AppContext.Provider>,
    );

    fireEvent.change(screen.getByLabelText('ask-input'), {
      target: { value: 'follow up question' },
    });
    fireEvent.click(screen.getByRole('button', { name: 'send' }));

    await act(async () => {});
    expect(mockGetRunMessage).not.toHaveBeenCalled();
    expect(
      useAskStateStore.getState().askListByAnchorElementBid['block-1'] ?? [],
    ).toHaveLength(0);
  });

  it('rolls back a partial follow-up answer when the transport fails', async () => {
    render(
      <AppContext.Provider
        value={{
          isLoggedIn: false,
          mobileStyle: false,
          userInfo: null,
          theme: 'light',
          frameLayout: 0,
        }}
      >
        <AskBlock
          isExpanded={true}
          shifu_bid='shifu-1'
          outline_bid='lesson-1'
          element_bid='block-1'
          askList={[]}
        />
      </AppContext.Provider>,
    );

    fireEvent.change(screen.getByLabelText('ask-input'), {
      target: { value: 'follow up question' },
    });
    fireEvent.click(screen.getByRole('button', { name: 'send' }));

    await waitFor(() => expect(activeRun).toBeDefined());
    await act(async () => {
      await activeRun?.onMessage({
        type: SSE_OUTPUT_TYPE.CONTENT,
        content: 'partial answer',
      });
    });

    expect(screen.getByText('partial answer')).toBeInTheDocument();

    act(() => {
      activeRun?.source.emit('error');
    });

    await waitFor(() =>
      expect(
        useAskStateStore.getState().askListByAnchorElementBid['block-1'] ?? [],
      ).toHaveLength(0),
    );
    expect(screen.queryByText('partial answer')).not.toBeInTheDocument();
    expect(
      (screen.getByLabelText('ask-input') as HTMLTextAreaElement).value,
    ).toBe('follow up question');
    expect(activeRun?.source.close).toHaveBeenCalled();
  });

  it('rolls back and closes the follow-up stream when response handling throws', async () => {
    render(
      <AppContext.Provider
        value={{
          isLoggedIn: false,
          mobileStyle: false,
          userInfo: null,
          theme: 'light',
          frameLayout: 0,
        }}
      >
        <AskBlock
          isExpanded={true}
          shifu_bid='shifu-1'
          outline_bid='lesson-1'
          element_bid='block-1'
          askList={[]}
        />
      </AppContext.Provider>,
    );

    fireEvent.change(screen.getByLabelText('ask-input'), {
      target: { value: 'follow up question' },
    });
    fireEvent.click(screen.getByRole('button', { name: 'send' }));
    await waitFor(() => expect(activeRun).toBeDefined());

    const invalidResponse = {
      type: SSE_OUTPUT_TYPE.ELEMENT,
      get content(): Record<string, unknown> {
        throw new Error('invalid response payload');
      },
    };
    await act(async () => {
      await activeRun?.onMessage(invalidResponse);
    });

    await waitFor(() =>
      expect(
        useAskStateStore.getState().askListByAnchorElementBid['block-1'] ?? [],
      ).toHaveLength(0),
    );
    expect(activeRun?.source.close).toHaveBeenCalled();
    expect(
      (screen.getByLabelText('ask-input') as HTMLTextAreaElement).value,
    ).toBe('follow up question');
  });

  it('updates the live answer when the server emits answer element patches', async () => {
    render(
      <AppContext.Provider
        value={{
          isLoggedIn: false,
          mobileStyle: false,
          userInfo: null,
          theme: 'light',
          frameLayout: 0,
        }}
      >
        <AskBlock
          isExpanded={true}
          shifu_bid='shifu-1'
          outline_bid='lesson-1'
          element_bid='block-1'
          askList={[]}
        />
      </AppContext.Provider>,
    );

    fireEvent.change(screen.getByLabelText('ask-input'), {
      target: { value: 'follow up question' },
    });
    fireEvent.click(screen.getByRole('button', { name: 'send' }));

    await waitFor(() => expect(activeRun).toBeDefined());

    await act(async () => {
      await activeRun?.onMessage({
        type: 'element',
        content: {
          element_type: 'answer',
          content: 'first chunk',
        },
      });
    });

    expect(screen.getByText('first chunk')).toBeInTheDocument();

    await act(async () => {
      await activeRun?.onMessage({
        type: 'element',
        content: {
          element_type: 'answer',
          content: 'first chunk and more',
        },
      });
    });

    expect(screen.getByText('first chunk and more')).toBeInTheDocument();

    await act(async () => {
      await activeRun?.onMessage({
        type: SSE_OUTPUT_TYPE.TEXT_END,
        is_terminal: true,
      });
    });

    await waitFor(() => expect(activeRun?.source.close).toHaveBeenCalled());
  });

  it('keeps typewriter enabled when follow-up done is non-terminal', async () => {
    render(
      <AppContext.Provider
        value={{
          isLoggedIn: false,
          mobileStyle: false,
          userInfo: null,
          theme: 'light',
          frameLayout: 0,
        }}
      >
        <AskBlock
          isExpanded={true}
          shifu_bid='shifu-1'
          outline_bid='lesson-1'
          element_bid='block-1'
          askList={[]}
        />
      </AppContext.Provider>,
    );

    fireEvent.change(screen.getByLabelText('ask-input'), {
      target: { value: 'follow up question' },
    });
    fireEvent.click(screen.getByRole('button', { name: 'send' }));

    await waitFor(() => expect(activeRun).toBeDefined());

    await act(async () => {
      await activeRun?.onMessage({
        type: SSE_OUTPUT_TYPE.ELEMENT,
        content: {
          element_type: 'answer',
          content: 'first chunk',
          element_bid: 'answer-1',
        },
      });
    });

    await act(async () => {
      await activeRun?.onMessage({
        type: SSE_OUTPUT_TYPE.TEXT_END,
        is_terminal: false,
      });
    });

    expect(activeRun?.source.close).not.toHaveBeenCalled();
    expect(
      useAskStateStore.getState().askListByAnchorElementBid['block-1']?.[1],
    ).toMatchObject({
      content: 'first chunk',
      isStreaming: true,
      shouldUseTypewriter: true,
      element_bid: 'answer-1',
    });
  });

  it('keeps the streaming answer typewriter enabled when the panel expands', async () => {
    const askList = [
      {
        type: 'answer',
        content: 'streaming answer',
        isStreaming: true,
        shouldUseTypewriter: true,
        element_bid: 'answer-1',
      },
    ] as const;

    const { rerender } = render(
      <AppContext.Provider
        value={{
          isLoggedIn: false,
          mobileStyle: true,
          userInfo: null,
          theme: 'light',
          frameLayout: 0,
        }}
      >
        <AskBlock
          isExpanded={false}
          shifu_bid='shifu-1'
          outline_bid='lesson-1'
          element_bid='block-1'
          askList={[...askList]}
        />
      </AppContext.Provider>,
    );

    await waitFor(() =>
      expect(
        useAskStateStore.getState().askListByAnchorElementBid['block-1']?.[0]
          ?.shouldUseTypewriter,
      ).toBe(true),
    );

    rerender(
      <AppContext.Provider
        value={{
          isLoggedIn: false,
          mobileStyle: true,
          userInfo: null,
          theme: 'light',
          frameLayout: 0,
        }}
      >
        <AskBlock
          isExpanded={true}
          shifu_bid='shifu-1'
          outline_bid='lesson-1'
          element_bid='block-1'
          askList={[...askList]}
        />
      </AppContext.Provider>,
    );

    await waitFor(() =>
      expect(
        useAskStateStore.getState().askListByAnchorElementBid['block-1']?.[0]
          ?.shouldUseTypewriter,
      ).toBe(true),
    );
  });

  it('disables the answer typewriter when the panel collapses', async () => {
    const askList = [
      {
        type: 'answer',
        content: 'finished answer',
        isStreaming: false,
        shouldUseTypewriter: true,
        element_bid: 'answer-1',
      },
    ] as const;

    const { rerender } = render(
      <AppContext.Provider
        value={{
          isLoggedIn: false,
          mobileStyle: true,
          userInfo: null,
          theme: 'light',
          frameLayout: 0,
        }}
      >
        <AskBlock
          isExpanded={true}
          shifu_bid='shifu-1'
          outline_bid='lesson-1'
          element_bid='block-1'
          askList={[...askList]}
        />
      </AppContext.Provider>,
    );

    await waitFor(() =>
      expect(
        useAskStateStore.getState().askListByAnchorElementBid['block-1']?.[0]
          ?.shouldUseTypewriter,
      ).toBe(true),
    );

    rerender(
      <AppContext.Provider
        value={{
          isLoggedIn: false,
          mobileStyle: true,
          userInfo: null,
          theme: 'light',
          frameLayout: 0,
        }}
      >
        <AskBlock
          isExpanded={false}
          shifu_bid='shifu-1'
          outline_bid='lesson-1'
          element_bid='block-1'
          askList={[...askList]}
        />
      </AppContext.Provider>,
    );

    await waitFor(() =>
      expect(
        useAskStateStore.getState().askListByAnchorElementBid['block-1']?.[0]
          ?.shouldUseTypewriter,
      ).toBe(false),
    );
  });

  it('keeps the streaming answer typewriter enabled when the panel collapses', async () => {
    const askList = [
      {
        type: 'ask',
        content: 'follow up question',
      },
      {
        type: 'answer',
        content: 'streaming answer',
        isStreaming: true,
        shouldUseTypewriter: true,
        element_bid: 'answer-1',
      },
    ] as const;

    const { rerender } = render(
      <AppContext.Provider
        value={{
          isLoggedIn: false,
          mobileStyle: true,
          userInfo: null,
          theme: 'light',
          frameLayout: 0,
        }}
      >
        <AskBlock
          isExpanded={true}
          shifu_bid='shifu-1'
          outline_bid='lesson-1'
          element_bid='block-1'
          askList={[...askList]}
        />
      </AppContext.Provider>,
    );

    await waitFor(() =>
      expect(
        useAskStateStore.getState().askListByAnchorElementBid['block-1']?.[1]
          ?.shouldUseTypewriter,
      ).toBe(true),
    );
    expect(screen.getByTestId('follow-up-answer')).toHaveAttribute(
      'data-typewriter-pacing',
      'content-aware',
    );
    expect(screen.getByTestId('follow-up-answer')).toHaveAttribute(
      'data-typing-speed',
      '30',
    );

    rerender(
      <AppContext.Provider
        value={{
          isLoggedIn: false,
          mobileStyle: true,
          userInfo: null,
          theme: 'light',
          frameLayout: 0,
        }}
      >
        <AskBlock
          isExpanded={false}
          shifu_bid='shifu-1'
          outline_bid='lesson-1'
          element_bid='block-1'
          askList={[...askList]}
        />
      </AppContext.Provider>,
    );

    await waitFor(() =>
      expect(
        useAskStateStore.getState().askListByAnchorElementBid['block-1']?.[1]
          ?.shouldUseTypewriter,
      ).toBe(true),
    );
  });

  it('keeps the streaming answer mounted while the mobile panel is collapsed', async () => {
    const askList = [
      {
        type: 'ask',
        content: 'follow up question',
      },
      {
        type: 'answer',
        content: 'streaming answer',
        isStreaming: true,
        shouldUseTypewriter: true,
        element_bid: 'answer-1',
      },
    ] as const;

    const { rerender } = render(
      <AppContext.Provider
        value={{
          isLoggedIn: false,
          mobileStyle: true,
          userInfo: null,
          theme: 'light',
          frameLayout: 0,
        }}
      >
        <AskBlock
          isExpanded={true}
          shifu_bid='shifu-1'
          outline_bid='lesson-1'
          element_bid='block-1'
          askList={[...askList]}
        />
      </AppContext.Provider>,
    );

    expect(screen.getByText('streaming answer')).toBeInTheDocument();

    rerender(
      <AppContext.Provider
        value={{
          isLoggedIn: false,
          mobileStyle: true,
          userInfo: null,
          theme: 'light',
          frameLayout: 0,
        }}
      >
        <AskBlock
          isExpanded={false}
          shifu_bid='shifu-1'
          outline_bid='lesson-1'
          element_bid='block-1'
          askList={[...askList]}
        />
      </AppContext.Provider>,
    );

    expect(screen.getByText('streaming answer')).toBeInTheDocument();
  });

  it('disables the streaming answer typewriter when the stream finishes while the panel is collapsed', async () => {
    const { rerender } = render(
      <AppContext.Provider
        value={{
          isLoggedIn: false,
          mobileStyle: true,
          userInfo: null,
          theme: 'light',
          frameLayout: 0,
        }}
      >
        <AskBlock
          isExpanded={true}
          shifu_bid='shifu-1'
          outline_bid='lesson-1'
          element_bid='block-1'
          askList={[]}
        />
      </AppContext.Provider>,
    );

    fireEvent.change(screen.getByLabelText('ask-input'), {
      target: { value: 'follow up question' },
    });
    fireEvent.click(screen.getByRole('button', { name: 'send' }));

    await waitFor(() => expect(activeRun).toBeDefined());
    await waitFor(() =>
      expect(
        useAskStateStore.getState().askListByAnchorElementBid['block-1']?.[1]
          ?.shouldUseTypewriter,
      ).toBe(true),
    );

    rerender(
      <AppContext.Provider
        value={{
          isLoggedIn: false,
          mobileStyle: true,
          userInfo: null,
          theme: 'light',
          frameLayout: 0,
        }}
      >
        <AskBlock
          isExpanded={false}
          shifu_bid='shifu-1'
          outline_bid='lesson-1'
          element_bid='block-1'
          askList={[]}
        />
      </AppContext.Provider>,
    );

    await act(async () => {
      await activeRun?.onMessage({
        type: SSE_OUTPUT_TYPE.TEXT_END,
        is_terminal: true,
      });
    });

    await waitFor(() =>
      expect(
        useAskStateStore.getState().askListByAnchorElementBid['block-1']?.[1],
      ).toMatchObject({
        isStreaming: false,
        shouldUseTypewriter: false,
      }),
    );
  });

  it('renders every follow-up inline without controls or typewriter in print mode', () => {
    render(
      <AppContext.Provider
        value={{
          isLoggedIn: false,
          mobileStyle: true,
          userInfo: null,
          theme: 'light',
          frameLayout: 0,
        }}
      >
        <AskBlock
          isExpanded={false}
          printMode={true}
          shifu_bid='shifu-1'
          outline_bid='lesson-1'
          element_bid='block-1'
          askList={[
            { type: 'ask', content: '第一条追问问题' },
            {
              type: 'answer',
              content: '第一条追问回答',
              shouldUseTypewriter: true,
            },
            { type: 'ask', content: '第二条追问问题' },
            {
              type: 'answer',
              content: '第二条追问回答',
              shouldUseTypewriter: true,
            },
          ]}
        />
      </AppContext.Provider>,
    );

    expect(screen.getByText('第一条追问问题')).toBeInTheDocument();
    expect(screen.getByText('第一条追问回答')).toBeInTheDocument();
    expect(screen.getByText('第二条追问问题')).toBeInTheDocument();
    expect(screen.getByText('第二条追问回答')).toBeInTheDocument();
    expect(screen.queryByLabelText('ask-input')).not.toBeInTheDocument();
    expect(screen.queryByRole('button')).not.toBeInTheDocument();
    screen
      .getAllByTestId('follow-up-answer')
      .forEach(answer =>
        expect(answer).toHaveAttribute('data-typewriter', 'false'),
      );
  });

  describe('when the backend rejects the ask via SSE error', () => {
    const renderAskBlock = (previewMode = false) =>
      render(
        <AppContext.Provider
          value={{
            isLoggedIn: false,
            mobileStyle: false,
            userInfo: null,
            theme: 'light',
            frameLayout: 0,
          }}
        >
          <AskBlock
            isExpanded={true}
            shifu_bid='shifu-1'
            outline_bid='lesson-1'
            element_bid='block-1'
            preview_mode={previewMode}
            askList={[]}
          />
        </AppContext.Provider>,
      );

    it('rolls back the local ask/answer placeholders, refills the input, and toasts the backend message', async () => {
      renderAskBlock();

      fireEvent.change(screen.getByLabelText('ask-input'), {
        target: { value: 'follow up question' },
      });
      fireEvent.click(screen.getByRole('button', { name: 'send' }));

      await waitFor(() => expect(activeRun).toBeDefined());
      await waitFor(() =>
        expect(
          useAskStateStore.getState().askListByAnchorElementBid['block-1']
            ?.length,
        ).toBe(2),
      );

      await act(async () => {
        await activeRun?.onMessage({
          type: SSE_OUTPUT_TYPE.ERROR,
          content: 'Content is still generating. Please wait before retrying.',
        });
      });

      await waitFor(() =>
        expect(
          useAskStateStore.getState().askListByAnchorElementBid['block-1']
            ?.length ?? 0,
        ).toBe(0),
      );

      expect(toast).toHaveBeenCalledWith({
        'data-failure-category': 'operation',
        variant: 'destructive',
        title: 'Content is still generating. Please wait before retrying.',
      });
      expect(activeRun?.source.close).toHaveBeenCalled();
      expect(
        (screen.getByLabelText('ask-input') as HTMLTextAreaElement).value,
      ).toBe('follow up question');
    });

    it('falls back to the local i18n message when the error event carries no content', async () => {
      renderAskBlock();

      fireEvent.change(screen.getByLabelText('ask-input'), {
        target: { value: 'another question' },
      });
      fireEvent.click(screen.getByRole('button', { name: 'send' }));

      await waitFor(() => expect(activeRun).toBeDefined());

      await act(async () => {
        await activeRun?.onMessage({
          type: SSE_OUTPUT_TYPE.ERROR,
        });
      });

      await waitFor(() =>
        expect(
          useAskStateStore.getState().askListByAnchorElementBid['block-1']
            ?.length ?? 0,
        ).toBe(0),
      );

      expect(toast).toHaveBeenCalledWith({
        'data-failure-category': 'pending',
        variant: 'destructive',
        title: 'module.chat.outputInProgress',
      });
      expect(
        (screen.getByLabelText('ask-input') as HTMLTextAreaElement).value,
      ).toBe('another question');
    });

    it('shows a deduped friendly toast for technical AI service errors', async () => {
      renderAskBlock();

      fireEvent.change(screen.getByLabelText('ask-input'), {
        target: { value: 'technical question' },
      });
      fireEvent.click(screen.getByRole('button', { name: 'send' }));

      await waitFor(() => expect(activeRun).toBeDefined());

      await act(async () => {
        await activeRun?.onMessage({
          type: SSE_OUTPUT_TYPE.ERROR,
          content: '模型 deepseek 调用失败：provider unavailable',
        });
      });

      expect(toast).not.toHaveBeenCalledWith(
        expect.objectContaining({
          title: expect.stringContaining('deepseek'),
        }),
      );
      expect(toastOnce).toHaveBeenCalledWith(
        expect.objectContaining({
          dedupeKey: 'ai-service-unavailable',
          title: 'module.chat.contentGenerationUnavailable',
          variant: 'destructive',
        }),
      );
    });

    it('uses the permanent course-specific learner notice for credit errors', async () => {
      renderAskBlock();

      fireEvent.change(screen.getByLabelText('ask-input'), {
        target: { value: 'credit question' },
      });
      fireEvent.click(screen.getByRole('button', { name: 'send' }));

      await waitFor(() => expect(activeRun).toBeDefined());

      await act(async () => {
        await activeRun?.onMessage({
          type: SSE_OUTPUT_TYPE.ERROR,
          content: { code: 7101 },
        });
      });

      expect(toast).not.toHaveBeenCalled();
      expect(toastOnce).toHaveBeenCalledWith(
        expect.objectContaining({
          dedupeKey: 'credit-insufficient:learner:7101',
          dedupeWindowMs: Number.POSITIVE_INFINITY,
          title: 'module.billing.creditInsufficient.learner',
          duration: 0,
          action: undefined,
        }),
      );
    });

    it('tells a preview collaborator to contact the course owner', async () => {
      renderAskBlock(true);

      fireEvent.change(screen.getByLabelText('ask-input'), {
        target: { value: 'collaborator question' },
      });
      fireEvent.click(screen.getByRole('button', { name: 'send' }));

      await waitFor(() => expect(activeRun).toBeDefined());
      expect(mockGetRunMessage.mock.calls.at(-1)?.[4]).toBe(
        'teacher-collaborator',
      );

      await act(async () => {
        await activeRun?.onMessage({
          type: SSE_OUTPUT_TYPE.ERROR,
          content: { code: 7101 },
        });
      });

      expect(toastOnce).toHaveBeenCalledWith(
        expect.objectContaining({
          dedupeKey: 'credit-insufficient:teacher-collaborator:7101',
          title: 'module.billing.creditInsufficient.teacherCollaborator',
          duration: 0,
          action: undefined,
        }),
      );
    });
  });
});
