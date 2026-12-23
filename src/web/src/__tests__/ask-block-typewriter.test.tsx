import type { ImageInputOptions } from 'markdown-flow-ui/renderer';
import React from 'react';
import {
  act,
  fireEvent,
  render,
  screen,
  waitFor,
} from '@testing-library/react';
import AskBlock from '@/app/c/[[...id]]/components/chat/AskBlock';
import { AppContext } from '@/components/app-context';
import { useAskStateStore } from '@/app/c/[[...id]]/components/chat/use-ask-state-store';
import { uploadLearnerImage, getRunMessage } from '@/api/learning';

const mockContentRender = jest.fn<null, [Record<string, unknown>]>(() => null);

let activeOnMessage: ((response: any) => Promise<void> | void) | undefined;

jest.mock('react-i18next', () => ({
  useTranslation: () => ({
    t: (key: string) => key,
    i18n: {
      language: 'zh-CN',
      resolvedLanguage: 'zh-CN',
    },
  }),
}));

jest.mock('@/i18n', () => ({
  __esModule: true,
  default: {
    t: (key: string) => key,
  },
}));

jest.mock('@/hooks/use-toast', () => ({
  toast: jest.fn(),
}));

jest.mock('@/hooks/use-tracking', () => ({
  useTracking: () => ({ trackEvent: jest.fn() }),
}));

jest.mock('@/lib/sse-client', () => ({
  dispatchSseBusinessError: jest.fn(),
  openSseStream: jest.fn(),
  onSseData: jest.fn(),
  onSseJson: jest.fn(),
}));

jest.mock('@/api', () => ({
  __esModule: true,
  default: { submitFeedback: jest.fn() },
}));

jest.mock('@/store/use-course-store', () => ({
  useCourseStore: jest.fn(() => ''),
}));

jest.mock('@/store/use-system-store', () => ({
  useSystemStore: jest.fn(() => false),
}));

jest.mock('@/components/ui/Avatar', () => ({
  Avatar: ({ children }: { children?: React.ReactNode }) => (
    <div>{children}</div>
  ),
  AvatarImage: () => null,
}));

jest.mock('markdown-flow-ui/renderer', () => ({
  ContentRender: (props: Record<string, unknown>) => {
    mockContentRender(props);
    return null;
  },
  MarkdownFlowInput: ({
    value,
    onChange,
    onSend,
    showImageInput,
    imageInput,
  }: {
    value?: string;
    onChange?: (event: React.ChangeEvent<HTMLTextAreaElement>) => void;
    onSend?: () => void;
    showImageInput?: boolean;
    imageInput?: ImageInputOptions;
  }) => (
    <div>
      {showImageInput ? (
        <input
          type='file'
          hidden
          onChange={event =>
            imageInput?.onSelect?.(Array.from(event.target.files ?? []))
          }
        />
      ) : null}
      {imageInput?.images.map(url => (
        <span
          key={url}
          role='img'
          aria-label='uploaded image'
        />
      ))}
      <textarea
        data-testid='ask-input'
        value={value as string}
        onChange={onChange}
      />
      <button
        type='button'
        onClick={onSend}
      >
        send
      </button>
    </div>
  ),
}));

jest.mock('@/api/learning', () => ({
  uploadLearnerImage: jest.fn(),
  BLOCK_TYPE: {
    ASK: 'ask',
    ANSWER: 'answer',
  },
  SSE_INPUT_TYPE: {
    ASK: 'ask',
  },
  SSE_OUTPUT_TYPE: {
    HEARTBEAT: 'heartbeat',
    ERROR: 'error',
    CONTENT: 'content',
    ELEMENT: 'element',
    BREAK: 'break',
    TEXT_END: 'done',
  },
  getRunMessage: jest.fn(
    (
      _shifuBid: string,
      _outlineBid: string,
      _previewMode: boolean,
      _body: Record<string, unknown>,
      _creditInsufficientAudience: string,
      onMessage: (response: any) => Promise<void> | void,
    ) => {
      activeOnMessage = onMessage;
      return {
        readyState: 0,
        addEventListener: jest.fn(),
        close: jest.fn(),
      };
    },
  ),
}));

