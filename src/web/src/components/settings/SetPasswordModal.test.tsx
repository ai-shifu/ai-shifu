import React from 'react';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';

import PasswordModal from './PasswordModal';

const SetPasswordModal = (
  props: Omit<React.ComponentProps<typeof PasswordModal>, 'mode'>,
) => (
  <PasswordModal
    {...props}
    mode='set'
  />
);

const mockToast = jest.fn();
const mockSendEmailCode = jest.fn();
const mockSendSmsCode = jest.fn();
const mockSetPassword = jest.fn();
const mockVerifyCaptcha = jest.fn();
const mockGetCaptcha = jest.fn();

const mockUserStoreState = {
  isLoggedIn: true,
  clearRevokedSession: jest.fn(),
  userInfo: null as {
    mobile: string;
    email: string;
  } | null,
};
const mockTranslationState = {
  language: 'en-US',
  messages: null as null | Record<string, Record<string, string>>,
};
const defaultUserInfo = {
  mobile: '',
  email: 'learner@example.com',
};

jest.mock('react-i18next', () => ({
  useTranslation: () => ({
    t: (key: string, values?: Record<string, unknown>) => {
      if (values?.count !== undefined) {
        return `${key}:${values.count}`;
      }
      return (
        mockTranslationState.messages?.[mockTranslationState.language]?.[key] ??
        key
      );
    },
  }),
}));

jest.mock('@/i18n', () => ({
  __esModule: true,
  default: {
    language: 'en-US',
  },
}));

jest.mock('@/store', () => ({
  useUserStore: Object.assign(
    (selector: (state: typeof mockUserStoreState) => unknown) =>
      selector(mockUserStoreState),
    { getState: () => mockUserStoreState },
  ),
}));

jest.mock('@/hooks/use-toast', () => ({
  useToast: () => ({ toast: mockToast }),
}));

jest.mock('@/api', () => ({
  __esModule: true,
  default: {
    getCaptcha: (...args: unknown[]) => mockGetCaptcha(...args),
    verifyCaptcha: (...args: unknown[]) => mockVerifyCaptcha(...args),
    sendEmailCode: (...args: unknown[]) => mockSendEmailCode(...args),
    sendSmsCode: (...args: unknown[]) => mockSendSmsCode(...args),
    setPassword: (...args: unknown[]) => mockSetPassword(...args),
  },
}));

