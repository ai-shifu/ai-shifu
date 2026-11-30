import {
  act,
  fireEvent,
  render,
  screen,
  waitFor,
} from '@testing-library/react';

import { PhoneLogin } from './PhoneLogin';
import apiService from '@/api';
import { useUserStore } from '@/store';

const mockToast = jest.fn();
const mockTrackEvent = jest.fn();

jest.mock('@/api', () => ({
  __esModule: true,
  default: {
    getCaptcha: jest.fn(),
    verifyCaptcha: jest.fn(),
    sendSmsCode: jest.fn(),
    smsLogin: jest.fn(),
  },
}));

jest.mock('@/i18n', () => ({
  __esModule: true,
  default: {
    language: 'en-US',
  },
}));

jest.mock('react-i18next', () => ({
  useTranslation: () => ({
    t: (key: string, values?: Record<string, unknown>) =>
      values?.count ? `${key}:${values.count}` : key,
  }),
}));

jest.mock('@/hooks/use-toast', () => ({
  useToast: () => ({ toast: mockToast }),
}));

jest.mock('@/hooks/use-tracking', () => ({
  useTracking: () => ({ trackEvent: mockTrackEvent }),
}));

jest.mock('@/store', () => {
  const mockState = {
    login: jest.fn(),
    logout: jest.fn(),
    getToken: jest.fn(() => ''),
  };
  const useUserStoreMock = jest.fn(
    (selector?: (state: typeof mockState) => any) =>
      selector ? selector(mockState) : mockState,
  );
  (useUserStoreMock as any).getState = () => mockState;
  return { useUserStore: useUserStoreMock };
});

jest.mock('@/components/TermsCheckbox', () => ({
  TermsCheckbox: ({
    checked,
    onCheckedChange,
    disabled,
  }: {
    checked: boolean;
    onCheckedChange: (checked: boolean) => void;
    disabled?: boolean;
  }) => (
    <input
      id='terms'
      type='checkbox'
      checked={checked}
      disabled={disabled}
      onChange={event => onCheckedChange(event.target.checked)}
    />
  ),
}));

jest.mock('@/components/auth/TermsConfirmDialog', () => ({
  TermsConfirmDialog: () => null,
}));

