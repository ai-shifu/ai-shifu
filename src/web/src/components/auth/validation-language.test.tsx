import {
  act,
  fireEvent,
  render,
  screen,
  waitFor,
} from '@testing-library/react';
import i18n from '@/i18n';
import apiService from '@/api';
import { I18nextProvider } from 'react-i18next';
import english from '../../../../i18n/en-US/modules/auth.json';
import englishUser from '../../../../i18n/en-US/modules/backend/user.json';
import frenchUser from '../../../../i18n/fr-FR/modules/backend/user.json';
import french from '../../../../i18n/fr-FR/modules/auth.json';
import { EmailLogin } from './EmailLogin';
import { FeedbackForm } from './FeedbackForm';
import { PasswordLogin } from './PasswordLogin';
import { PhoneLogin } from './PhoneLogin';

jest.unmock('i18next');
jest.mock('@/i18n', () => ({
  __esModule: true,
  default: jest.requireActual('i18next').createInstance(),
  normalizeLanguage: (language: string) => language,
}));
jest.mock('@/hooks/use-tracking', () => ({
  useTracking: () => ({ trackEvent: jest.fn() }),
}));
jest.mock('@/store', () => {
  const state = {
    login: jest.fn(),
    logout: jest.fn(),
    getToken: jest.fn(() => ''),
  };
  const useUserStore = Object.assign(
    (selector?: (value: typeof state) => unknown) =>
      selector ? selector(state) : state,
    { getState: () => state },
  );
  return {
    useUserStore,
    useEnvStore: () => ({}),
  };
});
jest.mock('@/api', () => ({
  __esModule: true,
  default: {
    verifyCaptcha: jest.fn(),
    getCaptcha: jest
      .fn()
      .mockResolvedValue({ captcha_id: 'test-id', image: '' }),
    sendEmailCode: jest.fn().mockResolvedValue({ code: 0 }),
    emailLogin: jest.fn(),
  },
}));

beforeAll(async () => {
  await i18n.init({
    lng: 'en-US',
    resources: {
      'en-US': {
        translation: {
          module: { auth: english },
          server: { user: englishUser.__flat__ },
        },
      },
      'fr-FR': {
        translation: {
          module: { auth: french },
          server: { user: frenchUser.__flat__ },
        },
      },
    },
  });
});

beforeEach(async () => {
  await i18n.changeLanguage('en-US');
});

it.each([
  {
    name: 'email sign-in',
    form: <EmailLogin onLoginSuccess={jest.fn()} />,
    label: english.email,
    value: 'learner@',
    error: 'emailError',
  },
  {
    name: 'phone sign-in',
    form: <PhoneLogin onLoginSuccess={jest.fn()} />,
    label: english.phone,
    value: '123',
    error: 'phoneError',
  },
  {
    name: 'password sign-in',
    form: (
      <PasswordLogin
        onLoginSuccess={jest.fn()}
        forceEmailIdentifier
      />
    ),
    label: english.identifierEmailOrUsername,
    value: 'learner@',
    error: 'identifierEmailOrUsernameError',
  },
  {
    name: 'feedback email',
    form: <FeedbackForm onComplete={jest.fn()} />,
    label: english.yourEmail,
    value: 'learner@',
    error: 'emailError',
  },
  {
    name: 'feedback content',
    form: <FeedbackForm onComplete={jest.fn()} />,
    label: english.feedbackContent,
    value: 'short',
    error: 'contentError',
  },
] as const)(
  'updates the visible $name error when the language changes',
  async ({ form, label, value, error }) => {
    render(<I18nextProvider i18n={i18n}>{form}</I18nextProvider>);
    const field = screen.getByLabelText(label);
    fireEvent.change(field, { target: { value } });
    expect(screen.getByText(english[error])).toBeInTheDocument();

    await act(async () => {
      await i18n.changeLanguage('fr-FR');
    });

    expect(screen.getByText(french[error])).toBeInTheDocument();
    expect(screen.queryByText(english[error])).not.toBeInTheDocument();
    expect(field).toBeInTheDocument();
    expect(field).toHaveValue(value);
  },
);

it('replaces a captcha response in the old language with localized validation', async () => {
  const message = englishUser.__flat__.checkCodeError;
  jest
    .mocked(apiService.verifyCaptcha)
    .mockRejectedValueOnce(Object.assign(new Error(message), { code: 1009 }));
  render(
    <I18nextProvider i18n={i18n}>
      <PhoneLogin onLoginSuccess={jest.fn()} />
    </I18nextProvider>,
  );

  fireEvent.change(screen.getByLabelText(english.phone), {
    target: { value: '13800138000' },
  });
  const captcha = screen.getByLabelText(english.captchaPrompt);
  await waitFor(() => expect(captcha).toBeEnabled());
  fireEvent.change(captcha, { target: { value: '0000' } });
  fireEvent.click(screen.getByRole('checkbox'));
  fireEvent.click(
    screen.getByRole('button', { name: english.sendVerificationCode }),
  );
  await waitFor(() => expect(captcha).toHaveAccessibleDescription(message));

  await act(async () => {
    await i18n.changeLanguage('fr-FR');
  });
  expect(screen.queryByText(message)).not.toBeInTheDocument();
  expect(captcha).toHaveAccessibleDescription(
    frenchUser.__flat__.checkCodeError,
  );
});

it.each([
  [1013, 'otpExpired'],
  [1014, 'otpInvalid'],
] as const)(
  'updates a rejected verification code (%i) when the language changes',
  async (code, errorKey) => {
    jest.mocked(apiService.emailLogin).mockResolvedValueOnce({
      code,
      message: 'provider detail',
    });
    render(
      <I18nextProvider i18n={i18n}>
        <EmailLogin onLoginSuccess={jest.fn()} />
      </I18nextProvider>,
    );

    fireEvent.change(screen.getByLabelText(english.email), {
      target: { value: 'learner@example.com' },
    });
    fireEvent.click(screen.getByRole('checkbox'));
    fireEvent.click(
      screen.getByRole('button', { name: english.sendVerificationCode }),
    );
    const codeInput = screen.getByLabelText(english.verificationCode);
    await waitFor(() => expect(codeInput).toBeEnabled());
    fireEvent.change(codeInput, { target: { value: '1234' } });
    fireEvent.click(
      screen.getByRole('button', { name: english.submitVerificationCode }),
    );
    await waitFor(() =>
      expect(codeInput).toHaveAccessibleDescription(english[errorKey]),
    );

    await act(async () => {
      await i18n.changeLanguage('fr-FR');
    });

    expect(codeInput).toHaveAccessibleDescription(french[errorKey]);
    expect(screen.queryByText(english[errorKey])).not.toBeInTheDocument();
  },
);
