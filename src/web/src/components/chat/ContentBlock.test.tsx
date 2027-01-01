import type {
  ImageInputOptions,
  OnSendContentParams,
} from 'markdown-flow-ui/renderer';
import { act, fireEvent, render, screen } from '@testing-library/react';
import ContentBlock from './ContentBlock';
import { uploadLearnerImage } from '@/api/learning';
import { waitFor } from '@testing-library/react';
import { ChatContentItemType, type ChatContentItem } from '@/types/chat-ui';

jest.mock('@/components/dictation/DictationInputAction', () => ({
  DictationInputAction: () => null,
}));

jest.mock('@/api/learning', () => ({
  uploadLearnerImage: jest.fn(),
  LESSON_FEEDBACK_INTERACTION_MARKER: 'sys_lesson_feedback_score',
  SYS_INTERACTION_TYPE: {
    NEXT_CHAPTER: '_sys_next_chapter',
    PAY: '_sys_pay',
    LOGIN: '_sys_login',
  },
}));

let mockLanguage = 'es-ES';
const mockRendererProps = jest.fn();

jest.mock('react-i18next', () => ({
  useTranslation: () => ({
    t: (key: string) => key,
    i18n: { language: mockLanguage, resolvedLanguage: mockLanguage },
  }),
}));

jest.mock('markdown-flow-ui/renderer', () => ({
  ContentRender: ({
    content,
    locale,
    lang,
    onPlaceholderAccepted,
    ...props
  }: {
    content: string;
    locale: string;
    lang: string;
    onPlaceholderAccepted?: () => void;
    imageInput?: ImageInputOptions;
    showImageInput?: boolean;
    userInput?: string;
    readonly?: boolean;
    onSend?: (value: OnSendContentParams) => void;
  }) => {
    mockRendererProps(props);
    return (
      <div
        data-testid='course-content'
        data-locale={locale}
        lang={lang}
      >
        {content}
        <button onClick={onPlaceholderAccepted}>accept hint</button>
      </div>
    );
  },
}));

const guideContent: ChatContentItem = {
  element_bid: 'guide-content',
  type: ChatContentItemType.CONTENT,
  content: 'Create your first course',
};
const guideInteraction: ChatContentItem = {
  element_bid: 'guide-interaction',
  type: ChatContentItemType.INTERACTION,
  content: '?[Create a course | Explore courses]',
};
const onSend = jest.fn();

const renderContent = (
  contentLanguage?: string,
  item: ChatContentItem = guideContent,
) =>
  render(
    <ContentBlock
      item={item}
      mobileStyle={false}
      blockBid={item.element_bid}
      contentLanguage={contentLanguage}
      onSend={onSend}
    />,
  );

describe('ContentBlock content language', () => {
  beforeEach(() => {
    mockLanguage = 'es-ES';
  });
  it.each(['es-ES', 'ur-PK'])(
    'keeps the English guide body marked as English under %s controls',
    language => {
      mockLanguage = language;
      renderContent('en-US');

      expect(screen.getByTestId('course-content')).toHaveAttribute(
        'data-locale',
        language,
      );
      expect(screen.getByTestId('course-content')).toHaveAttribute(
        'lang',
        'en-US',
      );
    },
  );

  it('preserves an explicitly known Spanish content language', () => {
    renderContent('es-ES');

    expect(screen.getByTestId('course-content')).toHaveAttribute(
      'data-locale',
      'es-ES',
    );
    expect(screen.getByTestId('course-content')).toHaveAttribute(
      'lang',
      'es-ES',
    );
  });

  it('marks authored guide interaction choices with the known course language', () => {
    renderContent('en-US', guideInteraction);

    expect(screen.getByTestId('course-content')).toHaveAttribute(
      'data-locale',
      'es-ES',
    );
    expect(screen.getByTestId('course-content')).toHaveAttribute(
      'lang',
      'en-US',
    );
  });

  it('keeps system interaction labels outside the course language', () => {
    renderContent('en-US', {
      ...guideInteraction,
      content: '?[Next lesson//_sys_next_chapter]',
    });

    expect(screen.getByTestId('course-content')).toHaveAttribute('lang', '');
  });

  it('does not infer an unknown interaction language from the interface', () => {
    renderContent(undefined, guideInteraction);

    expect(screen.getByTestId('course-content')).toHaveAttribute('lang', '');
  });

  it('does not infer unknown authored content language from the Spanish UI', () => {
    const view = renderContent();

    expect(screen.getByTestId('course-content')).toHaveAttribute('lang', '');

    view.rerender(
      <ContentBlock
        item={guideContent}
        mobileStyle={false}
        blockBid='guide-content'
        contentLanguage='en-US'
        onSend={onSend}
      />,
    );

    expect(screen.getByTestId('course-content')).toHaveAttribute(
      'lang',
      'en-US',
    );
  });
});

