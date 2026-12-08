import { useRef } from 'react';
import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
} from '@testing-library/react';
import { registerTmp } from '@/api/user';
import { handleBusinessCode } from '@/lib/request';
import { tokenTool } from '@/lib/shifu/token-storage';
import { useLessonRunContentStore } from '@/store/use-lesson-run-content-store';
import { useUserStore } from '@/store/use-user-store';
import ClassroomSessionBoundary from './ClassroomSessionBoundary';
import { useLessonPdfPrint } from './[[...id]]/components/chat/use-lesson-pdf-print';

jest.mock('@/api/user', () => ({ registerTmp: jest.fn() }));
jest.mock('@/i18n', () => ({ changeLanguage: jest.fn() }));
jest.mock('@/store', () => jest.requireActual('@/store/use-user-store'));

const transcript = 'Previous learner answer';
const printLabel = 'Print';
const classroom = (
  <ClassroomSessionBoundary>{transcript}</ClassroomSessionBoundary>
);
// Simulate another tab writing through the same localStorage backing store.
const setExternalToken = (token: string) =>
  localStorage.setItem('token', JSON.stringify(token));
const dispatchStorage = (key: string | null, storageArea = localStorage) =>
  fireEvent(window, new StorageEvent('storage', { key, storageArea }));

describe('classroom session changes', () => {
  const reload = jest.mocked(window.location.reload);
  beforeEach(() => {
    tokenTool.set({ token: 'first-session', faked: false });
    useLessonRunContentStore.getState().replaceItems('lesson', []);
    reload.mockReset();
  });
  afterEach(() => {
    cleanup();
    tokenTool.remove();
    jest.useRealTimers();
    jest.restoreAllMocks();
  });

  it('unmounts a prepared transcript, cancels pending PDF work, and clears the cache before reloading', async () => {
    jest.useFakeTimers();
    const print = jest.spyOn(window, 'print').mockImplementation(() => {});
    const originalTitle = document.title;
    const onPrintError = jest.fn();
    let preparation: Promise<void> | undefined;
    function PrintableLesson() {
      const printRootRef = useRef<HTMLDivElement>(null);
      const { printLessonPdf } = useLessonPdfPrint({
        printRootRef,
        courseName: 'Course',
        lessonTitle: 'Lesson',
        lessonId: 'lesson',
        onError: onPrintError,
      });
      return (
        <div ref={printRootRef}>
          {transcript}
          <div className='content-render-mermaid' />
          <button
            onClick={() => {
              preparation = printLessonPdf();
            }}
          >
            {printLabel}
          </button>
        </div>
      );
    }
    render(
      <ClassroomSessionBoundary>
        <PrintableLesson />
      </ClassroomSessionBoundary>,
    );
    reload.mockImplementationOnce(() => {
      expect(screen.queryByText(transcript)).toBeNull();
      expect(document.documentElement).not.toHaveClass('lesson-pdf-print');
      expect(document.title).toBe(originalTitle);
      expect(useLessonRunContentStore.getState().entries).toEqual({});
    });
    fireEvent.click(screen.getByRole('button', { name: printLabel }));
    await act(async () => {
      await jest.advanceTimersByTimeAsync(40);
    });
    expect(document.documentElement).toHaveClass('lesson-pdf-print');
    setExternalToken('second-session');
    dispatchStorage('token');
    dispatchStorage('token');
    fireEvent.focus(window);
    await act(async () => {
      await preparation;
    });
    expect(reload).toHaveBeenCalledTimes(1);
    expect(print).not.toHaveBeenCalled();
    expect(onPrintError).not.toHaveBeenCalled();
  });

  it('invalidates a cleared credential when returning to a cached page', () => {
    render(classroom);
    localStorage.removeItem('token');
    fireEvent(window, new PageTransitionEvent('pageshow', { persisted: true }));
    expect(screen.queryByText(transcript)).toBeNull();
    expect(reload).toHaveBeenCalledTimes(1);
  });

  it('revokes a transcript rendered before the first local guest credential', () => {
    tokenTool.remove();
    render(classroom);
    setExternalToken('other-tab');
    dispatchStorage('token');
    expect(screen.queryByText(transcript)).toBeNull();
    expect(reload).toHaveBeenCalledTimes(1);
  });

  it('checks the credential before native printing even without a storage event', () => {
    render(classroom);
    setExternalToken('other-tab');
    fireEvent(window, new Event('beforeprint'));
    expect(screen.queryByText(transcript)).toBeNull();
    expect(reload).toHaveBeenCalledTimes(1);
  });

  it('does not let a same-tab write conceal a pending cross-tab change', () => {
    render(classroom);
    setExternalToken('other-tab');
    act(() => tokenTool.set({ token: 'same-tab-login', faked: false }));
    expect(screen.queryByText(transcript)).toBeNull();
    expect(reload).toHaveBeenCalledTimes(1);
  });

  it.each(['removal', 'replacement'])(
    'revokes a registered classroom on same-tab credential %s',
    change => {
      render(classroom);
      act(() => {
        if (change === 'removal') {
          tokenTool.remove();
        } else {
          tokenTool.set({ token: 'new-account', faked: false });
        }
      });
      expect(screen.queryByText(transcript)).toBeNull();
      expect(useLessonRunContentStore.getState().entries).toEqual({});
      expect(reload).toHaveBeenCalledTimes(1);
    },
  );

  it('hides the transcript while session expiry is waiting to send the learner to sign-in', async () => {
    const originalLocation = { ...window.location };
    window.location.pathname = '/c/course/lesson';
    window.location.search = '?mode=read';
    window.location.href = '/c/course/lesson?mode=read';
    useUserStore.setState({ isInitialized: true, isLoggedIn: true });
    let finishGuestRegistration!: (
      value: Awaited<ReturnType<typeof registerTmp>>,
    ) => void;
    jest.mocked(registerTmp).mockReturnValueOnce(
      new Promise(resolve => {
        finishGuestRegistration = resolve;
      }),
    );
    render(classroom);

    try {
      let recovery!: Promise<unknown>;
      act(() => {
        recovery = handleBusinessCode({ code: 1001 }, 'first-session').catch(
          error => error,
        );
      });

      try {
        expect(registerTmp).toHaveBeenCalledTimes(1);
        expect(screen.queryByText(transcript)).toBeNull();
        expect(useLessonRunContentStore.getState().entries).toEqual({});
        expect(reload).not.toHaveBeenCalled();
        expect(window.location.href).toBe('/c/course/lesson?mode=read');
      } finally {
        await act(async () => {
          finishGuestRegistration({
            token: 'guest-session',
            userInfo: undefined,
          });
          await recovery;
        });
      }

      expect(window.location.href).toBe(
        '/login?redirect=%2Fc%2Fcourse%2Flesson%3Fmode%3Dread',
      );
      expect(reload).not.toHaveBeenCalled();
    } finally {
      Object.assign(window.location, originalLocation);
    }
  });

  it('keeps the lesson cache across child lesson changes', () => {
    const { rerender } = render(classroom);
    rerender(
      <ClassroomSessionBoundary>
        <div key='next-lesson' />
      </ClassroomSessionBoundary>,
    );
    expect(useLessonRunContentStore.getState().entries).toHaveProperty(
      'lesson',
    );
    expect(reload).not.toHaveBeenCalled();
  });

  it('drops cached lesson data when leaving the classroom route', () => {
    const { unmount } = render(classroom);
    expect(useLessonRunContentStore.getState().entries).toHaveProperty(
      'lesson',
    );
    unmount();
    expect(useLessonRunContentStore.getState().entries).toEqual({});
    expect(reload).not.toHaveBeenCalled();
  });

  it('ignores unchanged credentials and unrelated storage updates', () => {
    render(classroom);
    dispatchStorage('token');
    fireEvent.focus(window);
    fireEvent(window, new Event('beforeprint'));
    localStorage.removeItem('token');
    dispatchStorage('learning-mode');
    dispatchStorage('token', sessionStorage);
    expect(screen.getByText(transcript)).toBeInTheDocument();
    expect(reload).not.toHaveBeenCalled();
    dispatchStorage(null);
    expect(screen.queryByText(transcript)).toBeNull();
    expect(reload).toHaveBeenCalledTimes(1);
  });

  it('preserves same-tab guest bootstrap and login, then revokes on visibility restore after another tab changes session', () => {
    tokenTool.remove();
    render(classroom);
    tokenTool.set({ token: 'first-guest', faked: true });
    tokenTool.set({ token: 'same-tab-login', faked: false });
    fireEvent.focus(window);
    expect(reload).not.toHaveBeenCalled();
    setExternalToken('other-tab');
    fireEvent(document, new Event('visibilitychange'));
    expect(screen.queryByText(transcript)).toBeNull();
    expect(reload).toHaveBeenCalledTimes(1);
  });
});
