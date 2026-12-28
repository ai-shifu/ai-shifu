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
import { AppContext } from '../app-context';
import { BLOCK_TYPE, SSE_OUTPUT_TYPE } from '@/api/learning';
import { toast, toastOnce } from '@/hooks/use-toast';
import { useAskStateStore } from './use-ask-state-store';
import { mockLiveVoiceController } from '@/components/live-ask/live-voice-ask.test-support';

const mockTrackEvent = jest.fn();
const mockSubmitFeedback = jest.fn();
let mockLanguage = 'zh-CN';

jest.mock('@/api', () => ({
  __esModule: true,
  default: {
    submitFeedback: (...args: unknown[]) => mockSubmitFeedback(...args),
  },
}));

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
      data-testid='ask-answer'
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
    sendButtonLabel = 'send',
    showImageInput,
    imageInput,
  }: {
    disabled?: boolean;
    locale?: string;
    lang?: string;
    value: string;
    onChange: (event: React.ChangeEvent<HTMLTextAreaElement>) => void;
    onSend: () => void;
    sendShortcut?: 'enter' | 'none';
    textareaClassName?: string;
    sendButtonLabel?: string;
    showImageInput?: boolean;
    imageInput?: {
      disabled?: boolean;
      images: string[];
      onSelect?: (files: File[]) => void;
    };
  }) => (
    <div
      data-testid='ask-input-wrapper'
      data-locale={locale}
      lang={lang}
      data-send-shortcut={sendShortcut}
    >
      {showImageInput ? (
        <input
          type='file'
          hidden
          onChange={event =>
            imageInput?.onSelect?.(Array.from(event.target.files ?? []))
          }
        />
      ) : null}
      {showImageInput && (
        <button disabled={imageInput?.disabled}>attach</button>
      )}
      {imageInput?.images.map(url => (
        <span
          key={url}
          data-src={url}
          role='img'
          aria-label='uploaded image'
        />
      ))}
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
      <button
        disabled={disabled}
        onClick={onSend}
      >
        {sendButtonLabel}
      </button>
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
const mockUploadLearnerImage = jest.fn();

jest.mock('@/api/learning', () => ({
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
  uploadLearnerImage: (...args: unknown[]) => mockUploadLearnerImage(...args),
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
      askMode: 'live_voice' as const,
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
    { askMode: 'disabled' as const },
  ])('does not count unexposed or excluded readiness (%j)', overrides => {
    render(
      <AskBlock
        shifu_bid='course-1'
        outline_bid='lesson-1'
        element_bid='element-1'
        isExpanded
        askMode='live_voice'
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
        askMode='live_voice'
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
    { askMode: 'text' as const },
    { askMode: 'live_voice' as const, readonlyHistory: true },
    { askMode: 'live_voice' as const, printMode: true },
  ])('does not probe ordinary or readonly Ask surfaces (%j)', overrides => {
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
  });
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
          askMode='live_voice'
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

  it('leaves unknown Ask language unset with Spanish MarkdownFlow controls', () => {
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
    expect(screen.getByTestId('ask-answer')).toHaveAttribute(
      'data-locale',
      'es-ES',
    );
    expect(screen.getByTestId('ask-answer')).toHaveAttribute('lang', '');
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
            askMode='live_voice'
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
      jest.mocked(liveVoice.startMicrophone).mockClear();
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
            askMode='live_voice'
            liveVoiceSurface={surface}
            liveVoice={voice}
          />
        </AppContext.Provider>
      );
      const { rerender } = render(panel(controller));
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
        askMode='live_voice'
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
      askMode: 'live_voice' as const,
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
        askMode='live_voice'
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
    expect(screen.getByTestId('ask-answer')).toHaveAttribute(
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

  describe('reporting from text Ask', () => {
    const renderComposer = (preview_mode = false) =>
      render(
        <AskBlock
          isExpanded
          preview_mode={preview_mode}
          shifu_bid='shifu-1'
          outline_bid='lesson-1'
          element_bid='block-1'
        />,
      );
    const reportButton = () =>
      screen.getByRole('button', { name: 'module.chat.sendReport' });

    beforeEach(() => mockSubmitFeedback.mockReset());

    it.each([false, true])(
      'keeps the inline hint outside the draft and preserves the composer (mobile=%s)',
      async mobileStyle => {
        const user = userEvent.setup();
        render(
          <AppContext.Provider value={{ mobileStyle } as any}>
            <AskBlock
              isExpanded
              shifu_bid='shifu-1'
              outline_bid='lesson-1'
              element_bid='block-1'
            />
          </AppContext.Provider>,
        );
        const input = screen.getByLabelText<HTMLTextAreaElement>('ask-input');
        const attach = screen.getByRole('button', { name: 'attach' });
        const send = screen.getByRole('button', { name: 'send' });
        await user.type(input, '/feedback');

        const mirror = screen.getByText('module.chat.reportDestination', {
          selector: '.feedbackPlaceholder',
        });
        expect(mirror.closest('[aria-hidden="true"]')).not.toBeNull();
        expect(input).toHaveValue('/feedback');
        expect(input.selectionStart).toBe('/feedback'.length);
        expect(input).toHaveFocus();
        expect(screen.getByRole('button', { name: 'attach' })).toBe(attach);
        expect(attach).toBeDisabled();
        expect(reportButton()).toBe(send);

        await user.type(input, ' detail');
        expect(mirror).not.toBeInTheDocument();
        expect(input).toHaveValue('/feedback detail');

        await user.keyboard('{Backspace>6/}');
        expect(
          screen.getByText('module.chat.reportDestination', {
            selector: '.feedbackPlaceholder',
          }),
        ).toBeInTheDocument();
        expect(input).toHaveFocus();

        await user.clear(input);
        expect(
          screen.queryByText('module.chat.reportDestination'),
        ).not.toBeInTheDocument();
        expect(attach).toBeEnabled();
        await user.type(input, 'ordinary question');
        await user.click(send);
        expect(mockGetRunMessage).toHaveBeenCalledTimes(1);
        expect(mockSubmitFeedback).not.toHaveBeenCalled();
      },
    );

    it('highlights only the command and sends multiline feedback outside Ask', async () => {
      mockIsCurrentUserCourseOwner = null;
      let finishReport!: (id: number) => void;
      mockSubmitFeedback.mockImplementationOnce(
        () =>
          new Promise<number>(resolve => {
            finishReport = resolve;
          }),
      );
      renderComposer();
      const input = screen.getByLabelText('ask-input');
      fireEvent.change(input, { target: { value: '/feedback' } });
      expect(screen.getByText('/feedback', { selector: 'span' })).toHaveClass(
        'reportCommand',
      );
      expect(screen.getByRole('status')).toHaveTextContent(
        'module.chat.reportDestination',
      );
      fireEvent.click(reportButton());
      expect(mockSubmitFeedback).not.toHaveBeenCalled();
      expect(mockTrackEvent).not.toHaveBeenCalled();

      const body = 'The slide is blank.\n\nPlease check the diagram.';
      fireEvent.change(input, { target: { value: `/feedback\n${body}` } });
      fireEvent.keyDown(input, { key: 'Enter' });
      expect(input).toBeEnabled();
      expect(
        screen.getByRole('button', { name: 'module.auth.sending' }),
      ).toHaveAttribute('aria-disabled', 'true');
      fireEvent.keyDown(input, { key: 'Enter' });
      expect(mockSubmitFeedback).toHaveBeenCalledTimes(1);
      expect(mockSubmitFeedback).toHaveBeenCalledWith(
        { feedback: body },
        { skipErrorToast: true },
      );
      expect(input).toHaveValue(`/feedback\n${body}`);
      expect(mockTrackEvent.mock.calls).toEqual([
        ['learner_report_submit_attempt', { submission_method: 'keyboard' }],
      ]);

      await act(async () => finishReport(42));

      expect(input).toHaveValue('');
      expect(mockGetRunMessage).not.toHaveBeenCalled();
      expect(useAskStateStore.getState().askListByAnchorElementBid).toEqual({});
      expect(toast).toHaveBeenCalledWith(
        expect.objectContaining({
          title: 'module.auth.feedbackSubmitted',
        }),
      );
      expect(mockTrackEvent.mock.calls).toEqual([
        ['learner_report_submit_attempt', { submission_method: 'keyboard' }],
        [
          'learner_report_submit_result',
          { submission_method: 'keyboard', outcome: 'success' },
        ],
      ]);
    });

    it('keeps a failed draft and sends it on retry even when tracking fails', async () => {
      mockSubmitFeedback.mockRejectedValueOnce(new Error('Network failure'));
      mockSubmitFeedback.mockResolvedValueOnce(42);
      renderComposer();
      const input = screen.getByLabelText('ask-input');
      const draft = '/feedback Please fix the diagram.';
      fireEvent.change(input, { target: { value: draft } });
      fireEvent.click(reportButton());

      await waitFor(() =>
        expect(toast).toHaveBeenCalledWith(
          expect.objectContaining({ title: 'module.chat.reportSubmitFailed' }),
        ),
      );
      expect(input).toHaveValue(draft);
      expect(toast).toHaveBeenCalledWith(
        expect.objectContaining({
          title: 'module.chat.reportSubmitFailed',
          variant: 'destructive',
        }),
      );
      expect(mockTrackEvent.mock.calls).toEqual([
        ['learner_report_submit_attempt', { submission_method: 'button' }],
        [
          'learner_report_submit_result',
          { submission_method: 'button', outcome: 'failed' },
        ],
      ]);

      mockTrackEvent.mockImplementationOnce(() => {
        throw new Error('Tracking unavailable');
      });
      fireEvent.click(reportButton());
      await waitFor(() => expect(input).toHaveValue(''));
      expect(mockSubmitFeedback.mock.calls[0]).toEqual(
        mockSubmitFeedback.mock.calls[1],
      );
      expect(mockGetRunMessage).not.toHaveBeenCalled();
    });

    it('keeps an oversized multiline draft for editing and accepts the exact storage limit', async () => {
      mockSubmitFeedback.mockResolvedValueOnce(42);
      renderComposer();
      const input = screen.getByLabelText('ask-input');
      const atLimit = `${'🙂'.repeat(299)}\n`;
      const oversized = `/feedback ${atLimit}a`;
      fireEvent.change(input, { target: { value: oversized } });
      fireEvent.click(reportButton());
      expect(input).toHaveValue(oversized);
      expect(mockSubmitFeedback).not.toHaveBeenCalled();
      expect(mockTrackEvent).not.toHaveBeenCalled();
      expect(toast).toHaveBeenCalledWith(
        expect.objectContaining({
          title: 'module.feedback.feedbackTooLong',
          'data-failure-category': 'input',
        }),
      );

      fireEvent.change(input, { target: { value: `/feedback ${atLimit}` } });
      fireEvent.click(reportButton());
      await waitFor(() => expect(input).toHaveValue(''));
      expect(mockSubmitFeedback).toHaveBeenCalledWith(
        { feedback: atLimit },
        { skipErrorToast: true },
      );
    });

    it('retries a leading-space Ask through Ask after a rejection', async () => {
      renderComposer();
      const input = screen.getByLabelText('ask-input');
      const draft = ' /feedback is the command I am asking about. ';
      fireEvent.change(input, { target: { value: draft } });
      fireEvent.click(screen.getByRole('button', { name: 'send' }));
      await act(async () => {
        await activeRun?.onMessage({ type: SSE_OUTPUT_TYPE.ERROR });
      });
      expect(input).toHaveValue(draft);

      fireEvent.click(screen.getByRole('button', { name: 'send' }));
      expect(mockGetRunMessage).toHaveBeenCalledTimes(2);
      expect(mockGetRunMessage.mock.calls.map(call => call[3].input)).toEqual([
        draft.trim(),
        draft.trim(),
      ]);
      expect(mockSubmitFeedback).not.toHaveBeenCalled();
    });

    it.each(['a new question', '/feedback a new report'])(
      'keeps %p and retries the earlier Ask independently',
      async draft => {
        renderComposer();
        const input = screen.getByLabelText('ask-input');
        fireEvent.change(input, { target: { value: 'Earlier question' } });
        fireEvent.click(screen.getByRole('button', { name: 'send' }));
        fireEvent.change(input, { target: { value: draft } });
        await act(async () => {
          await activeRun?.onMessage({ type: SSE_OUTPUT_TYPE.ERROR });
        });
        expect(input).toHaveValue(draft);
        fireEvent.click(
          screen.getByRole('button', { name: 'module.chat.retryAsk' }),
        );
        expect(mockGetRunMessage).toHaveBeenCalledTimes(2);
        expect(mockGetRunMessage.mock.calls[1][3].input).toBe(
          'Earlier question',
        );
        expect(mockTrackEvent).toHaveBeenLastCalledWith(
          'learner_follow_up_submit',
          {
            surface: 'learner_desktop',
            submission_method: 'keyboard',
          },
        );
        expect(input).toHaveValue(draft);
        expect(mockSubmitFeedback).not.toHaveBeenCalled();

        await act(async () => {
          await activeRun?.onMessage({
            type: SSE_OUTPUT_TYPE.TEXT_END,
            is_terminal: true,
          });
        });
        expect(
          screen.queryByRole('button', { name: 'module.chat.retryAsk' }),
        ).not.toBeInTheDocument();
        expect(input).toHaveValue(draft);
      },
    );

    it.each([
      ['/feedbacks are questions', false],
      ['Can I use /feedback here?', false],
      [' /feedback with a leading space', false],
      ['/report Please fix the diagram.', false],
      ['/feedback preview text', true],
    ])('routes %s through ordinary Ask (preview=%s)', (draft, previewMode) => {
      renderComposer(previewMode);
      fireEvent.change(screen.getByLabelText('ask-input'), {
        target: { value: draft },
      });
      fireEvent.click(screen.getByRole('button', { name: 'send' }));
      expect(mockGetRunMessage).toHaveBeenCalledTimes(1);
      expect(mockSubmitFeedback).not.toHaveBeenCalled();
      expect(mockTrackEvent).toHaveBeenCalledTimes(1);
      expect(mockTrackEvent.mock.calls[0][0]).toBe('learner_follow_up_submit');
    });
  });

  it('keeps a failed Ask retry on its original course, lesson, and element', async () => {
    const originalTarget = {
      isExpanded: true,
      shifu_bid: 'course-1',
      outline_bid: 'lesson-1',
      element_bid: 'element-1',
    };
    const { rerender } = render(<AskBlock {...originalTarget} />);
    const input = () => screen.getByLabelText('ask-input');
    const retryButton = () =>
      screen.queryByRole('button', { name: 'module.chat.retryAsk' });

    fireEvent.change(input(), {
      target: { value: 'Question for element one' },
    });
    fireEvent.click(screen.getByRole('button', { name: 'send' }));
    fireEvent.change(input(), {
      target: { value: 'Newer draft on element one' },
    });
    await act(async () => {
      await activeRun?.onMessage({ type: SSE_OUTPUT_TYPE.ERROR });
    });
    expect(retryButton()).toBeInTheDocument();
    expect(screen.getByText('Question for element one')).toBeInTheDocument();

    rerender(
      <AskBlock
        {...originalTarget}
        element_bid='element-2'
      />,
    );
    expect(retryButton()).not.toBeInTheDocument();
    expect(
      screen.queryByText('Question for element one'),
    ).not.toBeInTheDocument();

    fireEvent.change(input(), {
      target: { value: 'Question for element two' },
    });
    fireEvent.click(screen.getByRole('button', { name: 'send' }));
    fireEvent.change(input(), {
      target: { value: 'Newer draft on element two' },
    });
    await act(async () => {
      await activeRun?.onMessage({ type: SSE_OUTPUT_TYPE.ERROR });
    });
    expect(retryButton()).toBeInTheDocument();
    expect(screen.getByText('Question for element two')).toBeInTheDocument();
    expect(
      screen.queryByText('Question for element one'),
    ).not.toBeInTheDocument();

    rerender(
      <AskBlock
        {...originalTarget}
        outline_bid='lesson-2'
      />,
    );
    expect(retryButton()).not.toBeInTheDocument();

    rerender(
      <AskBlock
        {...originalTarget}
        shifu_bid='course-2'
      />,
    );
    expect(retryButton()).not.toBeInTheDocument();

    rerender(<AskBlock {...originalTarget} />);
    expect(retryButton()).toBeInTheDocument();
    expect(screen.getByText('Question for element one')).toBeInTheDocument();
    expect(
      screen.queryByText('Question for element two'),
    ).not.toBeInTheDocument();

    fireEvent.click(retryButton()!);
    expect(mockGetRunMessage).toHaveBeenCalledTimes(3);
    expect(mockGetRunMessage.mock.calls[2][0]).toBe('course-1');
    expect(mockGetRunMessage.mock.calls[2][1]).toBe('lesson-1');
    expect(mockGetRunMessage.mock.calls[2][3]).toMatchObject({
      input: 'Question for element one',
      reload_generated_block_bid: 'element-1',
      reload_element_bid: 'element-1',
    });

    await act(async () => {
      await activeRun?.onMessage({
        type: SSE_OUTPUT_TYPE.TEXT_END,
        is_terminal: true,
      });
    });

    rerender(
      <AskBlock
        {...originalTarget}
        element_bid='element-2'
      />,
    );
    expect(retryButton()).toBeInTheDocument();
    expect(screen.getByText('Question for element two')).toBeInTheDocument();
    fireEvent.click(retryButton()!);
    expect(mockGetRunMessage).toHaveBeenCalledTimes(4);
    expect(mockGetRunMessage.mock.calls[3][0]).toBe('course-1');
    expect(mockGetRunMessage.mock.calls[3][1]).toBe('lesson-1');
    expect(mockGetRunMessage.mock.calls[3][3]).toMatchObject({
      input: 'Question for element two',
      reload_generated_block_bid: 'element-2',
      reload_element_bid: 'element-2',
    });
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
    'sends Ask requests without TTS in %s mode',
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
        target: { value: 'learner question' },
      });
      fireEvent.click(screen.getByRole('button', { name: 'send' }));

      await waitFor(() => expect(activeRun).toBeDefined());
      expect(mockGetRunMessage.mock.calls[0][3]).toMatchObject({
        input: 'learner question',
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

      expect(screen.getByText('learner question')).toBeInTheDocument();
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

  it('does not start a preview question before ownership is resolved', async () => {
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
      target: { value: 'learner question' },
    });
    fireEvent.click(screen.getByRole('button', { name: 'send' }));

    await act(async () => {});
    expect(mockGetRunMessage).not.toHaveBeenCalled();
    expect(
      useAskStateStore.getState().askListByAnchorElementBid['block-1'] ?? [],
    ).toHaveLength(0);
  });

  it('rolls back a partial answer when the transport fails', async () => {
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
      target: { value: 'learner question' },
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
    ).toBe('learner question');
    expect(activeRun?.source.close).toHaveBeenCalled();
  });

  it('rolls back and closes the Ask stream when response handling throws', async () => {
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
      target: { value: 'learner question' },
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
    ).toBe('learner question');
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
      target: { value: 'learner question' },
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

  it('keeps typewriter enabled when Ask done is non-terminal', async () => {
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
      target: { value: 'learner question' },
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
        content: 'learner question',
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
    expect(screen.getByTestId('ask-answer')).toHaveAttribute(
      'data-typewriter-pacing',
      'content-aware',
    );
    expect(screen.getByTestId('ask-answer')).toHaveAttribute(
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
        content: 'learner question',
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
      target: { value: 'learner question' },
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

  it('renders every question inline without controls or typewriter in print mode', () => {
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
      .getAllByTestId('ask-answer')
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
        target: { value: 'learner question' },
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
      ).toBe('learner question');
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

  describe('listen Ask composer target changes', () => {
    const listenAsk = ({
      shifuBid = 'course-1',
      outlineBid = 'lesson-1',
      elementBid,
      mobileStyle = false,
      isLoggedIn = false,
      previewMode = false,
    }: {
      shifuBid?: string;
      outlineBid?: string;
      elementBid: string;
      mobileStyle?: boolean;
      isLoggedIn?: boolean;
      previewMode?: boolean;
    }) => (
      <AppContext.Provider
        value={{
          isLoggedIn,
          mobileStyle,
          userInfo: null,
          theme: 'light',
          frameLayout: 0,
        }}
      >
        <AskBlock
          className='listen-slide-ask-block'
          isExpanded={true}
          preview_mode={previewMode}
          shifu_bid={shifuBid}
          outline_bid={outlineBid}
          element_bid={elementBid}
          askList={[]}
        />
      </AppContext.Provider>
    );

    const sendQuestion = async (question: string) => {
      const previousCalls = mockGetRunMessage.mock.calls.length;
      fireEvent.change(screen.getByLabelText('ask-input'), {
        target: { value: question },
      });
      fireEvent.click(screen.getByRole('button', { name: 'send' }));
      await waitFor(() =>
        expect(mockGetRunMessage.mock.calls.length).toBe(previousCalls + 1),
      );
    };

    const failActiveRun = async () => {
      await act(async () => {
        await activeRun?.onMessage({
          type: SSE_OUTPUT_TYPE.ERROR,
          content: 'Unavailable',
        });
      });
    };

    it('does not restore a failed slide A question into slide B composer', async () => {
      const { rerender } = render(listenAsk({ elementBid: 'element-a' }));

      await sendQuestion('Question for A');
      expect(mockGetRunMessage.mock.calls[0]?.[3]).toMatchObject({
        input: 'Question for A',
        reload_element_bid: 'element-a',
      });

      rerender(listenAsk({ elementBid: 'element-b' }));
      await failActiveRun();

      expect(
        (screen.getByLabelText('ask-input') as HTMLTextAreaElement).value,
      ).toBe('');

      fireEvent.change(screen.getByLabelText('ask-input'), {
        target: { value: 'Question for B' },
      });
      fireEvent.click(screen.getByRole('button', { name: 'send' }));

      await waitFor(() => expect(mockGetRunMessage).toHaveBeenCalledTimes(2));
      expect(mockGetRunMessage.mock.calls[1]?.[0]).toBe('course-1');
      expect(mockGetRunMessage.mock.calls[1]?.[1]).toBe('lesson-1');
      expect(mockGetRunMessage.mock.calls[1]?.[3]).toMatchObject({
        input: 'Question for B',
        reload_element_bid: 'element-b',
      });
    });

    it('does not restore failed slide A images into slide B composer', async () => {
      const url =
        '/api/storage/courses/learner-images/' + 'a'.repeat(32) + '.png';
      mockUploadLearnerImage.mockResolvedValueOnce(url);
      const { rerender, container } = render(
        listenAsk({ elementBid: 'element-a' }),
      );

      fireEvent.change(container.querySelector('input[type=file]')!, {
        target: {
          files: [new File(['image'], 'slide-a.png', { type: 'image/png' })],
        },
      });
      await waitFor(() =>
        expect(
          screen.getByRole('img', { name: 'uploaded image' }),
        ).toBeInTheDocument(),
      );

      fireEvent.change(screen.getByLabelText('ask-input'), {
        target: { value: 'Question for A' },
      });
      fireEvent.click(screen.getByRole('button', { name: 'send' }));
      await waitFor(() => expect(activeRun).toBeDefined());

      rerender(listenAsk({ elementBid: 'element-b' }));
      await failActiveRun();

      expect(
        (screen.getByLabelText('ask-input') as HTMLTextAreaElement).value,
      ).toBe('');
      expect(
        screen.queryByRole('img', { name: 'uploaded image' }),
      ).not.toBeInTheDocument();
    });

    it('clears a restored slide A draft after the listen composer moves to slide B', async () => {
      const { rerender } = render(listenAsk({ elementBid: 'element-a' }));

      await sendQuestion('Question for A');
      await failActiveRun();
      expect(
        (screen.getByLabelText('ask-input') as HTMLTextAreaElement).value,
      ).toBe('Question for A');

      rerender(listenAsk({ elementBid: 'element-b' }));

      expect(
        (screen.getByLabelText('ask-input') as HTMLTextAreaElement).value,
      ).toBe('');
    });

    it.each(['before', 'after'])(
      'returns a failed slide A question and its image when the send fails %s leaving the slide',
      async failure => {
        const url =
          '/api/storage/courses/learner-images/' + 'a'.repeat(32) + '.png';
        mockUploadLearnerImage.mockResolvedValueOnce(url);
        const { rerender, container } = render(
          listenAsk({ elementBid: 'element-a' }),
        );
        fireEvent.change(container.querySelector('input[type=file]')!, {
          target: {
            files: [new File(['image'], 'slide-a.png', { type: 'image/png' })],
          },
        });
        await screen.findByRole('img', { name: 'uploaded image' });
        await sendQuestion('Question for A');
        expect(
          screen.queryByRole('img', { name: 'uploaded image' }),
        ).not.toBeInTheDocument();

        if (failure === 'before') await failActiveRun();
        rerender(listenAsk({ elementBid: 'element-b' }));
        if (failure === 'after') await failActiveRun();
        expect(screen.getByLabelText('ask-input')).toHaveValue('');
        expect(
          screen.queryByRole('img', { name: 'uploaded image' }),
        ).not.toBeInTheDocument();

        rerender(listenAsk({ elementBid: 'element-a' }));
        expect(screen.getByLabelText('ask-input')).toHaveValue(
          'Question for A',
        );
        expect(
          screen.getByRole('img', { name: 'uploaded image' }),
        ).toHaveAttribute('data-src', url);
      },
    );

    it('does not replace text typed on slide B with the failed slide A draft', async () => {
      const { rerender } = render(listenAsk({ elementBid: 'element-a' }));
      await sendQuestion('Question for A');
      rerender(listenAsk({ elementBid: 'element-b' }));
      await failActiveRun();
      fireEvent.change(screen.getByLabelText('ask-input'), {
        target: { value: 'Typed on B' },
      });

      rerender(listenAsk({ elementBid: 'element-a' }));
      expect(screen.getByLabelText('ask-input')).toHaveValue('Typed on B');

      fireEvent.change(screen.getByLabelText('ask-input'), {
        target: { value: '' },
      });
      rerender(listenAsk({ elementBid: 'element-b' }));
      rerender(listenAsk({ elementBid: 'element-a' }));
      expect(screen.getByLabelText('ask-input')).toHaveValue('Question for A');
    });

    it.each(['rejection', 'transport error', 'stream close', 'handler error'])(
      'keeps newer text when a same-slide send fails with a %s',
      async failure => {
        render(listenAsk({ elementBid: 'element-a' }));
        await sendQuestion('Original question');
        const input = screen.getByLabelText('ask-input');
        expect(input).toBeEnabled();
        fireEvent.change(input, { target: { value: 'New question' } });

        if (failure === 'rejection') {
          await failActiveRun();
        } else if (failure === 'handler error') {
          await act(async () => {
            await activeRun?.onMessage({
              type: SSE_OUTPUT_TYPE.ELEMENT,
              get content(): Record<string, unknown> {
                throw new Error('invalid response payload');
              },
            });
          });
        } else {
          act(() => {
            if (failure === 'transport error') activeRun?.source.emit('error');
            else activeRun?.source.close();
          });
        }
        expect(input).toHaveValue('New question');
        fireEvent.click(screen.getByRole('button', { name: 'send' }));
        expect(mockGetRunMessage.mock.calls[1]?.[3]).toMatchObject({
          input: 'New question',
          reload_element_bid: 'element-a',
        });
      },
    );

    it.each(['pending', 'successful'])(
      'does not revive a deferred draft after a newer send on that slide is %s',
      async state => {
        const slideA = listenAsk({ elementBid: 'element-a' });
        const slideB = listenAsk({ elementBid: 'element-b' });
        const { rerender, container } = render(slideA);
        mockUploadLearnerImage.mockResolvedValueOnce(
          '/api/storage/courses/learner-images/' + 'a'.repeat(32) + '.png',
        );
        fireEvent.change(container.querySelector('input[type=file]')!, {
          target: {
            files: [new File(['image'], 'old.png', { type: 'image/png' })],
          },
        });
        await screen.findByRole('img', { name: 'uploaded image' });
        await sendQuestion('Old question');
        rerender(slideB);
        await failActiveRun();
        fireEvent.change(screen.getByLabelText('ask-input'), {
          target: { value: 'New question' },
        });
        rerender(slideA);
        fireEvent.click(screen.getByRole('button', { name: 'send' }));
        expect(mockGetRunMessage.mock.calls[1]?.[3]).toMatchObject({
          input: 'New question',
          reload_element_bid: 'element-a',
        });
        if (state === 'successful') {
          await act(async () => {
            await activeRun?.onMessage({
              type: SSE_OUTPUT_TYPE.TEXT_END,
              is_terminal: true,
            });
          });
        }

        mockTrackEvent.mockClear();
        rerender(slideB);
        rerender(slideA);
        expect(screen.getByLabelText('ask-input')).toHaveValue('');
        expect(
          screen.queryByRole('img', { name: 'uploaded image' }),
        ).not.toBeInTheDocument();
        expect(mockTrackEvent).not.toHaveBeenCalled();
      },
    );

    it('preserves a deferred question when another slide sends successfully', async () => {
      const slideA = listenAsk({ elementBid: 'element-a' });
      const { rerender } = render(slideA);
      await sendQuestion('Question for A');
      rerender(listenAsk({ elementBid: 'element-b' }));
      await failActiveRun();
      await sendQuestion('Question for B');
      await act(async () => {
        await activeRun?.onMessage({
          type: SSE_OUTPUT_TYPE.TEXT_END,
          is_terminal: true,
        });
      });
      rerender(slideA);
      expect(screen.getByLabelText('ask-input')).toHaveValue('Question for A');
    });

    describe('attachment callbacks during a send', () => {
      const renderer = jest.requireMock<
        typeof import('markdown-flow-ui/renderer')
      >('markdown-flow-ui/renderer');
      afterEach(() => {
        jest.restoreAllMocks();
      });

      it('ignores a late file selection until the stream settles', async () => {
        const input = jest.spyOn(renderer, 'MarkdownFlowInput');
        render(listenAsk({ elementBid: 'element-a' }));
        const before = input.mock.lastCall?.[0].imageInput;
        expect(before?.onSelect).toEqual(expect.any(Function));
        await sendQuestion('Question for A');
        expect(input.mock.lastCall?.[0].imageInput?.disabled).toBe(true);

        // Simulate a picker opened before the input was disabled.
        const file = new File(['image'], 'new.png', { type: 'image/png' });
        await act(async () => {
          before?.onSelect?.([file]);
        });
        expect(mockUploadLearnerImage).not.toHaveBeenCalled();
        await failActiveRun();
        expect(screen.getByLabelText('ask-input')).toHaveValue(
          'Question for A',
        );
        expect(input.mock.lastCall?.[0].imageInput?.disabled).toBe(false);
        mockUploadLearnerImage.mockResolvedValueOnce(
          '/api/storage/courses/learner-images/' + 'a'.repeat(32) + '.png',
        );
        await act(async () => {
          input.mock.lastCall?.[0].imageInput?.onSelect?.([file]);
        });
        expect(mockUploadLearnerImage).toHaveBeenCalledTimes(1);
      });

      it('protects a restored image from a delayed removal while another slide streams', async () => {
        const input = jest.spyOn(renderer, 'MarkdownFlowInput');
        const slideA = listenAsk({ elementBid: 'element-a' });
        const { rerender, container } = render(slideA);
        const url =
          '/api/storage/courses/learner-images/' + 'a'.repeat(32) + '.png';
        mockUploadLearnerImage.mockResolvedValueOnce(url);
        fireEvent.change(container.querySelector('input[type=file]')!, {
          target: {
            files: [new File(['image'], 'slide-a.png', { type: 'image/png' })],
          },
        });
        await screen.findByRole('img', { name: 'uploaded image' });
        await sendQuestion('Question for A');
        await failActiveRun();
        const before = input.mock.lastCall?.[0].imageInput;
        expect(before?.onRemove).toEqual(expect.any(Function));
        rerender(listenAsk({ elementBid: 'element-b' }));
        await sendQuestion('Question for B');
        rerender(slideA);
        expect(input.mock.lastCall?.[0].imageInput?.disabled).toBe(true);
        act(() => before?.onRemove?.(0));
        expect(
          screen.getByRole('img', { name: 'uploaded image' }),
        ).toHaveAttribute('data-src', url);
        await failActiveRun();
        act(() => input.mock.lastCall?.[0].imageInput?.onRemove?.(0));
        expect(
          screen.queryByRole('img', { name: 'uploaded image' }),
        ).not.toBeInTheDocument();
      });
    });

    it('keeps a deliberate clear while the original question is in flight', async () => {
      render(listenAsk({ elementBid: 'element-a' }));
      await sendQuestion('Original question');
      const input = screen.getByLabelText('ask-input');
      fireEvent.change(input, { target: { value: 'Correction' } });
      fireEvent.change(input, { target: { value: '' } });
      await failActiveRun();
      expect(input).toHaveValue('');
    });

    it('defers failed text and images when the learner types on B and returns to A before failure', async () => {
      const url =
        '/api/storage/courses/learner-images/' + 'a'.repeat(32) + '.png';
      mockUploadLearnerImage.mockResolvedValueOnce(url);
      const slideA = listenAsk({ elementBid: 'element-a' });
      const slideB = listenAsk({ elementBid: 'element-b' });
      const { container, rerender } = render(slideA);
      fireEvent.change(container.querySelector('input[type=file]')!, {
        target: {
          files: [new File(['image'], 'slide-a.png', { type: 'image/png' })],
        },
      });
      await screen.findByRole('img', { name: 'uploaded image' });
      await sendQuestion('Question for A');
      rerender(slideB);
      fireEvent.change(screen.getByLabelText('ask-input'), {
        target: { value: 'Typed on B' },
      });
      rerender(slideA);
      await failActiveRun();
      expect(screen.getByLabelText('ask-input')).toHaveValue('Typed on B');
      expect(
        screen.queryByRole('img', { name: 'uploaded image' }),
      ).not.toBeInTheDocument();

      fireEvent.change(screen.getByLabelText('ask-input'), {
        target: { value: '' },
      });
      rerender(slideB);
      expect(screen.getByLabelText('ask-input')).toHaveValue('');
      rerender(slideA);
      expect(screen.getByLabelText('ask-input')).toHaveValue('Question for A');
      expect(
        screen.getByRole('img', { name: 'uploaded image' }),
      ).toHaveAttribute('data-src', url);
    });

    it.each([
      { mobileStyle: false, isLoggedIn: false, surface: 'learner_desktop' },
      { mobileStyle: true, isLoggedIn: true, surface: 'learner_mobile' },
    ])('counts only actual draft recoveries on $surface', async options => {
      const slide = (elementBid: string) =>
        listenAsk({ ...options, elementBid });
      const { rerender } = render(slide('element-a'));
      await sendQuestion('Private question');
      mockTrackEvent.mockClear();
      await failActiveRun();
      expect(screen.getByLabelText('ask-input')).toHaveValue(
        'Private question',
      );
      rerender(slide('element-b'));
      fireEvent.change(screen.getByLabelText('ask-input'), {
        target: { value: 'Keep this newer draft' },
      });
      rerender(slide('element-a'));
      expect(mockTrackEvent).not.toHaveBeenCalled();

      fireEvent.change(screen.getByLabelText('ask-input'), {
        target: { value: '' },
      });
      rerender(slide('element-b'));
      expect(mockTrackEvent).not.toHaveBeenCalled();
      rerender(slide('element-a'));
      expect(screen.getByLabelText('ask-input')).toHaveValue(
        'Private question',
      );
      rerender(slide('element-a'));
      const event = [
        'learner_follow_up_draft_restored',
        { surface: options.surface },
      ];
      expect(mockTrackEvent.mock.calls).toEqual([event]);

      rerender(slide('element-b'));
      rerender(slide('element-a'));
      expect(mockTrackEvent.mock.calls).toEqual([event, event]);
    });

    it('restores a preview draft without reporting it', async () => {
      const slideA = listenAsk({ elementBid: 'element-a', previewMode: true });
      const { rerender } = render(slideA);
      await sendQuestion('Preview question');
      mockTrackEvent.mockClear();
      rerender(listenAsk({ elementBid: 'element-b', previewMode: true }));
      await failActiveRun();
      rerender(slideA);
      expect(screen.getByLabelText('ask-input')).toHaveValue(
        'Preview question',
      );
      expect(mockTrackEvent).not.toHaveBeenCalled();
    });

    it.each(['throws', 'rejects'])(
      'restores attachments and permits retry when recovery tracking %s',
      async failure => {
        const url =
          '/api/storage/courses/learner-images/' + 'b'.repeat(32) + '.png';
        mockUploadLearnerImage.mockResolvedValueOnce(url);
        const slideA = listenAsk({ elementBid: 'element-a' });
        const { container, rerender } = render(slideA);
        fireEvent.change(container.querySelector('input[type=file]')!, {
          target: {
            files: [new File(['image'], 'private.png', { type: 'image/png' })],
          },
        });
        await screen.findByRole('img', { name: 'uploaded image' });
        await sendQuestion('Private question');
        rerender(listenAsk({ elementBid: 'element-b' }));
        await failActiveRun();
        mockTrackEvent.mockClear();
        mockTrackEvent.mockImplementationOnce(() => {
          const error = new Error('tracking unavailable');
          if (failure === 'throws') throw error;
          return Promise.reject(error);
        });
        rerender(slideA);
        expect(mockTrackEvent.mock.calls).toEqual([
          ['learner_follow_up_draft_restored', { surface: 'learner_desktop' }],
        ]);
        expect(screen.getByLabelText('ask-input')).toHaveValue(
          'Private question',
        );
        expect(
          screen.getByRole('img', { name: 'uploaded image' }),
        ).toHaveAttribute('data-src', url);
        fireEvent.click(screen.getByRole('button', { name: 'send' }));
        expect(mockGetRunMessage.mock.calls[1]?.[3]).toEqual(
          mockGetRunMessage.mock.calls[0][3],
        );
      },
    );

    it('keeps unsent typed text after the listen composer moves to slide B', () => {
      const { rerender } = render(listenAsk({ elementBid: 'element-a' }));

      fireEvent.change(screen.getByLabelText('ask-input'), {
        target: { value: 'Unsent question for A' },
      });
      expect(
        (screen.getByLabelText('ask-input') as HTMLTextAreaElement).value,
      ).toBe('Unsent question for A');

      rerender(listenAsk({ elementBid: 'element-b' }));

      expect(
        (screen.getByLabelText('ask-input') as HTMLTextAreaElement).value,
      ).toBe('Unsent question for A');
    });

    it('keeps an edited restored draft after the listen composer moves to slide B', async () => {
      const { rerender } = render(listenAsk({ elementBid: 'element-a' }));

      await sendQuestion('Question for A');
      await failActiveRun();
      expect(
        (screen.getByLabelText('ask-input') as HTMLTextAreaElement).value,
      ).toBe('Question for A');

      fireEvent.change(screen.getByLabelText('ask-input'), {
        target: { value: 'Edited question for A' },
      });
      rerender(listenAsk({ elementBid: 'element-b' }));

      expect(
        (screen.getByLabelText('ask-input') as HTMLTextAreaElement).value,
      ).toBe('Edited question for A');
    });

    it('clears attached images when only the course changes', async () => {
      const url =
        '/api/storage/courses/learner-images/' + 'a'.repeat(32) + '.png';
      mockUploadLearnerImage.mockResolvedValueOnce(url);
      const { rerender, container } = render(
        listenAsk({ elementBid: 'element-a' }),
      );

      fireEvent.change(container.querySelector('input[type=file]')!, {
        target: {
          files: [new File(['image'], 'course-1.png', { type: 'image/png' })],
        },
      });
      await waitFor(() =>
        expect(
          screen.getByRole('img', { name: 'uploaded image' }),
        ).toBeInTheDocument(),
      );

      rerender(
        listenAsk({
          shifuBid: 'course-2',
          elementBid: 'element-a',
        }),
      );

      await waitFor(() =>
        expect(
          screen.queryByRole('img', { name: 'uploaded image' }),
        ).not.toBeInTheDocument(),
      );
    });

    it('does not restore a failed question after a lesson or course switch', async () => {
      const { rerender } = render(listenAsk({ elementBid: 'element-a' }));

      await sendQuestion('Question for A');
      rerender(
        listenAsk({
          outlineBid: 'lesson-2',
          elementBid: 'element-a',
        }),
      );
      await failActiveRun();
      expect(
        (screen.getByLabelText('ask-input') as HTMLTextAreaElement).value,
      ).toBe('');

      rerender(listenAsk({ elementBid: 'element-a' }));
      await sendQuestion('Question for A again');
      rerender(
        listenAsk({
          shifuBid: 'course-2',
          elementBid: 'element-a',
        }),
      );
      act(() => {
        activeRun?.source.emit('error');
      });
      expect(
        (screen.getByLabelText('ask-input') as HTMLTextAreaElement).value,
      ).toBe('');
    });

    it('still restores an unedited failure on the same slide', async () => {
      render(listenAsk({ elementBid: 'element-a' }));

      await sendQuestion('Question for A');
      await failActiveRun();

      expect(
        (screen.getByLabelText('ask-input') as HTMLTextAreaElement).value,
      ).toBe('Question for A');
    });

    it('still clears the composer after a successful same-slide send', async () => {
      render(listenAsk({ elementBid: 'element-a' }));

      await sendQuestion('Question for A');
      await act(async () => {
        await activeRun?.onMessage({
          type: SSE_OUTPUT_TYPE.TEXT_END,
          is_terminal: true,
        });
      });

      expect(
        (screen.getByLabelText('ask-input') as HTMLTextAreaElement).value,
      ).toBe('');
    });
  });
});
