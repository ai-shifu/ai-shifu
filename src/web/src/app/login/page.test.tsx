import React from 'react';
import {
  act,
  fireEvent,
  render,
  screen,
  waitFor,
} from '@testing-library/react';
import AuthPage from './page';
import i18n from '@/i18n';
import { tracking } from '@/lib/tracking';

const replaceMock = jest.fn();
const logoutMock = jest.fn(() => Promise.resolve());
// next/navigation memoizes both hooks, so their return values keep a stable
// identity across renders. Returning a fresh object per render makes every
// effect that depends on them re-run on every render.
const mockRouter = { replace: replaceMock };
const mockSearchParams = {
  get: jest.fn(() => null),
};
const mockPasswordLogin = jest.fn(
  ({
    forceEmailIdentifier,
    supportEmailIdentifier,
  }: {
    forceEmailIdentifier?: boolean;
    supportEmailIdentifier?: boolean;
  }) => (
    <div
      data-testid='password-login'
      data-force-email-identifier={String(Boolean(forceEmailIdentifier))}
      data-support-email-identifier={String(Boolean(supportEmailIdentifier))}
    />
  ),
);
const mockEmailLogin = jest.fn(
  ({
    loginContext,
    courseId,
  }: {
    loginContext?: string;
    courseId?: string;
  }) => (
    <div
      data-testid='email-login'
      data-login-context={loginContext}
      data-course-id={courseId}
    />
  ),
);

const mockUserState = {
  userInfo: null as { language?: string } | null,
  isLoggedIn: false,
  isInitialized: true,
  logout: logoutMock,
};

jest.mock('next/navigation', () => ({
  useRouter: () => mockRouter,
  useSearchParams: () => mockSearchParams,
}));

jest.mock('next/image', () => ({
  __esModule: true,
  default: ({ alt, src }: { alt?: string; src?: string }) => (
    <img
      alt={alt || ''}
      src={src || ''}
    />
  ),
}));

jest.mock('@/store', () => ({
  useUserStore: (selector: (state: typeof mockUserState) => unknown) =>
    selector(mockUserState),
  useEnvStore: (selector: (state: typeof mockEnvState) => unknown) =>
    selector(mockEnvState),
}));

const mockEnvState = {
  logoWideUrl: '',
  loginMethodsEnabled: ['phone'],
  defaultLoginMethod: 'phone',
  runtimeConfigLoaded: true,
};

jest.mock('@/config/environment', () => ({
  environment: {
    logoWideUrl: '',
    loginMethodsEnabled: ['phone'],
    defaultLoginMethod: 'phone',
  },
}));

jest.mock('@/i18n', () => ({
  __esModule: true,
  browserLanguage: 'zh-CN',
  normalizeLanguage: (value: string | null | undefined) => value || '',
  default: {
    changeLanguage: jest.fn(() => Promise.resolve()),
    hasResourceBundle: jest.fn(() => true),
    resolvedLanguage: 'zh-CN',
    language: 'zh-CN',
    options: { defaultNS: 'common' },
  },
}));

jest.mock('react-i18next', () => ({
  useTranslation: () => ({
    t: (key: string) => key,
    ready: true,
  }),
  Trans: ({ children }: { children?: React.ReactNode }) => <>{children}</>,
}));

jest.mock('@/components/auth/PhoneLogin', () => ({
  PhoneLogin: () => <div data-testid='phone-login' />,
}));

jest.mock('@/components/auth/EmailLogin', () => ({
  EmailLogin: (props: { loginContext?: string; courseId?: string }) =>
    mockEmailLogin(props),
}));

jest.mock('@/api', () => ({ __esModule: true, default: {} }));
jest.mock('@/lib/tracking', () => ({ tracking: jest.fn() }));

jest.mock('@/components/auth/GoogleLoginButton', () => ({
  GoogleLoginButton: () => <button type='button'>google</button>,
}));

jest.mock('@/components/auth/PasswordLogin', () => ({
  PasswordLogin: (props: {
    forceEmailIdentifier?: boolean;
    supportEmailIdentifier?: boolean;
  }) => mockPasswordLogin(props),
}));

