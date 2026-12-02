import { act, fireEvent, render, screen } from '@testing-library/react';
import AuthPage from './page';
import i18n from '@/i18n';

const replaceMock = jest.fn();
const logoutMock = jest.fn(() => Promise.resolve());
const mockRouter = { replace: replaceMock };
const mockSearchParams = {
  get: jest.fn(() => null),
};

const mockUserState = {
  userInfo: null as { language?: string } | null,
  isLoggedIn: false,
  isInitialized: true,
  logout: logoutMock,
};

const mockEnvState = {
  logoWideUrl: '',
  loginMethodsEnabled: ['phone'],
  defaultLoginMethod: 'phone',
  runtimeConfigLoaded: true,
};

type PendingLanguageChange = {
  language: string;
  finish: () => void;
};

const pendingLanguageChanges: PendingLanguageChange[] = [];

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
    changeLanguage: jest.fn(),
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
    i18n: { language: 'zh-CN' },
  }),
  Trans: ({ children }: { children?: React.ReactNode }) => <>{children}</>,
}));

jest.mock('@/lib/i18n-locales', () => ({
  localeEntries: [
    ['zh-CN', { label: 'Chinese' }],
    ['en-US', { label: 'English' }],
  ],
  localeCodes: ['zh-CN', 'en-US'],
}));

jest.mock('@/hooks/use-tracking', () => ({
  useTracking: () => ({
    trackEvent: jest.fn(() => Promise.resolve()),
  }),
}));

jest.mock('@/components/ui/Select', () => ({
  Select: ({
    children,
    value,
    onValueChange,
  }: {
    children: React.ReactNode;
    value: string;
    onValueChange: (value: string) => void;
  }) => (
    <select
      aria-label='Language'
      value={value}
      onChange={event => onValueChange(event.target.value)}
    >
      {children}
    </select>
  ),
  SelectContent: ({ children }: { children: React.ReactNode }) => children,
  SelectItem: ({
    children,
    value,
  }: {
    children: React.ReactNode;
    value: string;
  }) => <option value={value}>{children}</option>,
  SelectTrigger: () => null,
  SelectValue: () => null,
}));

jest.mock('@/components/auth/PhoneLogin', () => ({
  PhoneLogin: () => (
    <div data-testid='phone-login'>
      <input aria-label='Phone number' />
    </div>
  ),
}));

jest.mock('@/components/auth/EmailLogin', () => ({
  EmailLogin: () => <div data-testid='email-login' />,
}));

jest.mock('@/components/auth/FeedbackForm', () => ({
  FeedbackForm: () => <div data-testid='feedback-form' />,
}));

jest.mock('@/components/auth/GoogleLoginButton', () => ({
  GoogleLoginButton: () => <button type='button'>google</button>,
}));

jest.mock('@/components/auth/PasswordLogin', () => ({
  PasswordLogin: () => <div data-testid='password-login' />,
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

// Uses the real LanguageSelect. It starts changeLanguage, then the page
// handler starts a second call before either one settles.
describe('AuthPage language selector', () => {
  beforeEach(() => {
    pendingLanguageChanges.length = 0;
    i18n.language = 'zh-CN';
    i18n.resolvedLanguage = 'zh-CN';
    jest.clearAllMocks();
    mockUserState.userInfo = null;
    mockUserState.isLoggedIn = false;
    mockUserState.isInitialized = true;
    jest.mocked(i18n.changeLanguage).mockImplementation(async language => {
      if (language) {
        i18n.language = language;
        i18n.resolvedLanguage = language;
      }
      return i18n.t;
    });
  });

  it('preserves typed input while the selector and the page change language together', async () => {
    render(<AuthPage />);

    const phoneInput = await screen.findByRole('textbox', {
      name: 'Phone number',
    });
    fireEvent.change(phoneInput, { target: { value: '1380013' } });

    jest.mocked(i18n.changeLanguage).mockImplementation(language => {
      const requestedLanguage = String(language || '');
      return new Promise(resolve => {
        pendingLanguageChanges.push({
          language: requestedLanguage,
          finish: () => {
            if (requestedLanguage) {
              i18n.language = requestedLanguage;
              i18n.resolvedLanguage = requestedLanguage;
            }
            resolve(i18n.t);
          },
        });
      });
    });

    fireEvent.change(screen.getByRole('combobox', { name: 'Language' }), {
      target: { value: 'en-US' },
    });

    expect(pendingLanguageChanges.map(change => change.language)).toEqual([
      'en-US',
      'en-US',
    ]);
    expect(screen.getByTestId('login-page')).toBeInTheDocument();
    expect(screen.getByRole('textbox', { name: 'Phone number' })).toBe(
      phoneInput,
    );
    expect(phoneInput).toHaveValue('1380013');

    const [selectorChange, pageChange] = pendingLanguageChanges;

    await act(async () => {
      pageChange.finish();
    });

    expect(screen.getByRole('combobox', { name: 'Language' })).toHaveValue(
      'en-US',
    );
    expect(screen.getByRole('textbox', { name: 'Phone number' })).toBe(
      phoneInput,
    );
    expect(phoneInput).toHaveValue('1380013');

    await act(async () => {
      selectorChange.finish();
    });

    expect(screen.getByRole('combobox', { name: 'Language' })).toHaveValue(
      'en-US',
    );
    expect(screen.getByRole('textbox', { name: 'Phone number' })).toBe(
      phoneInput,
    );
    expect(phoneInput).toHaveValue('1380013');
    expect(jest.mocked(i18n.changeLanguage).mock.calls).toEqual([
      ['zh-CN'],
      ['en-US'],
      ['en-US'],
    ]);
  });
});