describe('PhoneLogin captcha flow', () => {
  beforeEach(() => {
    jest.clearAllMocks();
    (apiService.getCaptcha as jest.Mock).mockResolvedValue({
      captcha_id: 'captcha-id',
      image: 'data:image/png;base64,abc',
      expires_in: 300,
    });
    (apiService.verifyCaptcha as jest.Mock).mockResolvedValue({
      captcha_ticket: 'captcha-ticket',
      expires_in: 300,
    });
    (apiService.sendSmsCode as jest.Mock).mockResolvedValue({
      code: 0,
      data: { expire_in: 300 },
    });
    (apiService.smsLogin as jest.Mock).mockResolvedValue({
      code: 0,
      data: {
        userInfo: { user_id: 'user-1', mobile: '13800138000' },
        token: 'token-1',
      },
    });
    const mockStoreState = (useUserStore as any).getState();
    mockStoreState.login.mockClear();
    mockStoreState.logout.mockClear();
    mockStoreState.getToken.mockClear();
    (useUserStore as unknown as jest.Mock).mockClear();
  });

  test('shows a disabled login button before sending a code', async () => {
    render(<PhoneLogin onLoginSuccess={jest.fn()} />);
    await waitFor(() => expect(apiService.getCaptcha).toHaveBeenCalled());

    const loginButton = screen.getByRole('button', {
      name: 'module.auth.login',
    });
    expect(loginButton).toBeVisible();
    expect(loginButton).toBeDisabled();
    fireEvent.click(loginButton);
    const codeInput = screen.getByPlaceholderText(
      'module.auth.verificationCodePlaceholder',
    );
    expect(codeInput).toBeDisabled();
    expect(codeInput).toHaveAttribute('tabindex', '-1');
    fireEvent.keyDown(codeInput, { key: 'Enter' });

    expect(apiService.smsLogin).not.toHaveBeenCalled();
    expect(mockTrackEvent).not.toHaveBeenCalled();
  });

  test('keeps login disabled while sending SMS and after delivery fails', async () => {
    let rejectSend!: (error: Error) => void;
    (apiService.sendSmsCode as jest.Mock).mockImplementationOnce(
      () =>
        new Promise((_, reject) => {
          rejectSend = reject;
        }),
    );
    render(<PhoneLogin onLoginSuccess={jest.fn()} />);
    await waitFor(() => expect(apiService.getCaptcha).toHaveBeenCalled());

    fireEvent.change(screen.getByLabelText('module.auth.phone'), {
      target: { value: '13800138000' },
    });
    fireEvent.change(screen.getByTestId('captcha-input'), {
      target: { value: '0000' },
    });
    fireEvent.click(screen.getByRole('checkbox'));
    fireEvent.click(
      screen.getByRole('button', { name: 'module.auth.sendVerificationCode' }),
    );
    await waitFor(() => expect(apiService.sendSmsCode).toHaveBeenCalled());

    const loginButton = screen.getByRole('button', {
      name: 'module.auth.login',
    });
    const codeInput = screen.getByPlaceholderText(
      'module.auth.verificationCodePlaceholder',
    );
    expect(loginButton).toBeDisabled();
    expect(codeInput).toBeDisabled();
    expect(codeInput).toHaveAttribute('tabindex', '-1');

    await act(async () => {
      rejectSend(new Error('SMS delivery failed'));
    });

    expect(loginButton).toBeVisible();
    expect(loginButton).toBeDisabled();
    expect(codeInput).toBeDisabled();
    fireEvent.click(loginButton);
    fireEvent.keyDown(codeInput, { key: 'Enter' });
    expect(apiService.smsLogin).not.toHaveBeenCalled();
    expect(mockTrackEvent).not.toHaveBeenCalled();
  });

  test('exchanges captcha for ticket before sending SMS', async () => {
    render(<PhoneLogin onLoginSuccess={jest.fn()} />);

    await waitFor(() => expect(apiService.getCaptcha).toHaveBeenCalled());

    fireEvent.change(screen.getByLabelText('module.auth.phone'), {
      target: { value: '13800138000' },
    });
    fireEvent.change(screen.getByTestId('captcha-input'), {
      target: { value: '0000' },
    });
    fireEvent.click(screen.getByRole('checkbox'));
    fireEvent.click(
      screen.getByRole('button', { name: 'module.auth.sendVerificationCode' }),
    );

    await waitFor(() =>
      expect(apiService.verifyCaptcha).toHaveBeenCalledWith({
        captcha_id: 'captcha-id',
        captcha_code: '0000',
        language: 'en-US',
      }),
    );
    expect(apiService.sendSmsCode).toHaveBeenCalledWith(
      {
        mobile: '13800138000',
        captcha_ticket: 'captcha-ticket',
        language: 'en-US',
      },
      { skipErrorToast: true },
    );
  });

  test.each([
    [1009, 'Image captcha is incorrect'],
    [1010, 'Image captcha expired'],
  ] as const)('refreshes a rejected captcha (%i)', async (code, message) => {
    (apiService.verifyCaptcha as jest.Mock).mockRejectedValueOnce(
      Object.assign(new Error(message), { code }),
    );

    render(<PhoneLogin onLoginSuccess={jest.fn()} />);

    await waitFor(() => expect(apiService.getCaptcha).toHaveBeenCalledTimes(1));

    const captchaLabel = screen.getByText('module.auth.captcha', {
      selector: 'label',
    });
    expect(captchaLabel).not.toHaveClass('text-red-500');

    fireEvent.change(screen.getByLabelText('module.auth.phone'), {
      target: { value: '13800138000' },
    });
    fireEvent.change(screen.getByTestId('captcha-input'), {
      target: { value: '0000' },
    });
    fireEvent.click(screen.getByRole('checkbox'));
    fireEvent.click(
      screen.getByRole('button', {
        name: 'module.auth.sendVerificationCode',
      }),
    );

    await waitFor(() =>
      expect(mockToast).toHaveBeenCalledWith({
        title: 'module.auth.captchaVerifyFailed',
        description: message,
        variant: 'destructive',
      }),
    );
    const captchaInput = screen.getByTestId('captcha-input');
    await waitFor(() => expect(captchaInput).toHaveValue(''));
    expect(captchaInput).toHaveAttribute('aria-invalid', 'true');
    expect(captchaInput).toHaveAccessibleDescription(message);
    expect(captchaLabel).toHaveClass('text-red-500');
    expect(screen.getByText(message)).toHaveClass('sr-only');
    expect(apiService.getCaptcha).toHaveBeenCalledTimes(2);
    fireEvent.change(captchaInput, { target: { value: '1111' } });
    expect(captchaInput).not.toHaveAttribute('aria-invalid');
    expect(captchaLabel).not.toHaveClass('text-red-500');
  });

  test('keeps the captcha answer available for retry after a connection failure', async () => {
    (apiService.verifyCaptcha as jest.Mock).mockRejectedValueOnce(
      new TypeError('Failed to fetch'),
    );
    render(<PhoneLogin onLoginSuccess={jest.fn()} />);
    const captcha = screen.getByLabelText('module.auth.captcha');
    await waitFor(() => expect(captcha).toBeEnabled());
    fireEvent.change(screen.getByLabelText('module.auth.phone'), {
      target: { value: '13800138000' },
    });
    fireEvent.change(captcha, { target: { value: '0000' } });
    fireEvent.click(screen.getByRole('checkbox'));
    const sendCode = screen.getByRole('button', {
      name: 'module.auth.sendVerificationCode',
    });
    fireEvent.click(sendCode);

    await waitFor(() =>
      expect(mockToast).toHaveBeenCalledWith({
        title: 'module.auth.captchaVerifyFailed',
        description: 'Failed to fetch',
        variant: 'destructive',
      }),
    );
    expect(captcha).not.toHaveAttribute('aria-invalid');
    expect(captcha).toHaveValue('0000');
    expect(apiService.getCaptcha).toHaveBeenCalledTimes(1);
    expect(apiService.sendSmsCode).not.toHaveBeenCalled();

    fireEvent.click(sendCode);
    await waitFor(() =>
      expect(apiService.sendSmsCode).toHaveBeenCalledTimes(1),
    );
  });

  test('keeps captcha input after sending SMS successfully', async () => {
    render(<PhoneLogin onLoginSuccess={jest.fn()} />);

    await waitFor(() => expect(apiService.getCaptcha).toHaveBeenCalledTimes(1));

    fireEvent.change(screen.getByLabelText('module.auth.phone'), {
      target: { value: '13800138000' },
    });
    fireEvent.change(screen.getByTestId('captcha-input'), {
      target: { value: '0000' },
    });
    fireEvent.click(screen.getByRole('checkbox'));
    fireEvent.click(
      screen.getByRole('button', { name: 'module.auth.sendVerificationCode' }),
    );

    await waitFor(() =>
      expect(apiService.sendSmsCode).toHaveBeenCalledWith(
        {
          mobile: '13800138000',
          captcha_ticket: 'captcha-ticket',
          language: 'en-US',
        },
        { skipErrorToast: true },
      ),
    );
    expect(screen.getByTestId('captcha-input')).toHaveValue('0000');
    expect(apiService.getCaptcha).toHaveBeenCalledTimes(1);
  });

  test('refreshes captcha and clears input after SMS countdown expires', async () => {
    jest.useFakeTimers();
    try {
      render(<PhoneLogin onLoginSuccess={jest.fn()} />);

      await waitFor(() =>
        expect(apiService.getCaptcha).toHaveBeenCalledTimes(1),
      );

      fireEvent.change(screen.getByLabelText('module.auth.phone'), {
        target: { value: '13800138000' },
      });
      fireEvent.change(screen.getByTestId('captcha-input'), {
        target: { value: '0000' },
      });
      fireEvent.click(screen.getByRole('checkbox'));
      fireEvent.click(
        screen.getByRole('button', {
          name: 'module.auth.sendVerificationCode',
        }),
      );

      await waitFor(() => expect(apiService.sendSmsCode).toHaveBeenCalled());

      for (let second = 0; second < 60; second += 1) {
        await act(async () => {
          jest.advanceTimersByTime(1000);
        });
      }

      await waitFor(() =>
        expect(apiService.getCaptcha).toHaveBeenCalledTimes(2),
      );
      expect(screen.getByTestId('captcha-input')).toHaveValue('');
    } finally {
      jest.useRealTimers();
    }
  });

  test('logs in through SMS login after code is entered', async () => {
    const onLoginSuccess = jest.fn();
    render(
      <PhoneLogin
        onLoginSuccess={onLoginSuccess}
        loginContext='admin'
        courseId='course-1'
      />,
    );

    await waitFor(() => expect(apiService.getCaptcha).toHaveBeenCalled());

    fireEvent.change(screen.getByLabelText('module.auth.phone'), {
      target: { value: '13800138000' },
    });
    fireEvent.change(screen.getByTestId('captcha-input'), {
      target: { value: '0000' },
    });
    fireEvent.click(screen.getByRole('checkbox'));
    fireEvent.click(
      screen.getByRole('button', { name: 'module.auth.sendVerificationCode' }),
    );

    const otpInput = screen.getByPlaceholderText(
      'module.auth.verificationCodePlaceholder',
    );
    await waitFor(() => expect(otpInput).toBeEnabled());
    fireEvent.change(otpInput, { target: { value: '99999999' } });
    expect(otpInput).toHaveValue('9999');
    fireEvent.keyDown(otpInput, { key: 'Enter' });

    await waitFor(() =>
      expect(apiService.smsLogin).toHaveBeenCalledWith(
        {
          mobile: '13800138000',
          sms_code: '9999',
          language: 'en-US',
          login_context: 'admin',
          course_id: 'course-1',
        },
        { skipErrorToast: true },
      ),
    );
    expect((useUserStore as any).getState().login).toHaveBeenCalled();
    expect(onLoginSuccess).toHaveBeenCalled();
    expect(apiService.smsLogin).toHaveBeenCalledTimes(1);
    expect(mockTrackEvent.mock.calls).toEqual([
      ['learner_login_attempt', { login_method: 'sms' }],
      ['learner_login_result', { login_method: 'sms', outcome: 'success' }],
    ]);
  });

  test('passes referral metadata through SMS login payload', async () => {
    render(
      <PhoneLogin
        onLoginSuccess={jest.fn()}
        referralMetadata={{
          invite_code: 'ab12cd34',
          referral_session_id: 'session-1',
          referral_entry_source: 'invite_link',
        }}
      />,
    );

    await waitFor(() => expect(apiService.getCaptcha).toHaveBeenCalled());

    fireEvent.change(screen.getByLabelText('module.auth.phone'), {
      target: { value: '13800138000' },
    });
    fireEvent.change(screen.getByTestId('captcha-input'), {
      target: { value: '0000' },
    });
    fireEvent.click(screen.getByRole('checkbox'));
    fireEvent.click(
      screen.getByRole('button', { name: 'module.auth.sendVerificationCode' }),
    );

    const otpInput = screen.getByPlaceholderText(
      'module.auth.verificationCodePlaceholder',
    );
    await waitFor(() => expect(otpInput).toBeEnabled());
    expect(otpInput).not.toHaveAttribute('tabindex');
    fireEvent.change(otpInput, { target: { value: '9999' } });
    fireEvent.keyDown(otpInput, { key: 'Enter' });

    await waitFor(() =>
      expect(apiService.smsLogin).toHaveBeenCalledWith(
        expect.objectContaining({
          invite_code: 'AB12CD34',
          referral_session_id: 'session-1',
          referral_entry_source: 'invite_link',
        }),
        { skipErrorToast: true },
      ),
    );
  });

  test('only enables SMS login after all four code digits are entered', async () => {
    render(<PhoneLogin onLoginSuccess={jest.fn()} />);

    await waitFor(() => expect(apiService.getCaptcha).toHaveBeenCalled());

    fireEvent.change(screen.getByLabelText('module.auth.phone'), {
      target: { value: '13800138000' },
    });
    fireEvent.change(screen.getByTestId('captcha-input'), {
      target: { value: '0000' },
    });
    fireEvent.click(screen.getByRole('checkbox'));
    fireEvent.click(
      screen.getByRole('button', { name: 'module.auth.sendVerificationCode' }),
    );

    const codeInput = screen.getByPlaceholderText(
      'module.auth.verificationCodePlaceholder',
    );
    await waitFor(() => expect(codeInput).toBeEnabled());
    const loginButton = screen.getByRole('button', {
      name: 'module.auth.login',
    });
    expect(loginButton).toBeDisabled();
    fireEvent.click(loginButton);
    fireEvent.keyDown(codeInput, { key: 'Enter' });
    fireEvent.change(codeInput, { target: { value: '123' } });
    expect(loginButton).toBeDisabled();
    fireEvent.click(loginButton);
    fireEvent.keyDown(codeInput, { key: 'Enter' });
    expect(apiService.smsLogin).not.toHaveBeenCalled();
    expect(mockTrackEvent).not.toHaveBeenCalled();

    fireEvent.change(codeInput, { target: { value: '1234' } });
    expect(loginButton).toBeEnabled();
    await act(async () => {
      fireEvent.click(loginButton);
    });
    expect(apiService.smsLogin).toHaveBeenCalledTimes(1);
    expect(mockTrackEvent.mock.calls).toEqual([
      ['learner_login_attempt', { login_method: 'sms' }],
      ['learner_login_result', { login_method: 'sms', outcome: 'success' }],
    ]);
  });

  test('blocks login by click and Enter when the phone becomes empty or invalid', async () => {
    render(<PhoneLogin onLoginSuccess={jest.fn()} />);
    await waitFor(() => expect(apiService.getCaptcha).toHaveBeenCalled());

    const phoneInput = screen.getByLabelText('module.auth.phone');
    fireEvent.change(phoneInput, { target: { value: '13800138000' } });
    fireEvent.change(screen.getByTestId('captcha-input'), {
      target: { value: '0000' },
    });
    fireEvent.click(screen.getByRole('checkbox'));
    fireEvent.click(
      screen.getByRole('button', { name: 'module.auth.sendVerificationCode' }),
    );

    const codeInput = screen.getByPlaceholderText(
      'module.auth.verificationCodePlaceholder',
    );
    await waitFor(() => expect(codeInput).toBeEnabled());
    fireEvent.change(codeInput, { target: { value: '1234' } });
    const loginButton = screen.getByRole('button', {
      name: 'module.auth.login',
    });
    expect(loginButton).toBeEnabled();

    for (const phone of ['', 'invalid']) {
      fireEvent.change(phoneInput, { target: { value: phone } });
      expect(loginButton).toBeVisible();
      expect(loginButton).toBeDisabled();
      fireEvent.click(loginButton);
      fireEvent.keyDown(codeInput, { key: 'Enter' });
    }

    expect(apiService.smsLogin).not.toHaveBeenCalled();
    expect(mockTrackEvent).not.toHaveBeenCalled();
    fireEvent.change(phoneInput, { target: { value: '13800138000' } });
    expect(loginButton).toBeEnabled();
  });

  test('highlights an incorrect SMS code and clears feedback when edited', async () => {
    (apiService.smsLogin as jest.Mock).mockResolvedValue({
      code: 1014,
      message: 'SMS Verification Code Error',
    });

    render(<PhoneLogin onLoginSuccess={jest.fn()} />);

    await waitFor(() => expect(apiService.getCaptcha).toHaveBeenCalled());

    fireEvent.change(screen.getByLabelText('module.auth.phone'), {
      target: { value: '13800138000' },
    });
    fireEvent.change(screen.getByTestId('captcha-input'), {
      target: { value: '0000' },
    });
    fireEvent.click(screen.getByRole('checkbox'));
    fireEvent.click(
      screen.getByRole('button', { name: 'module.auth.sendVerificationCode' }),
    );

    const otpInput = screen.getByPlaceholderText(
      'module.auth.verificationCodePlaceholder',
    );
    await waitFor(() => expect(otpInput).toBeEnabled());
    fireEvent.change(otpInput, { target: { value: '9999' } });
    fireEvent.keyDown(otpInput, { key: 'Enter' });

    await waitFor(() =>
      expect(mockToast).toHaveBeenCalledWith({
        title: 'module.auth.failed',
        description: 'module.auth.otpInvalid',
        variant: 'destructive',
      }),
    );
    const otpLabel = screen.getByText('module.auth.verificationCode', {
      selector: 'label',
    });
    expect(otpLabel).toHaveClass('text-red-500');
    expect(otpInput).toHaveClass('glow', 'shake');
    expect(otpInput).toHaveAttribute('aria-invalid', 'true');
    expect(otpInput).toHaveAccessibleDescription('module.auth.otpInvalid');
    expect(screen.getByText('module.auth.otpInvalid')).toHaveClass('sr-only');
    fireEvent.change(otpInput, { target: { value: '9998' } });
    expect(otpLabel).not.toHaveClass('text-red-500');
    expect(otpInput).not.toHaveClass('shake');
    expect(otpInput).not.toHaveAttribute('aria-invalid');
  });

  test('marks an invalid phone number with a static highlight', async () => {
    render(<PhoneLogin onLoginSuccess={jest.fn()} />);
    await waitFor(() => expect(apiService.getCaptcha).toHaveBeenCalled());
    const phone = screen.getByRole('textbox', { name: 'module.auth.phone' });
    const label = screen.getByText('module.auth.phone', { selector: 'label' });

    fireEvent.change(phone, { target: { value: '123' } });
    expect(label).toHaveClass('text-red-500');
    expect(phone).toHaveClass('glow');
    expect(phone).not.toHaveClass('shake');
    expect(phone).toHaveAccessibleDescription('module.auth.phoneError');
    const remark = screen.getByText('module.auth.phoneError');
    expect(remark).toHaveClass('text-red-500');
    expect(remark).toBeVisible();
    expect(label.nextElementSibling).toBe(remark);

    fireEvent.change(phone, { target: { value: '13800138000' } });
    expect(label).not.toHaveClass('text-red-500');
    expect(phone).not.toHaveClass('glow');
    expect(phone).not.toHaveAttribute('aria-invalid');
  });

  test('does not enable SMS send without captcha code', async () => {
    render(<PhoneLogin onLoginSuccess={jest.fn()} />);

    await waitFor(() => expect(apiService.getCaptcha).toHaveBeenCalled());

    fireEvent.change(screen.getByLabelText('module.auth.phone'), {
      target: { value: '13800138000' },
    });
    fireEvent.click(screen.getByRole('checkbox'));

    expect(
      screen.getByRole('button', { name: 'module.auth.sendVerificationCode' }),
    ).toBeDisabled();
  });

  test('keeps the phone editable during the SMS cooldown', async () => {
    render(<PhoneLogin onLoginSuccess={jest.fn()} />);

    await waitFor(() => expect(apiService.getCaptcha).toHaveBeenCalled());
    const phoneInput = screen.getByLabelText('module.auth.phone');
    fireEvent.change(phoneInput, { target: { value: '13800138000' } });
    fireEvent.change(screen.getByTestId('captcha-input'), {
      target: { value: '0000' },
    });
    fireEvent.click(screen.getByRole('checkbox'));
    fireEvent.click(
      screen.getByRole('button', {
        name: 'module.auth.sendVerificationCode',
      }),
    );

    await waitFor(() => expect(apiService.sendSmsCode).toHaveBeenCalled());
    expect(phoneInput).toBeEnabled();
  });

  test('uses one tailored toast for an SMS rate limit', async () => {
    (apiService.sendSmsCode as jest.Mock).mockResolvedValue({
      code: 1012,
      message: 'private backend detail',
    });
    render(<PhoneLogin onLoginSuccess={jest.fn()} />);

    await waitFor(() => expect(apiService.getCaptcha).toHaveBeenCalled());
    fireEvent.change(screen.getByLabelText('module.auth.phone'), {
      target: { value: '13800138000' },
    });
    fireEvent.change(screen.getByTestId('captcha-input'), {
      target: { value: '0000' },
    });
    fireEvent.click(screen.getByRole('checkbox'));
    fireEvent.click(
      screen.getByRole('button', {
        name: 'module.auth.sendVerificationCode',
      }),
    );

    await waitFor(() => expect(mockToast).toHaveBeenCalledTimes(1));
    expect(mockToast).toHaveBeenCalledWith({
      title: 'module.auth.checkYourSms',
      description: 'server.user.smsSendTooFrequent',
    });
  });
});
