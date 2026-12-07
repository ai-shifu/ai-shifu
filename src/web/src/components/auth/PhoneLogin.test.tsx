import {
  act,
  fireEvent,
  render,
  screen,
  waitFor,
} from '@testing-library/react';

import { PhoneLogin } from './PhoneLogin';
import { VerificationCodeLogin } from './VerificationCodeLogin';
import apiService from '@/api';
import i18n from '@/i18n';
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
  normalizeLanguage: (language: string) => language,
  default: {
    language: 'en-US',
  },
}));

jest.mock('react-i18next', () => ({
  useTranslation: () => ({
    i18n: { language: 'en-US' },
    t: (key: string, values?: Record<string, unknown>) =>
      values?.count ? `${key}:${values.count}` : key,
  }),
  Trans: () => null,
}));

jest.mock('@/hooks/use-toast', () => ({
  useToast: () => ({ toast: mockToast }),
}));

jest.mock('@/lib/tracking', () => ({
  tracking: (...args: unknown[]) => mockTrackEvent(...args),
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
  return {
    useUserStore: useUserStoreMock,
    useEnvStore: (selector: (state: object) => unknown) => selector({}),
  };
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

describe('PhoneLogin captcha flow', () => {
  beforeEach(() => {
    jest.clearAllMocks();
    i18n.language = 'en-US';
    mockTrackEvent.mockResolvedValue(undefined);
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
      name: 'module.auth.submitVerificationCode',
    });
    expect(loginButton).toBeVisible();
    expect(loginButton).toBeDisabled();
    expect(
      screen.getByLabelText('module.auth.phone'),
    ).toHaveAccessibleDescription('+86');
    expect(screen.getByLabelText('module.auth.captchaPrompt')).toHaveAttribute(
      'placeholder',
      'module.auth.captchaEntryPlaceholder',
    );
    expect(
      screen.getByLabelText('module.auth.smsVerificationCode'),
    ).toBeVisible();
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

  test.each([
    ['fr-FR', '+86'],
    ['ar-SA', '+86'],
    ['zh-CN', ''],
  ])('shows the appropriate calling code in %s', async (locale, expected) => {
    i18n.language = locale;
    render(<PhoneLogin onLoginSuccess={jest.fn()} />);
    await waitFor(() => expect(apiService.getCaptcha).toHaveBeenCalled());
    expect(
      screen.getByLabelText('module.auth.phone'),
    ).toHaveAccessibleDescription(expected);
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
      name: 'module.auth.submitVerificationCode',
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

  test('exchanges captcha for a ticket and sends SMS after terms confirmation', async () => {
    render(<PhoneLogin onLoginSuccess={jest.fn()} />);

    await waitFor(() => expect(apiService.getCaptcha).toHaveBeenCalled());

    fireEvent.change(screen.getByLabelText('module.auth.phone'), {
      target: { value: '13800138000' },
    });
    fireEvent.change(screen.getByTestId('captcha-input'), {
      target: { value: '0000' },
    });
    fireEvent.click(
      screen.getByRole('button', { name: 'module.auth.sendVerificationCode' }),
    );
    expect(apiService.verifyCaptcha).not.toHaveBeenCalled();
    expect(apiService.sendSmsCode).not.toHaveBeenCalled();
    await act(async () => {
      fireEvent.click(
        screen.getByRole('button', { name: 'module.auth.agree' }),
      );
    });

    await waitFor(() =>
      expect(apiService.verifyCaptcha).toHaveBeenCalledWith(
        {
          captcha_id: 'captcha-id',
          captcha_code: '0000',
          language: 'en-US',
        },
        { skipErrorToast: true },
      ),
    );
    expect(apiService.sendSmsCode).toHaveBeenCalledWith(
      {
        mobile: '13800138000',
        captcha_ticket: 'captcha-ticket',
        language: 'en-US',
      },
      { skipErrorToast: true },
    );
    expect(apiService.smsLogin).not.toHaveBeenCalled();
    expect(mockTrackEvent).not.toHaveBeenCalled();
  });

  test.each([
    [1009, 'server.user.checkCodeError'],
    [1010, 'server.user.checkCodeExpired'],
  ] as const)('explains a rejected CAPTCHA (%i)', async (code, message) => {
    (apiService.verifyCaptcha as jest.Mock).mockResolvedValueOnce({
      code,
      message: 'Verification timed out',
    });

    render(<PhoneLogin onLoginSuccess={jest.fn()} />);

    await waitFor(() => expect(apiService.getCaptcha).toHaveBeenCalledTimes(1));

    const captchaLabel = screen.getByText('module.auth.captchaPrompt', {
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
        'data-failure-category': 'verification',
        title: message,
        variant: 'destructive',
      }),
    );
    expect(mockToast).toHaveBeenCalledTimes(1);
    expect(apiService.sendSmsCode).not.toHaveBeenCalled();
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

  async function submitCaptchaWithNetworkFailure(
    form = <PhoneLogin onLoginSuccess={jest.fn()} />,
  ) {
    (apiService.verifyCaptcha as jest.Mock).mockRejectedValueOnce(
      new TypeError('Failed to fetch'),
    );
    const { rerender, unmount } = render(form);
    const captcha = screen.getByLabelText('module.auth.captchaPrompt');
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
        'data-failure-category': 'network',
        title: 'module.auth.captchaVerifyFailed',
        description: 'Failed to fetch',
        variant: 'destructive',
      }),
    );
    expect(captcha).not.toHaveAttribute('aria-invalid');
    expect(captcha).toHaveValue('0000');
    expect(apiService.getCaptcha).toHaveBeenCalledTimes(1);
    expect(apiService.sendSmsCode).not.toHaveBeenCalled();
    expect(mockTrackEvent).not.toHaveBeenCalled();
    return { captcha, sendCode, rerender, unmount };
  }

  test('records each retained CAPTCHA retry and sends SMS even if analytics fails', async () => {
    const { sendCode } = await submitCaptchaWithNetworkFailure();
    (apiService.verifyCaptcha as jest.Mock).mockRejectedValueOnce(
      new TypeError('Failed to fetch'),
    );

    fireEvent.click(sendCode);
    await waitFor(() =>
      expect(mockTrackEvent.mock.calls).toEqual([
        ['learner_sms_captcha_retry_result', { outcome: 'failed' }],
      ]),
    );
    expect(apiService.sendSmsCode).not.toHaveBeenCalled();

    mockTrackEvent.mockRejectedValueOnce(new Error('Analytics unavailable'));
    fireEvent.click(sendCode);
    await waitFor(() =>
      expect(apiService.sendSmsCode).toHaveBeenCalledTimes(1),
    );
    expect(mockTrackEvent.mock.calls).toEqual([
      ['learner_sms_captcha_retry_result', { outcome: 'failed' }],
      ['learner_sms_captcha_retry_result', { outcome: 'success' }],
    ]);
    expect(mockTrackEvent.mock.invocationCallOrder[1]).toBeLessThan(
      (apiService.sendSmsCode as jest.Mock).mock.invocationCallOrder[0],
    );
  });

  test.each([
    'unmount',
    'switch away and back',
    'open feedback',
    'return from feedback',
  ])(
    'excludes a pending retry when the learner leaves the SMS form (%s)',
    async leave => {
      const onLoginSuccess = jest.fn();
      const smsForm = (
        <VerificationCodeLogin
          mode='phone'
          onLoginSuccess={onLoginSuccess}
        />
      );
      const { sendCode, rerender, unmount } =
        await submitCaptchaWithNetworkFailure(smsForm);
      let finishRetry!: () => void;
      (apiService.verifyCaptcha as jest.Mock).mockImplementationOnce(
        () =>
          new Promise(resolve => {
            finishRetry = () => resolve({ captcha_ticket: 'captcha-ticket' });
          }),
      );
      fireEvent.click(sendCode);
      expect(apiService.verifyCaptcha).toHaveBeenCalledTimes(2);
      expect(mockTrackEvent).not.toHaveBeenCalled();
      if (leave === 'unmount') {
        unmount();
      } else if (leave === 'switch away and back') {
        rerender(
          <VerificationCodeLogin
            mode='email'
            onLoginSuccess={onLoginSuccess}
          />,
        );
        rerender(smsForm);
      } else {
        rerender(
          <VerificationCodeLogin
            mode='phone'
            isActive={false}
            onLoginSuccess={onLoginSuccess}
          />,
        );
        if (leave === 'return from feedback') rerender(smsForm);
      }
      await act(async () => finishRetry());
      expect(mockTrackEvent).not.toHaveBeenCalled();
    },
  );

  test('records a failed retry when the retained CAPTCHA expires', async () => {
    const { captcha, sendCode } = await submitCaptchaWithNetworkFailure();
    (apiService.verifyCaptcha as jest.Mock).mockResolvedValueOnce({
      code: 1010,
    });
    fireEvent.click(sendCode);
    await waitFor(() => expect(captcha).toHaveValue(''));
    expect(mockTrackEvent.mock.calls).toEqual([
      ['learner_sms_captcha_retry_result', { outcome: 'failed' }],
    ]);
    expect(apiService.sendSmsCode).not.toHaveBeenCalled();
    fireEvent.change(captcha, { target: { value: '1111' } });
    fireEvent.click(sendCode);
    await waitFor(() =>
      expect(apiService.sendSmsCode).toHaveBeenCalledTimes(1),
    );
    expect(mockTrackEvent).toHaveBeenCalledTimes(1);
  });

  test.each(['edit', 'refresh'])(
    'excludes a fresh submission after a CAPTCHA %s',
    async action => {
      const { captcha, sendCode } = await submitCaptchaWithNetworkFailure();
      if (action === 'refresh') {
        fireEvent.click(
          screen.getByRole('button', { name: 'module.auth.captchaRefresh' }),
        );
        await waitFor(() => expect(captcha).toBeEnabled());
      } else {
        fireEvent.change(captcha, { target: { value: '1111' } });
      }
      fireEvent.change(captcha, { target: { value: '0000' } });
      fireEvent.click(sendCode);
      await waitFor(() =>
        expect(apiService.sendSmsCode).toHaveBeenCalledTimes(1),
      );
      expect(mockTrackEvent).not.toHaveBeenCalled();
    },
  );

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

  test('refreshes the CAPTCHA after cooldown and resumes an SMS resend only after consent', async () => {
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
      const captcha = screen.getByTestId('captcha-input');
      expect(captcha).toHaveValue('');
      fireEvent.change(captcha, { target: { value: '1111' } });
      fireEvent.click(screen.getByRole('checkbox'));
      const resend = screen.getByRole('button', {
        name: 'module.auth.sendVerificationCode',
      });
      fireEvent.click(resend);
      fireEvent.click(
        screen.getByRole('button', { name: 'module.auth.disagree' }),
      );
      expect(mockTrackEvent).not.toHaveBeenCalled();
      expect(apiService.sendSmsCode).toHaveBeenCalledTimes(1);
      fireEvent.click(resend);
      mockTrackEvent.mockRejectedValueOnce(new Error('Analytics unavailable'));
      await act(async () => {
        fireEvent.click(
          screen.getByRole('button', { name: 'module.auth.agree' }),
        );
      });
      expect(mockTrackEvent.mock.calls).toEqual([
        ['learner_login_code_resend_resumed', { login_method: 'sms' }],
      ]);
      expect(mockTrackEvent.mock.invocationCallOrder[0]).toBeLessThan(
        (apiService.verifyCaptcha as jest.Mock).mock.invocationCallOrder[1],
      );
      expect(apiService.sendSmsCode).toHaveBeenCalledTimes(2);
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

  test('resumes SMS login only after Agree when consent was unchecked', async () => {
    const onLoginSuccess = jest.fn();
    const response = {
      code: 0,
      data: {
        userInfo: { user_id: 'user-1', mobile: '13800138000' },
        token: 'token-1',
      },
    };
    let finishLogin!: (result: typeof response) => void;
    jest.mocked(apiService.smsLogin).mockImplementationOnce(
      () =>
        new Promise(resolve => {
          finishLogin = resolve;
        }),
    );
    render(<PhoneLogin onLoginSuccess={onLoginSuccess} />);
    await waitFor(() => expect(apiService.getCaptcha).toHaveBeenCalled());

    fireEvent.change(screen.getByLabelText('module.auth.phone'), {
      target: { value: '13800138000' },
    });
    fireEvent.change(screen.getByTestId('captcha-input'), {
      target: { value: '0000' },
    });
    const terms = screen.getByRole('checkbox');
    fireEvent.click(terms);
    fireEvent.click(
      screen.getByRole('button', { name: 'module.auth.sendVerificationCode' }),
    );
    const codeInput = screen.getByLabelText('module.auth.smsVerificationCode');
    await waitFor(() => expect(codeInput).toBeEnabled());
    fireEvent.change(codeInput, { target: { value: '1234' } });
    fireEvent.click(terms);
    const loginButton = screen.getByRole('button', {
      name: 'module.auth.submitVerificationCode',
    });
    fireEvent.click(loginButton);
    expect(screen.getByRole('alertdialog')).toBeVisible();
    expect(apiService.smsLogin).not.toHaveBeenCalled();
    expect(mockTrackEvent).not.toHaveBeenCalled();

    fireEvent.click(
      screen.getByRole('button', { name: 'module.auth.disagree' }),
    );
    expect(screen.queryByRole('alertdialog')).not.toBeInTheDocument();
    expect(terms).not.toBeChecked();
    expect(codeInput).toHaveValue('1234');
    expect(apiService.smsLogin).not.toHaveBeenCalled();
    expect(mockTrackEvent).not.toHaveBeenCalled();

    fireEvent.keyDown(codeInput, { key: 'Enter' });
    mockTrackEvent.mockRejectedValueOnce(new Error('Analytics unavailable'));
    fireEvent.click(screen.getByRole('button', { name: 'module.auth.agree' }));
    expect(screen.queryByRole('alertdialog')).not.toBeInTheDocument();
    expect(terms).toBeChecked();
    expect(loginButton).toBeDisabled();
    fireEvent.click(loginButton);
    fireEvent.keyDown(codeInput, { key: 'Enter' });
    expect(apiService.smsLogin).toHaveBeenCalledTimes(1);
    expect(apiService.sendSmsCode).toHaveBeenCalledTimes(1);
    expect(apiService.smsLogin).toHaveBeenCalledWith(
      expect.objectContaining({ mobile: '13800138000', sms_code: '1234' }),
      { skipErrorToast: true },
    );
    expect(mockTrackEvent.mock.calls).toEqual([
      ['learner_login_attempt', { login_method: 'sms' }],
    ]);

    await act(async () => finishLogin(response));

    expect(onLoginSuccess).toHaveBeenCalledWith(response.data.userInfo);
    expect(onLoginSuccess).toHaveBeenCalledTimes(1);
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
      name: 'module.auth.submitVerificationCode',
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
      name: 'module.auth.submitVerificationCode',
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
        'data-failure-category': 'verification',
        title: 'module.auth.failed',
        description: 'module.auth.otpInvalid',
        variant: 'destructive',
      }),
    );
    const otpLabel = screen.getByText('module.auth.smsVerificationCode', {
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
    expect(
      screen.queryByText('module.auth.phoneError'),
    ).not.toBeInTheDocument();
    expect(phone).toHaveAccessibleDescription('+86');

    fireEvent.change(phone, { target: { value: '123' } });
    expect(label).toHaveClass('text-red-500');
    expect(phone).toHaveClass('glow');
    expect(phone).not.toHaveClass('shake');
    expect(phone).toHaveAccessibleDescription('+86 module.auth.phoneError');
    expect(phone).toHaveAttribute('aria-invalid', 'true');
    expect(screen.getByText('module.auth.phoneError')).not.toBeVisible();

    fireEvent.change(phone, { target: { value: '13800138000' } });
    expect(label).not.toHaveClass('text-red-500');
    expect(phone).not.toHaveClass('glow');
    expect(phone).not.toHaveAttribute('aria-invalid');
    expect(
      screen.queryByText('module.auth.phoneError'),
    ).not.toBeInTheDocument();
    expect(phone).toHaveAccessibleDescription('+86');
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