describe('SetPasswordModal', () => {
  beforeEach(() => {
    jest.clearAllMocks();
    mockTranslationState.language = 'en-US';
    mockTranslationState.messages = null;
    mockSendEmailCode.mockResolvedValue({ code: 0 });
    mockSendSmsCode.mockResolvedValue({ code: 0 });
    mockSetPassword.mockResolvedValue({ code: 0 });
    mockGetCaptcha.mockResolvedValue({
      captcha_id: 'settings-challenge',
      image: 'data:image/png;base64,abc',
      expires_in: 300,
    });
    mockVerifyCaptcha.mockResolvedValue({ captcha_ticket: 'captcha-ticket' });
    mockUserStoreState.userInfo = defaultUserInfo;
  });

  it('uses email verification without image captcha for an email-only user', async () => {
    render(
      <SetPasswordModal
        open
        onClose={jest.fn()}
      />,
    );

    expect(screen.getByLabelText('module.settings.email')).toHaveValue(
      'learner@example.com',
    );
    expect(screen.queryByTestId('captcha-input')).not.toBeInTheDocument();

    fireEvent.click(
      screen.getByRole('button', { name: 'module.settings.sendCode' }),
    );

    await waitFor(() => {
      expect(mockSendEmailCode).toHaveBeenCalledWith({
        email: 'learner@example.com',
        language: 'en-US',
      });
    });
    expect(mockSendSmsCode).not.toHaveBeenCalled();
    expect(mockVerifyCaptcha).not.toHaveBeenCalled();
  });

  it('switches to email verification when user info hydrates after mount', async () => {
    mockUserStoreState.userInfo = null;

    const { rerender } = render(
      <SetPasswordModal
        open
        onClose={jest.fn()}
      />,
    );

    expect(
      screen.getByText('module.settings.noContactMethod'),
    ).toBeInTheDocument();
    expect(mockGetCaptcha).not.toHaveBeenCalled();

    mockUserStoreState.userInfo = defaultUserInfo;
    rerender(
      <SetPasswordModal
        open
        onClose={jest.fn()}
      />,
    );

    expect(screen.getByLabelText('module.settings.email')).toHaveValue(
      'learner@example.com',
    );
    expect(screen.queryByTestId('captcha-input')).not.toBeInTheDocument();
    expect(mockGetCaptcha).not.toHaveBeenCalled();

    fireEvent.click(
      screen.getByRole('button', { name: 'module.settings.sendCode' }),
    );

    await waitFor(() => {
      expect(mockSendEmailCode).toHaveBeenCalledWith({
        email: 'learner@example.com',
        language: 'en-US',
      });
    });
    expect(mockSendSmsCode).not.toHaveBeenCalled();
    expect(mockVerifyCaptcha).not.toHaveBeenCalled();
  });

  it('sets the first password by email without warning or signing out', async () => {
    const onClose = jest.fn();
    const onSuccess = jest.fn();

    render(
      <SetPasswordModal
        open
        onClose={onClose}
        onSuccess={onSuccess}
      />,
    );

    expect(
      screen.queryByText('module.settings.passwordResetNotice'),
    ).not.toBeInTheDocument();
    fireEvent.change(
      screen.getByLabelText('module.settings.verificationCode'),
      {
        target: { value: '2468' },
      },
    );
    fireEvent.change(screen.getByLabelText('module.settings.newPassword'), {
      target: { value: 'Password1' },
    });
    fireEvent.change(screen.getByLabelText('module.settings.confirmPassword'), {
      target: { value: 'Password1' },
    });
    fireEvent.click(
      screen.getByRole('button', { name: 'module.settings.setPassword' }),
    );

    await waitFor(() => {
      expect(mockSetPassword).toHaveBeenCalledWith({
        identifier: 'learner@example.com',
        code: '2468',
        new_password: 'Password1',
      });
    });
    expect(onSuccess).toHaveBeenCalledTimes(1);
    expect(onClose).toHaveBeenCalledTimes(1);
    expect(mockToast).toHaveBeenCalledWith({
      title: 'module.settings.passwordSetSuccess',
    });
    expect(mockUserStoreState.clearRevokedSession).not.toHaveBeenCalled();
    expect(window.location.replace).not.toHaveBeenCalled();
  });

  it.each([
    [1009, 'server.user.checkCodeError'],
    [1010, 'server.user.checkCodeExpired'],
  ])('explains a rejected CAPTCHA before SMS (%i)', async (code, title) => {
    mockUserStoreState.userInfo = { mobile: '13800000000', email: '' };
    mockVerifyCaptcha.mockRejectedValueOnce(
      Object.assign(new Error('Verification timed out'), { code }),
    );
    render(
      <SetPasswordModal
        open
        onClose={jest.fn()}
      />,
    );
    const captcha = screen.getByLabelText('module.auth.captchaPrompt');
    await waitFor(() => expect(captcha).toBeEnabled());
    fireEvent.change(captcha, { target: { value: '9999' } });
    fireEvent.click(
      screen.getByRole('button', { name: 'module.settings.sendCode' }),
    );

    await waitFor(() =>
      expect(mockToast).toHaveBeenCalledWith({
        'data-failure-category': 'verification',
        title,
        variant: 'destructive',
      }),
    );
    expect(mockToast).toHaveBeenCalledTimes(1);
    expect(mockSendSmsCode).not.toHaveBeenCalled();
  });

  it.each([
    [1009, 'server.user.checkCodeError'],
    [1010, 'server.user.checkCodeExpired'],
  ])(
    'refreshes a rejected CAPTCHA so the same answer is not reused (%i)',
    async (code, title) => {
      mockUserStoreState.userInfo = { mobile: '13800000000', email: '' };
      mockVerifyCaptcha.mockRejectedValueOnce(
        Object.assign(new Error('Verification timed out'), { code }),
      );
      render(
        <SetPasswordModal
          open
          onClose={jest.fn()}
        />,
      );
      const captcha = screen.getByLabelText('module.auth.captchaPrompt');
      await waitFor(() => expect(captcha).toBeEnabled());
      expect(mockGetCaptcha).toHaveBeenCalledTimes(1);
      fireEvent.change(captcha, { target: { value: '9999' } });
      fireEvent.click(
        screen.getByRole('button', { name: 'module.settings.sendCode' }),
      );

      await waitFor(() => expect(mockGetCaptcha).toHaveBeenCalledTimes(2));
      expect(captcha).toHaveValue('');
      expect(mockSendSmsCode).not.toHaveBeenCalled();
      expect(captcha).toHaveAttribute('aria-invalid', 'true');
      expect(captcha).toHaveAccessibleDescription(title);
      expect(screen.getByText(title)).not.toBeVisible();
      expect(captcha).not.toHaveClass('glow');
      expect(captcha).not.toHaveClass('shake');
    },
  );

  it.each([
    [
      1009,
      'server.user.checkCodeError',
      'English captcha incorrect',
      'French captcha incorrect',
    ],
    [
      1010,
      'server.user.checkCodeExpired',
      'English captcha expired',
      'French captcha expired',
    ],
  ] as const)(
    'updates a rejected CAPTCHA (%i) when the language changes',
    async (code, key, english, french) => {
      mockTranslationState.messages = {
        'en-US': { [key]: english },
        'fr-FR': { [key]: french },
      };
      mockUserStoreState.userInfo = { mobile: '13800000000', email: '' };
      mockVerifyCaptcha.mockRejectedValueOnce(
        Object.assign(new Error('Verification timed out'), { code }),
      );
      const { rerender } = render(
        <SetPasswordModal
          open
          onClose={jest.fn()}
        />,
      );
      const captcha = screen.getByLabelText('module.auth.captchaPrompt');
      await waitFor(() => expect(captcha).toBeEnabled());
      fireEvent.change(captcha, { target: { value: '9999' } });
      fireEvent.click(
        screen.getByRole('button', { name: 'module.settings.sendCode' }),
      );

      await waitFor(() => expect(captcha).toHaveAccessibleDescription(english));

      mockTranslationState.language = 'fr-FR';
      rerender(
        <SetPasswordModal
          open
          onClose={jest.fn()}
        />,
      );

      expect(captcha).toHaveAccessibleDescription(french);
      expect(screen.queryByText(english)).not.toBeInTheDocument();
    },
  );

  it('keeps the typed CAPTCHA answer when verification cannot connect', async () => {
    mockUserStoreState.userInfo = { mobile: '13800000000', email: '' };
    mockVerifyCaptcha.mockRejectedValueOnce(new TypeError('Failed to fetch'));
    render(
      <SetPasswordModal
        open
        onClose={jest.fn()}
      />,
    );
    const captcha = screen.getByLabelText('module.auth.captchaPrompt');
    await waitFor(() => expect(captcha).toBeEnabled());
    fireEvent.change(captcha, { target: { value: '9999' } });
    fireEvent.click(
      screen.getByRole('button', { name: 'module.settings.sendCode' }),
    );

    await waitFor(() =>
      expect(mockToast).toHaveBeenCalledWith(
        expect.objectContaining({
          title: 'module.auth.captchaVerifyFailed',
          variant: 'destructive',
        }),
      ),
    );
    expect(mockGetCaptcha).toHaveBeenCalledTimes(1);
    expect(captcha).toHaveValue('9999');
    expect(captcha).not.toHaveAttribute('aria-invalid');
    expect(mockSendSmsCode).not.toHaveBeenCalled();
  });

  it('keeps the existing phone captcha and SMS flow for phone users', async () => {
    mockUserStoreState.userInfo = {
      mobile: '13800000000',
      email: '',
    };

    render(
      <SetPasswordModal
        open
        onClose={jest.fn()}
      />,
    );

    expect(screen.getByLabelText('module.settings.phone')).toHaveValue(
      '13800000000',
    );
    const captcha = screen.getByLabelText('module.auth.captchaPrompt');
    await waitFor(() => expect(captcha).toBeEnabled());
    fireEvent.change(captcha, { target: { value: '1234' } });
    expect(captcha).toHaveAttribute(
      'placeholder',
      'module.auth.captchaEntryPlaceholder',
    );

    fireEvent.click(
      screen.getByRole('button', { name: 'module.settings.sendCode' }),
    );

    await waitFor(() => {
      expect(mockVerifyCaptcha).toHaveBeenCalledTimes(1);
      expect(mockSendSmsCode).toHaveBeenCalledWith({
        mobile: '13800000000',
        captcha_ticket: 'captcha-ticket',
        language: 'en-US',
      });
    });
    expect(mockSendEmailCode).not.toHaveBeenCalled();
  });
});
