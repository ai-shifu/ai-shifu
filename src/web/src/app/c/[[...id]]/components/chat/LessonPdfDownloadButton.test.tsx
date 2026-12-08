import { useEffect } from 'react';
import { act, fireEvent, render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import LessonPdfDownloadButton, {
  useLessonPdfDownloadAction,
  type LessonPdfDownloadAction,
} from './LessonPdfDownloadButton';

const mockTrackEvent = jest.fn();

jest.mock('react-i18next', () => ({
  useTranslation: () => ({
    t: (key: string) => key,
  }),
}));

jest.mock('@/hooks/use-tracking', () => ({
  useTracking: () => ({
    trackEvent: (...args: unknown[]) => mockTrackEvent(...args),
  }),
}));

const CompactHeaderPdf = ({
  lessonId = 'lesson-1',
  action,
}: {
  lessonId?: string;
  action: LessonPdfDownloadAction | null;
}) => {
  const { lessonPdfButton, onLessonPdfActionChange } =
    useLessonPdfDownloadAction(lessonId);
  useEffect(() => {
    onLessonPdfActionChange(action);
  }, [action, onLessonPdfActionChange]);
  return lessonPdfButton;
};

describe('LessonPdfDownloadButton', () => {
  it('keeps the action visible while lesson content is still generating', async () => {
    const onDownload = jest.fn();
    const user = userEvent.setup();
    render(
      <LessonPdfDownloadButton
        isContentReady={false}
        isFollowUpStreaming={false}
        isPreparing={false}
        onDownload={onDownload}
      />,
    );

    const button = screen.getByRole('button', {
      name: 'module.chat.lessonPdfDownload',
    });
    expect(button).toHaveAttribute('aria-disabled', 'true');
    fireEvent.click(button);
    expect(onDownload).not.toHaveBeenCalled();

    await act(async () => {
      await user.hover(button);
    });
    expect(
      await screen.findAllByText('module.chat.lessonPdfContentInProgress'),
    ).not.toHaveLength(0);
  });

  it('keeps the unavailable action focusable and explains why it is disabled', async () => {
    const onDownload = jest.fn();
    const user = userEvent.setup();
    render(
      <LessonPdfDownloadButton
        isContentReady={true}
        isFollowUpStreaming={true}
        isPreparing={false}
        onDownload={onDownload}
      />,
    );

    const button = screen.getByRole('button', {
      name: 'module.chat.lessonPdfDownload',
    });
    expect(button).toHaveAttribute('aria-disabled', 'true');
    expect(button).not.toHaveTextContent('module.chat.lessonPdfDownload');
    expect(button.querySelector('svg')).toBeInTheDocument();
    fireEvent.click(button);
    expect(onDownload).not.toHaveBeenCalled();

    await act(async () => {
      await user.tab();
    });
    expect(button).toHaveFocus();
    expect(
      await screen.findAllByText('module.chat.lessonPdfFollowUpInProgress'),
    ).not.toHaveLength(0);
  });

  it('starts PDF preparation from the icon-only titlebar action', async () => {
    const onDownload = jest.fn();
    const user = userEvent.setup();
    render(
      <LessonPdfDownloadButton
        isContentReady={true}
        isFollowUpStreaming={false}
        isPreparing={false}
        onDownload={onDownload}
      />,
    );

    const button = screen.getByRole('button', {
      name: 'module.chat.lessonPdfDownload',
    });
    fireEvent.click(button);

    expect(onDownload).toHaveBeenCalledTimes(1);
    expect(button).not.toHaveTextContent('module.chat.lessonPdfDownload');
    await act(async () => {
      await user.hover(button);
    });
    expect(
      await screen.findAllByText('module.chat.lessonPdfPrintHint'),
    ).not.toHaveLength(0);
  });

  it('announces the preparing state and prevents duplicate downloads', () => {
    render(
      <LessonPdfDownloadButton
        isContentReady={true}
        isFollowUpStreaming={false}
        isPreparing={true}
        onDownload={jest.fn()}
      />,
    );

    const button = screen.getByRole('button', {
      name: 'module.chat.lessonPdfPreparing',
    });
    expect(button).toHaveAttribute('aria-disabled', 'true');
    expect(button).toHaveAttribute('aria-busy', 'true');
  });
});

describe('compact header lesson PDF action', () => {
  const printLessonPdf = jest.fn();
  const readyAction: LessonPdfDownloadAction = {
    lessonId: 'lesson-1',
    isFollowUpStreaming: false,
    isPreparing: false,
    onDownload: printLessonPdf,
  };

  beforeEach(() => {
    printLessonPdf.mockReset();
    mockTrackEvent.mockReset();
  });

  it('records an accepted PDF download and still prints the lesson', () => {
    render(<CompactHeaderPdf action={readyAction} />);

    const button = screen.getByRole('button', {
      name: 'module.chat.lessonPdfDownload',
    });
    fireEvent.click(button);
    fireEvent.click(button);

    expect(printLessonPdf).toHaveBeenCalledTimes(2);
    expect(mockTrackEvent.mock.calls).toEqual([
      ['learner_lesson_pdf_download', {}],
      ['learner_lesson_pdf_download', {}],
    ]);
    for (const [, payload] of mockTrackEvent.mock.calls) {
      expect(payload).toEqual({});
      expect(payload).not.toHaveProperty('lessonId');
      expect(payload).not.toHaveProperty('lesson_id');
      expect(payload).not.toHaveProperty('title');
      expect(payload).not.toHaveProperty('url');
      expect(payload).not.toHaveProperty('error');
    }
  });

  it.each([
    {
      state: 'still generating',
      lessonId: 'lesson-1',
      action: null,
      name: 'module.chat.lessonPdfDownload',
    },
    {
      state: 'waiting for follow-up',
      lessonId: 'lesson-1',
      action: { ...readyAction, isFollowUpStreaming: true },
      name: 'module.chat.lessonPdfDownload',
    },
    {
      state: 'already preparing',
      lessonId: 'lesson-1',
      action: { ...readyAction, isPreparing: true },
      name: 'module.chat.lessonPdfPreparing',
    },
    {
      state: 'for another lesson',
      lessonId: 'lesson-2',
      action: readyAction,
      name: 'module.chat.lessonPdfDownload',
    },
  ])(
    'does not record or print while the action is $state',
    ({ lessonId, action, name }) => {
      render(
        <CompactHeaderPdf
          lessonId={lessonId}
          action={action}
        />,
      );

      const button = screen.getByRole('button', { name });
      expect(button).toHaveAttribute('aria-disabled', 'true');
      fireEvent.click(button);

      expect(printLessonPdf).not.toHaveBeenCalled();
      expect(mockTrackEvent).not.toHaveBeenCalled();
    },
  );

  it('still prints when PDF analytics throws or rejects', () => {
    const view = render(<CompactHeaderPdf action={readyAction} />);
    const button = screen.getByRole('button', {
      name: 'module.chat.lessonPdfDownload',
    });

    mockTrackEvent.mockImplementationOnce(() => {
      throw new Error('Analytics unavailable');
    });
    fireEvent.click(button);

    mockTrackEvent.mockRejectedValueOnce(new Error('Analytics unavailable'));
    fireEvent.click(button);

    expect(printLessonPdf).toHaveBeenCalledTimes(2);
    view.unmount();
  });
});