it('sends an image-only answer and restores thumbnails without raw markers in history', async () => {
  const url = '/api/storage/courses/learner-images/' + 'a'.repeat(32) + '.png';
  jest.mocked(uploadLearnerImage).mockResolvedValueOnce(url);
  const item: ChatContentItem = {
    ...guideInteraction,
    content: '?[...Your answer]',
  };
  const { container, rerender } = render(
    <ContentBlock
      learnerImagesEnabled
      item={item}
      mobileStyle={false}
      blockBid={item.element_bid}
      onSend={onSend}
    />,
  );
  const latest = () =>
    mockRendererProps.mock.calls.at(-1)![0] as {
      imageInput: ImageInputOptions;
      showImageInput: boolean;
      userInput: string;
      onSend: (content: OnSendContentParams) => void;
    };
  expect(latest().showImageInput).toBe(true);
  await act(async () => {
    await latest().imageInput.onSelect?.([
      new File(['image'], 'homework.png', { type: 'image/png' }),
    ]);
  });
  await waitFor(() => expect(latest().imageInput.images).toEqual([url]));
  act(() => latest().onSend({ inputText: '', images: [url] }));
  expect(onSend).toHaveBeenLastCalledWith(
    { inputText: `![learner-image](${url})` },
    item.element_bid,
  );
  rerender(
    <ContentBlock
      learnerImagesEnabled
      item={{
        ...item,
        readonly: true,
        user_input: JSON.stringify({ inputText: `![learner-image](${url})` }),
      }}
      mobileStyle={false}
      blockBid={item.element_bid}
      onSend={onSend}
    />,
  );
  expect(latest().showImageInput).toBe(false);
  expect(latest().imageInput.images).toEqual([url]);
  expect(latest().userInput).toBe('');
  expect(container.textContent).not.toContain('learner-image');
});

it('forwards acceptance, updates memoized observers and excludes readonly/print output', () => {
  const first = jest.fn();
  const next = jest.fn();
  const props = {
    item: guideInteraction,
    mobileStyle: false,
    blockBid: 'question',
    onSend,
  };
  const view = render(
    <ContentBlock
      {...props}
      onPlaceholderAccepted={first}
    />,
  );
  fireEvent.click(screen.getByText('accept hint'));
  expect(first).toHaveBeenCalledTimes(1);
  view.rerender(
    <ContentBlock
      {...props}
      onPlaceholderAccepted={next}
    />,
  );
  fireEvent.click(screen.getByText('accept hint'));
  expect(next).toHaveBeenCalledTimes(1);
  view.rerender(
    <ContentBlock
      {...props}
      item={{ ...guideInteraction, readonly: true }}
      onPlaceholderAccepted={next}
    />,
  );
  fireEvent.click(screen.getByText('accept hint'));
  view.rerender(
    <ContentBlock
      {...props}
      printMode
      onPlaceholderAccepted={next}
    />,
  );
  fireEvent.click(screen.getByText('accept hint'));
  expect(next).toHaveBeenCalledTimes(1);
});

it.each([
  [false, false],
  [false, true],
  [true, false],
  [true, true],
])(
  'keeps the interaction question out of reading output on mobile=%s print=%s',
  (mobileStyle, printMode) => {
    const item: ChatContentItem = {
      ...guideInteraction,
      payload: { interaction_question: 'Q?' },
    };
    render(
      <ContentBlock
        item={item}
        mobileStyle={mobileStyle}
        printMode={printMode}
        blockBid={item.element_bid}
        onSend={onSend}
      />,
    );

    expect(screen.getByTestId('course-content').textContent).toBe(
      guideInteraction.content + 'accept hint',
    );
    expect(screen.queryByText('Q?')).not.toBeInTheDocument();
  },
);

it('keeps question metadata out of reading output when it arrives later', () => {
  const item: ChatContentItem = {
    ...guideInteraction,
  };
  const props = {
    item,
    mobileStyle: false,
    blockBid: item.element_bid,
    onSend,
  };
  const view = render(<ContentBlock {...props} />);
  expect(screen.getByTestId('course-content').textContent).toBe(
    guideInteraction.content + 'accept hint',
  );

  view.rerender(
    <ContentBlock
      {...props}
      item={{ ...item, payload: { interaction_question: 'Q?' } }}
    />,
  );
  expect(screen.getByTestId('course-content').textContent).toBe(
    guideInteraction.content + 'accept hint',
  );
  expect(screen.queryByText('Q?')).not.toBeInTheDocument();
});

it('keeps the answer input action available without image uploads', () => {
  render(
    <ContentBlock
      item={{
        ...guideInteraction,
        isDictationAnchor: true,
        content: '?[...Type]',
      }}
      mobileStyle={false}
      blockBid={guideInteraction.element_bid}
      answerCourseId='course'
      answerLessonId='lesson'
      onSend={onSend}
    />,
  );
  const props = mockRendererProps.mock.calls.at(-1)![0];
  expect(props.showImageInput).toBe(false);
  expect(props.renderInputActions).toEqual(expect.any(Function));
});