const wrapper = ({ children }: { children: React.ReactNode }) => (
  <AppContext.Provider
    value={{
      isLoggedIn: false,
      mobileStyle: false,
      userInfo: null,
      theme: 'light',
      frameLayout: 0,
    }}
  >
    {children}
  </AppContext.Provider>
);

const getLastContentRenderProps = () => {
  const calls = mockContentRender.mock.calls;
  return calls[calls.length - 1]?.[0] ?? null;
};

describe('AskBlock typewriter lifecycle', () => {
  beforeEach(() => {
    mockContentRender.mockClear();
    activeOnMessage = undefined;
    useAskStateStore.getState().clearLessonScope();
  });

  it('sends an image-only question and restores attachments after an SSE refusal', async () => {
    const url =
      '/api/storage/courses/learner-images/' + 'a'.repeat(32) + '.png';
    jest.mocked(uploadLearnerImage).mockResolvedValueOnce(url);
    const { container } = render(
      <AskBlock
        isExpanded
        shifu_bid='shifu-1'
        outline_bid='lesson-1'
        element_bid='anchor-1'
      />,
      { wrapper },
    );
    fireEvent.change(container.querySelector('input[type=file]')!, {
      target: {
        files: [new File(['image'], 'private.png', { type: 'image/png' })],
      },
    });
    await waitFor(() =>
      expect(
        screen.getByRole('img', { name: 'uploaded image' }),
      ).toBeInTheDocument(),
    );
    fireEvent.click(screen.getByRole('button', { name: 'send' }));
    expect(jest.mocked(getRunMessage).mock.calls.at(-1)?.[3]).toEqual(
      expect.objectContaining({
        input: `![learner-image](${url})`,
        input_type: 'ask',
      }),
    );
    await act(async () => {
      await activeOnMessage?.({ type: 'error', content: 'Unavailable' });
    });
    expect(screen.getByTestId('ask-input')).toHaveValue('');
    expect(screen.getByRole('button', { name: 'send' })).toBeEnabled();
    expect(screen.getAllByRole('img', { name: 'uploaded image' })).toHaveLength(
      1,
    );
  });

  it('retries a failed question with its images while keeping the newer draft intact', async () => {
    const url =
      '/api/storage/courses/learner-images/' + 'a'.repeat(32) + '.png';
    jest.mocked(uploadLearnerImage).mockResolvedValueOnce(url);
    const { container } = render(
      <AskBlock
        isExpanded
        shifu_bid='shifu-1'
        outline_bid='lesson-1'
        element_bid='anchor-1'
      />,
      { wrapper },
    );
    const input = screen.getByTestId('ask-input');
    fireEvent.change(container.querySelector('input[type=file]')!, {
      target: {
        files: [new File(['image'], 'private.png', { type: 'image/png' })],
      },
    });
    await screen.findByRole('img', { name: 'uploaded image' });
    fireEvent.change(input, { target: { value: 'Earlier question' } });
    fireEvent.click(screen.getByRole('button', { name: 'send' }));
    const sentFirst = jest.mocked(getRunMessage).mock.calls.at(-1)?.[3];
    fireEvent.change(input, { target: { value: 'New draft' } });
    await act(async () => {
      await activeOnMessage?.({ type: 'error', content: 'Unavailable' });
    });
    expect(input).toHaveValue('New draft');
    expect(
      screen.queryByRole('img', { name: 'uploaded image' }),
    ).not.toBeInTheDocument();
    fireEvent.click(
      screen.getByRole('button', { name: 'module.chat.retryAsk' }),
    );
    expect(jest.mocked(getRunMessage).mock.calls.at(-1)?.[3]).toEqual(
      sentFirst,
    );
    expect(input).toHaveValue('New draft');

    await act(async () => {
      await activeOnMessage?.({ type: 'done', is_terminal: true });
    });
    fireEvent.click(screen.getByRole('button', { name: 'send' }));
    expect(jest.mocked(getRunMessage).mock.calls.at(-1)?.[3]).toEqual(
      expect.objectContaining({ input: 'New draft' }),
    );
  });

  it('disables typewriter after ask block expand state changes', async () => {
    const { rerender } = render(
      <AskBlock
        askList={[
          {
            type: 'answer' as any,
            content: 'streamed answer',
            shouldUseTypewriter: true,
          },
        ]}
        isExpanded={true}
        shifu_bid='shifu-1'
        outline_bid='lesson-1'
        element_bid='anchor-1'
      />,
      { wrapper },
    );

    expect(getLastContentRenderProps()).toEqual(
      expect.objectContaining({
        enableTypewriter: true,
      }),
    );

    rerender(
      <AskBlock
        askList={[
          {
            type: 'answer' as any,
            content: 'streamed answer',
            shouldUseTypewriter: true,
          },
        ]}
        isExpanded={false}
        shifu_bid='shifu-1'
        outline_bid='lesson-1'
        element_bid='anchor-1'
      />,
    );

    await waitFor(() =>
      expect(getLastContentRenderProps()).toEqual(
        expect.objectContaining({
          enableTypewriter: false,
        }),
      ),
    );
  });

  it('keeps typewriter enabled after terminal Ask streaming ends', async () => {
    render(
      <AskBlock
        askList={[]}
        isExpanded={true}
        shifu_bid='shifu-1'
        outline_bid='lesson-1'
        element_bid='anchor-1'
      />,
      { wrapper },
    );

    fireEvent.change(screen.getByTestId('ask-input'), {
      target: { value: 'who are you' },
    });
    fireEvent.click(screen.getByRole('button', { name: 'send' }));

    await waitFor(() =>
      expect(getLastContentRenderProps()).toEqual(
        expect.objectContaining({
          enableTypewriter: true,
        }),
      ),
    );

    await act(async () => {
      await activeOnMessage?.({
        type: 'content',
        content: 'hello there',
      });
    });

    await waitFor(() =>
      expect(getLastContentRenderProps()).toEqual(
        expect.objectContaining({
          content: 'hello there',
          enableTypewriter: true,
        }),
      ),
    );

    await act(async () => {
      await activeOnMessage?.({
        type: 'done',
        content: '',
        is_terminal: true,
      });
    });

    await waitFor(() =>
      expect(getLastContentRenderProps()).toEqual(
        expect.objectContaining({
          content: 'hello there',
          enableTypewriter: true,
        }),
      ),
    );
  });

  it('keeps locally appended question history after collapsing and rehydrating with a shorter ask list', async () => {
    const initialAskList = [
      {
        type: 'ask' as any,
        content: '你是谁啊',
      },
      {
        type: 'answer' as any,
        content: '我是何少甫',
      },
    ];
    const latestAnswer = '再追问后的答案';
    const { rerender } = render(
      <AskBlock
        askList={initialAskList}
        isExpanded={true}
        shifu_bid='shifu-1'
        outline_bid='lesson-1'
        element_bid='anchor-1'
      />,
      { wrapper },
    );

    await act(async () => {
      useAskStateStore.getState().setAskList('anchor-1', [
        ...initialAskList,
        {
          type: 'ask' as any,
          content: '1111',
        },
        {
          type: 'answer' as any,
          content: latestAnswer,
          shouldUseTypewriter: false,
        },
      ]);
    });

    rerender(
      <AskBlock
        askList={[...initialAskList]}
        isExpanded={false}
        shifu_bid='shifu-1'
        outline_bid='lesson-1'
        element_bid='anchor-1'
      />,
    );

    rerender(
      <AskBlock
        askList={[...initialAskList]}
        isExpanded={true}
        shifu_bid='shifu-1'
        outline_bid='lesson-1'
        element_bid='anchor-1'
      />,
    );

    await waitFor(() =>
      expect(
        useAskStateStore.getState().askListByAnchorElementBid['anchor-1'],
      ).toHaveLength(4),
    );

    expect(mockContentRender).toHaveBeenCalledWith(
      expect.objectContaining({
        content: latestAnswer,
      }),
    );
  });
});