jest.mock('@/components/language-select', () => ({
  __esModule: true,
  default: ({
    analyticsSurface,
    onSetLanguage,
  }: {
    analyticsSurface: string;
    onSetLanguage: (locale: string) => void;
  }) => (
    <button
      data-testid='language-select'
      data-analytics-surface={analyticsSurface}
      aria-label='English'
      onClick={() => onSetLanguage('en-US')}
    />
  ),
}));

jest.mock('@/components/TermsCheckbox', () => ({
  TermsCheckbox: () => <label>terms</label>,
}));

jest.mock('@/components/auth/TermsConfirmDialog', () => ({
  TermsConfirmDialog: () => <div data-testid='terms-dialog' />,
}));

jest.mock('@/hooks/use-google-auth', () => ({
  useGoogleAuth: () => ({
    startGoogleLogin: jest.fn(),
  }),
}));

jest.mock('@/components/ui/Tabs', () => ({
  Tabs: ({
    children,
    value,
  }: {
    children?: React.ReactNode;
    value?: string;
  }) => (
    <div>
      {React.Children.map(children, child =>
        React.isValidElement(child)
          ? React.cloneElement(
              child as React.ReactElement<{ activeValue?: string }>,
              { activeValue: value },
            )
          : child,
      )}
    </div>
  ),
  TabsContent: ({
    children,
    value,
    activeValue,
  }: {
    children?: React.ReactNode;
    value?: string;
    activeValue?: string;
  }) => (value === activeValue ? <div>{children}</div> : null),
  TabsList: ({ children }: { children?: React.ReactNode }) => (
    <div>{children}</div>
  ),
  TabsTrigger: ({ children }: { children?: React.ReactNode }) => (
    <button type='button'>{children}</button>
  ),
}));

jest.mock('@/components/ui/Card', () => ({
  Card: ({ children }: { children?: React.ReactNode }) => <div>{children}</div>,
  CardContent: ({ children }: { children?: React.ReactNode }) => (
    <div>{children}</div>
  ),
  CardDescription: ({ children }: { children?: React.ReactNode }) => (
    <div>{children}</div>
  ),
  CardFooter: ({ children }: { children?: React.ReactNode }) => (
    <div>{children}</div>
  ),
  CardHeader: ({ children }: { children?: React.ReactNode }) => (
    <div>{children}</div>
  ),
  CardTitle: ({ children }: { children?: React.ReactNode }) => (
    <div>{children}</div>
  ),
}));

