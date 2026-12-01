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
  PhoneLogin: () => (
    <div data-testid='phone-login'>
      <input aria-label='Phone number' />
    </div>
  ),
}));

jest.mock('@/components/auth/EmailLogin', () => ({
  EmailLogin: (props: { loginContext?: string; courseId?: string }) =>
    mockEmailLogin(props),
}));

jest.mock('@/components/auth/FeedbackForm', () => ({
  FeedbackForm: () => <div data-testid='feedback-form' />,
}));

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
    language,
    onSetLanguage,
  }: {
    analyticsSurface: string;
    language: string;
    onSetLanguage: (language: string) => void;
  }) => (
    <select
      aria-label='Language'
      data-testid='language-select'
      data-analytics-surface={analyticsSurface}
      value={language}
      onChange={event => onSetLanguage(event.target.value)}
    >
      {['zh-CN', 'en-US', 'ur-PK'].map(locale => (
        <option
          key={locale}
          value={locale}
        >
          {locale}
        </option>
      ))}
    </select>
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
  beforeEach(() => {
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

  it.each([
    ['en-US', 'module.auth.problem'],
    ['zh-CN', 'module.auth.submitFeedback'],
  ])(
    'shows the sign-in copy and opens feedback in %s',
    async (locale, label) => {
      i18n.language = i18n.resolvedLanguage = locale;
      mockEnvState.loginMethodsEnabled = ['phone', 'password'];
      render(<AuthPage />);

      const feedback = await screen.findByRole('button', { name: label });
      expect(screen.queryByText('module.auth.title')).not.toBeInTheDocument();
      expect(document.title).toBe('module.auth.title');
      expect(feedback).toHaveClass('underline');
      expect(
        screen.getByRole('button', { name: 'module.auth.phoneTab' }),
      ).toBeVisible();
      if (locale === 'zh-CN') {
        expect(screen.getByText('module.auth.problem')).toBeVisible();
      } else {
        expect(
          screen.queryByText('module.auth.submitFeedback'),
        ).not.toBeInTheDocument();
      }

      fireEvent.click(feedback);
      expect(screen.getByTestId('feedback-form')).toBeVisible();
      fireEvent.click(
        screen.getByRole('button', { name: 'module.auth.backToLogin' }),
      );
      expect(screen.getByTestId('phone-login')).toBeVisible();
    },
  );

  it('retains a stored Urdu interface language when no account preference exists', async () => {
    i18n.language = 'ur-PK';
    i18n.resolvedLanguage = 'ur-PK';
    render(<AuthPage />);
    await screen.findByTestId('language-select');
    expect(i18n.changeLanguage).toHaveBeenCalledWith('ur-PK');
  });

  it('preserves typed input while a new login language loads and after it is applied', async () => {
    render(<AuthPage />);

    const phoneInput = await screen.findByRole('textbox', {
      name: 'Phone number',
    });
    fireEvent.change(phoneInput, { target: { value: '1380013' } });

    let finishLanguageChange!: () => void;
    const pendingLanguageChange = new Promise<void>(resolve => {
      finishLanguageChange = resolve;
    });
    jest.mocked(i18n.changeLanguage).mockImplementationOnce(async () => {
      await pendingLanguageChange;
      i18n.language = 'en-US';
      i18n.resolvedLanguage = 'en-US';
      return i18n.t;
    });

    const languageSelect = screen.getByRole('combobox', { name: 'Language' });
    fireEvent.change(languageSelect, { target: { value: 'en-US' } });

    expect(i18n.changeLanguage).toHaveBeenCalledWith('en-US');
    expect(phoneInput).toBeInTheDocument();
    expect(phoneInput).toHaveValue('1380013');

    await act(async () => {
      finishLanguageChange();
    });

    expect(languageSelect).toHaveValue('en-US');
    expect(phoneInput).toBeInTheDocument();
    expect(phoneInput).toHaveValue('1380013');
  });

  it('preserves typed login input after a visit to the feedback form', async () => {
    render(<AuthPage />);

    const phoneInput = await screen.findByRole('textbox', {
      name: 'Phone number',
    });
    fireEvent.change(phoneInput, { target: { value: '1380013' } });

    fireEvent.click(
      screen.getByRole('button', { name: 'module.auth.submitFeedback' }),
    );

    expect(screen.getByTestId('feedback-form')).toBeVisible();
    expect(screen.queryByRole('textbox', { name: 'Phone number' })).toBeNull();

    fireEvent.click(
      screen.getByRole('button', { name: 'module.auth.backToLogin' }),
    );

    expect(screen.getByRole('textbox', { name: 'Phone number' })).toHaveValue(
      '1380013',
    );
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
    expect(screen.queryByText('module.auth.login')).not.toBeInTheDocument();
    expect(document.title).toBe('module.auth.login');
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
    expect(screen.queryByText('module.auth.login')).not.toBeInTheDocument();
    expect(document.title).toBe('module.auth.title');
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