describe('AuthPage', () => {
  beforeAll(() => {
    jest.replaceProperty(window, 'location', document.location);
  });

  afterAll(() => {
    jest.restoreAllMocks();
  });

  beforeEach(() => {
    window.history.replaceState(null, '', '/login');
    i18n.language = 'zh-CN';
    i18n.resolvedLanguage = 'zh-CN';
    jest.clearAllMocks();
    mockPasswordLogin.mockClear();
    mockEmailLogin.mockClear();
    mockUserState.userInfo = null;
    mockUserState.isLoggedIn = false;
    mockUserState.isInitialized = true;
    mockEnvState.logoWideUrl = '';
    mockEnvState.loginMethodsEnabled = ['phone'];
    mockEnvState.defaultLoginMethod = 'phone';
    mockEnvState.runtimeConfigLoaded = true;
  });

  it('opens sign-in help from the question and counts each form view once', async () => {
    i18n.language = i18n.resolvedLanguage = 'en-US';
    jest.mocked(tracking).mockResolvedValue(undefined);
    render(<AuthPage />);

    const help = await screen.findByRole('link', {
      name: 'module.auth.problem',
    });
    expect(help).toHaveAttribute('href', '#feedback');
    expect(tracking).not.toHaveBeenCalled();
    fireEvent.click(help);
    const email = await screen.findByLabelText('module.auth.yourEmail');
    fireEvent.change(email, { target: { value: 'guest@example.test' } });
    expect(jest.mocked(tracking).mock.calls).toEqual([
      ['learner_login_help_open', {}],
    ]);

    fireEvent.click(
      screen.getByRole('button', { name: 'module.auth.backToLogin' }),
    );
    fireEvent.click(
      await screen.findByRole('link', { name: 'module.auth.problem' }),
    );
    await screen.findByLabelText('module.auth.yourEmail');
    expect(jest.mocked(tracking).mock.calls).toEqual([
      ['learner_login_help_open', {}],
      ['learner_login_help_open', {}],
    ]);
  });

  it.each(['throws', 'rejects'])(
    'opens a direct feedback link when analytics %s',
    async failure => {
      window.history.replaceState(null, '', '/login#feedback');
      jest.mocked(tracking).mockImplementationOnce(() => {
        const error = new Error('analytics unavailable');
        if (failure === 'throws') throw error;
        return Promise.reject(error);
      });
      render(<AuthPage />);

      expect(
        await screen.findByLabelText('module.auth.yourEmail'),
      ).toBeVisible();
      expect(jest.mocked(tracking).mock.calls).toEqual([
        ['learner_login_help_open', {}],
      ]);
    },
  );

  it('preserves an authenticated session when hydrating a direct help link until the visitor chooses login', async () => {
    const { renderToString }: typeof import('react-dom/server') =
      jest.requireActual('react-dom/server.node');
    window.history.replaceState(null, '', '/login?redirect=%2Fadmin#feedback');
    mockUserState.isLoggedIn = true;
    const container = document.createElement('div');
    document.body.appendChild(container);
    container.innerHTML = renderToString(<AuthPage />);
    render(<AuthPage />, { container, hydrate: true });

    await screen.findByLabelText('module.auth.yourEmail');
    expect(logoutMock).not.toHaveBeenCalled();
    fireEvent.click(
      screen.getByRole('button', { name: 'module.auth.backToLogin' }),
    );
    await screen.findByTestId('phone-login');
    expect(window.location.search).toBe('?redirect=%2Fadmin');
    expect(logoutMock).toHaveBeenCalledTimes(1);
    expect(logoutMock).toHaveBeenCalledWith(false);
  });

  it('returns from footer help to its existing login entry even after a reload', async () => {
    window.history.replaceState(null, '', '/previous-page');
    window.history.pushState(null, '', '/login?redirect=%2Fadmin');
    const { unmount } = render(<AuthPage />);
    fireEvent.click(
      await screen.findByRole('link', { name: 'module.auth.submitFeedback' }),
    );
    await screen.findByLabelText('module.auth.yourEmail');
    unmount();
    render(<AuthPage />);
    fireEvent.click(
      await screen.findByRole('button', { name: 'module.auth.backToLogin' }),
    );
    await screen.findByTestId('phone-login');
    expect(
      window.location.pathname + window.location.search + window.location.hash,
    ).toBe('/login?redirect=%2Fadmin');
    window.history.back();
    await waitFor(() =>
      expect(window.location.pathname).toBe('/previous-page'),
    );
  });

  it('counts a help visit only once while switching languages', async () => {
    window.history.replaceState(null, '', '/login#feedback');
    render(<AuthPage />);
    await screen.findByLabelText('module.auth.yourEmail');
    let finishTranslation!: () => void;
    jest.mocked(i18n.changeLanguage).mockImplementationOnce(
      () =>
        new Promise(resolve => {
          finishTranslation = () => {
            i18n.language = i18n.resolvedLanguage = 'en-US';
            resolve(i18n.t);
          };
        }),
    );
    fireEvent.click(screen.getByRole('button', { name: 'English' }));
    expect(i18n.changeLanguage).toHaveBeenCalledWith('en-US');
    await act(async () => finishTranslation());
    expect(await screen.findByLabelText('module.auth.yourEmail')).toBeVisible();
    expect(jest.mocked(tracking).mock.calls).toEqual([
      ['learner_login_help_open', {}],
    ]);
  });

  it('retains a stored Urdu interface language when no account preference exists', async () => {
    i18n.language = 'ur-PK';
    i18n.resolvedLanguage = 'ur-PK';
    render(<AuthPage />);
    await screen.findByTestId('language-select');
    expect(i18n.changeLanguage).toHaveBeenCalledWith('ur-PK');
  });

  it('switches an authenticated browser session to a guest session on the login page', async () => {
    mockUserState.isLoggedIn = true;

    render(<AuthPage />);

    await waitFor(() => {
      expect(logoutMock).toHaveBeenCalledWith(false);
    });
  });

  it('does not reset an already-guest login page session', async () => {
    render(<AuthPage />);

    const languageSelect = await screen.findByTestId('language-select');
    expect(logoutMock).not.toHaveBeenCalled();
    expect(languageSelect).toHaveAttribute('data-analytics-surface', 'login');
  });

  it('does not reset the session created by a successful login on the login page', async () => {
    const { rerender } = render(<AuthPage />);

    await waitFor(() => {
      expect(logoutMock).not.toHaveBeenCalled();
    });

    mockUserState.isLoggedIn = true;
    rerender(<AuthPage />);

    await new Promise(resolve => setTimeout(resolve, 0));

    expect(logoutMock).not.toHaveBeenCalled();
  });

  it('waits for runtime config before rendering the configured login form', async () => {
    mockEnvState.runtimeConfigLoaded = false;
    mockEnvState.loginMethodsEnabled = ['password'];
    mockEnvState.defaultLoginMethod = 'password';

    const { rerender } = render(<AuthPage />);

    await waitFor(() => {
      expect(screen.queryByTestId('phone-login')).not.toBeInTheDocument();
      expect(screen.queryByTestId('password-login')).not.toBeInTheDocument();
    });

    mockEnvState.runtimeConfigLoaded = true;
    rerender(<AuthPage />);

    await waitFor(() => {
      expect(screen.getByTestId('password-login')).toBeInTheDocument();
    });
    expect(screen.queryByTestId('phone-login')).not.toBeInTheDocument();
  });

  it('renders password login when password is the only enabled method', async () => {
    mockEnvState.loginMethodsEnabled = ['password'];
    mockEnvState.defaultLoginMethod = 'password';

    render(<AuthPage />);

    await waitFor(() => {
      expect(screen.getByTestId('password-login')).toBeInTheDocument();
    });
    expect(screen.getByTestId('password-login')).toHaveAttribute(
      'data-force-email-identifier',
      'false',
    );
    expect(screen.getByTestId('password-login')).toHaveAttribute(
      'data-support-email-identifier',
      'false',
    );
  });

  it('uses password as the default when multiple methods are enabled', async () => {
    mockEnvState.loginMethodsEnabled = ['phone', 'password'];
    mockEnvState.defaultLoginMethod = 'password';

    render(<AuthPage />);

    await waitFor(() => {
      expect(screen.getByTestId('password-login')).toBeInTheDocument();
    });
    expect(screen.queryByTestId('phone-login')).not.toBeInTheDocument();
  });

  it('passes the current login context into email verification login', async () => {
    mockEnvState.loginMethodsEnabled = ['email'];
    mockEnvState.defaultLoginMethod = 'email';

    render(<AuthPage />);

    await waitFor(() => {
      expect(screen.getByTestId('email-login')).toBeInTheDocument();
    });
    expect(mockEmailLogin).toHaveBeenCalledWith(
      expect.objectContaining({
        loginContext: 'admin',
        courseId: undefined,
        referralMetadata: {},
      }),
    );
  });

  it('uses email-only password login when Google and password are enabled without phone', async () => {
    mockEnvState.loginMethodsEnabled = ['google', 'password'];
    mockEnvState.defaultLoginMethod = 'password';

    render(<AuthPage />);

    await waitFor(() => {
      expect(screen.getByTestId('password-login')).toBeInTheDocument();
    });
    expect(screen.getByTestId('password-login')).toHaveAttribute(
      'data-force-email-identifier',
      'true',
    );
    expect(screen.getByTestId('password-login')).toHaveAttribute(
      'data-support-email-identifier',
      'true',
    );
  });
});
