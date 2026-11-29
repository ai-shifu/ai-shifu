import {
  act,
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from '@testing-library/react';

import { PhoneLogin } from './PhoneLogin';
import apiService from '@/api';
import i18n from '@/i18n';
import { tracking } from '@/lib/tracking';
import { useUserStore } from '@/store';

const mockToast = jest.fn();
const mockTrackEvent = jest.mocked(tracking);
const mockTermsAgreeLabel = 'module.auth.agree';
const mockTermsCancelLabel = 'module.auth.disagree';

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

jest.mock('@/lib/tracking', () => ({ tracking: jest.fn() }));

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
  TermsConfirmDialog: ({
    open,
    onConfirm,
    onCancel,
  }: {
    open: boolean;
    onConfirm: () => void;
    onCancel: () => void;
  }) =>
    open && (
      <div role='alertdialog'>
        <button onClick={onConfirm}>{mockTermsAgreeLabel}</button>
        <button onClick={onCancel}>{mockTermsCancelLabel}</button>
      </div>
    ),
}));

const sendCodeButton = () =>
  screen.getByRole('button', { name: 'module.auth.sendVerificationCode' });

const openCaptcha = () => {
  fireEvent.click(sendCodeButton());
  return within(
    screen.getByRole('dialog', { name: 'module.auth.captchaDialogTitle' }),
  );
};

const fillValidPhone = () => {
  fireEvent.change(screen.getByLabelText('module.auth.phone'), {
    target: { value: '13800138000' },
  });
};

const requestSmsCode = async () => {
  fillValidPhone();
  fireEvent.click(screen.getByRole('checkbox'));
  const dialog = openCaptcha();
  const input = dialog.getByTestId('captcha-input');
  await waitFor(() => expect(input).toBeEnabled());
  fireEvent.change(input, { target: { value: '0000' } });
  fireEvent.click(
    dialog.getByRole('button', { name: 'module.auth.captchaContinue' }),
  );
};

describe('PhoneLogin captcha flow', () => {
  beforeEach(() => {
    jest.clearAllMocks();
    mockTrackEvent.mockReset().mockResolvedValue(undefined);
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

  test('shows the calling code only outside the Chinese interface', () => {
    const { rerender } = render(<PhoneLogin onLoginSuccess={jest.fn()} />);
    const phone = screen.getByLabelText('module.auth.phone');
    expect(phone).toHaveAccessibleDescription('+86');
    fillValidPhone();

    const language = jest.replaceProperty(i18n, 'language', 'zh-CN');
    try {
      rerender(<PhoneLogin onLoginSuccess={jest.fn()} />);
      expect(screen.queryByText('+86')).not.toBeInTheDocument();
      expect(phone).not.toHaveAttribute('aria-describedby');
      expect(phone).toHaveValue('13800138000');
      expect(
        screen.getByLabelText('module.auth.smsVerificationCode'),
      ).toHaveAttribute(
        'placeholder',
        'module.auth.verificationCodePlaceholder',
      );
    } finally {
      language.restore();
    }
  });

  test('shows a disabled login button before sending a code', async () => {
    render(<PhoneLogin onLoginSuccess={jest.fn()} />);
    expect(apiService.getCaptcha).not.toHaveBeenCalled();

    const loginButton = screen.getByRole('button', {
      name: 'module.auth.submitVerificationCode',
    });
    expect(loginButton).toBeVisible();
    expect(loginButton).toBeDisabled();
    fireEvent.click(loginButton);
    fireEvent.keyDown(
      screen.getByPlaceholderText('module.auth.verificationCodePlaceholder'),
      { key: 'Enter' },
    );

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
    await requestSmsCode();
    await waitFor(() => expect(apiService.sendSmsCode).toHaveBeenCalled());

    const loginButton = screen.getByText('module.auth.submitVerificationCode');
    const codeInput = screen.getByPlaceholderText(
      'module.auth.verificationCodePlaceholder',
    );
    expect(loginButton).toBeDisabled();
    expect(codeInput).toBeDisabled();

    await act(async () => {
      rejectSend(new Error('SMS delivery failed'));
    });

    expect(screen.getByRole('dialog')).toBeVisible();
    expect(apiService.getCaptcha).toHaveBeenCalledTimes(2);
    fireEvent.click(screen.getByRole('button', { name: 'common.core.cancel' }));
    expect(loginButton).toBeVisible();
    expect(loginButton).toBeDisabled();
    expect(codeInput).toBeDisabled();
    fireEvent.click(loginButton);
    fireEvent.keyDown(codeInput, { key: 'Enter' });
    expect(apiService.smsLogin).not.toHaveBeenCalled();
    expect(mockTrackEvent.mock.calls).toEqual([
      ['learner_sms_captcha_open', {}],
    ]);
  });

  test('discards a verification that finishes after the dialog is cancelled and reopened', async () => {
    let finishVerification!: (ticket: { captcha_ticket: string }) => void;
    (apiService.verifyCaptcha as jest.Mock).mockImplementationOnce(
      () =>
        new Promise(resolve => {
          finishVerification = resolve;
        }),
    );
    render(<PhoneLogin onLoginSuccess={jest.fn()} />);
    await requestSmsCode();
    fireEvent.click(screen.getByRole('button', { name: 'common.core.cancel' }));
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    openCaptcha();

    await act(async () => {
      finishVerification({ captcha_ticket: 'cancelled-ticket' });
    });

    expect(screen.getByRole('dialog')).toBeVisible();
    expect(apiService.sendSmsCode).not.toHaveBeenCalled();
    expect(apiService.getCaptcha).toHaveBeenCalledTimes(2);
  });

  test('allows Escape while SMS delivery is pending and starts the cooldown when it succeeds', async () => {
    let finishDelivery!: (response: { code: number }) => void;
    (apiService.sendSmsCode as jest.Mock).mockImplementationOnce(
      () =>
        new Promise(resolve => {
          finishDelivery = resolve;
        }),
    );
    render(<PhoneLogin onLoginSuccess={jest.fn()} />);
    const sendButton = sendCodeButton();
    await requestSmsCode();
    await waitFor(() => expect(apiService.sendSmsCode).toHaveBeenCalled());
    fireEvent.keyDown(screen.getByRole('dialog'), { key: 'Escape' });
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    expect(sendButton).toBeDisabled();
    const codeLabel = screen.getByText('module.auth.smsVerificationCode');
    await waitFor(() => expect(codeLabel).toHaveFocus());
    fireEvent.click(sendButton);
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();

    await act(async () => {
      finishDelivery({ code: 0 });
    });

    expect(
      screen.getByLabelText('module.auth.smsVerificationCode'),
    ).toBeEnabled();
    expect(
      screen.getByRole('button', { name: /module.auth.secondsLater/ }),
    ).toBeDisabled();
    expect(apiService.sendSmsCode).toHaveBeenCalledTimes(1);
    expect(codeLabel).toHaveFocus();
  });

  test('exchanges captcha for ticket before sending SMS', async () => {
    render(<PhoneLogin onLoginSuccess={jest.fn()} />);

    await requestSmsCode();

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

  test('refreshes captcha and clears input after verification failure', async () => {
    (apiService.verifyCaptcha as jest.Mock).mockRejectedValue(
      new Error('Image captcha is incorrect'),
    );

    render(<PhoneLogin onLoginSuccess={jest.fn()} />);

    await requestSmsCode();

    await waitFor(() =>
      expect(mockToast).toHaveBeenCalledWith({
        title: 'module.auth.captchaVerifyFailed',
        description: 'Image captcha is incorrect',
        variant: 'destructive',
      }),
    );
    await waitFor(() =>
      expect(screen.getByTestId('captcha-input')).toHaveValue(''),
    );
    expect(apiService.getCaptcha).toHaveBeenCalledTimes(2);
    expect(apiService.sendSmsCode).not.toHaveBeenCalled();
    expect(mockTrackEvent.mock.calls).toEqual([
      ['learner_sms_captcha_open', {}],
    ]);
  });

  test('closes the captcha dialog and focuses the SMS code after sending', async () => {
    render(<PhoneLogin onLoginSuccess={jest.fn()} />);

    await requestSmsCode();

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
    await waitFor(() =>
      expect(screen.queryByRole('dialog')).not.toBeInTheDocument(),
    );
    await waitFor(() =>
      expect(
        screen.getByPlaceholderText('module.auth.verificationCodePlaceholder'),
      ).toHaveFocus(),
    );
    expect(apiService.getCaptcha).toHaveBeenCalledTimes(1);
  });

  test('loads a fresh captcha on the next send request after cooldown', async () => {
    jest.useFakeTimers();
    try {
      render(<PhoneLogin onLoginSuccess={jest.fn()} />);
      await requestSmsCode();
      await waitFor(() => expect(apiService.sendSmsCode).toHaveBeenCalled());

      for (let second = 0; second < 60; second += 1) {
        await act(async () => {
          jest.advanceTimersByTime(1000);
        });
      }

      expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
      expect(apiService.getCaptcha).toHaveBeenCalledTimes(1);
      const dialog = openCaptcha();
      const input = dialog.getByTestId('captcha-input');
      await waitFor(() => expect(input).toBeEnabled());
      expect(input).toHaveValue('');
      expect(apiService.getCaptcha).toHaveBeenCalledTimes(2);
      expect(mockTrackEvent.mock.calls).toEqual([
        ['learner_sms_captcha_open', {}],
        ['learner_sms_captcha_open', {}],
      ]);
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

    await requestSmsCode();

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
      ['learner_sms_captcha_open', {}],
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

    await requestSmsCode();

    const otpInput = screen.getByPlaceholderText(
      'module.auth.verificationCodePlaceholder',
    );
    await waitFor(() => expect(otpInput).toBeEnabled());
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

    await requestSmsCode();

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
    expect(mockTrackEvent.mock.calls).toEqual([
      ['learner_sms_captcha_open', {}],
    ]);

    fireEvent.change(codeInput, { target: { value: '1234' } });
    expect(loginButton).toBeEnabled();
    await act(async () => {
      fireEvent.click(loginButton);
    });
    expect(apiService.smsLogin).toHaveBeenCalledTimes(1);
    expect(mockTrackEvent.mock.calls).toEqual([
      ['learner_sms_captcha_open', {}],
      ['learner_login_attempt', { login_method: 'sms' }],
      ['learner_login_result', { login_method: 'sms', outcome: 'success' }],
    ]);
  });

  test('blocks login by click and Enter when the phone becomes empty or invalid', async () => {
    render(<PhoneLogin onLoginSuccess={jest.fn()} />);
    const phoneInput = screen.getByLabelText('module.auth.phone');
    await requestSmsCode();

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
    expect(mockTrackEvent.mock.calls).toEqual([
      ['learner_sms_captcha_open', {}],
    ]);
    fireEvent.change(phoneInput, { target: { value: '13800138000' } });
    expect(loginButton).toBeEnabled();
  });

  test('uses localized copy for incorrect SMS code errors', async () => {
    (apiService.smsLogin as jest.Mock).mockResolvedValue({
      code: 1014,
      message: 'SMS Verification Code Error',
    });

    render(<PhoneLogin onLoginSuccess={jest.fn()} />);

    await requestSmsCode();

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
  });

  test('loads captcha only on an eligible click and never sends an unsolved challenge', async () => {
    render(<PhoneLogin onLoginSuccess={jest.fn()} />);
    expect(sendCodeButton()).toBeDisabled();
    expect(screen.queryByTestId('captcha-input')).not.toBeInTheDocument();

    fireEvent.change(screen.getByLabelText('module.auth.phone'), {
      target: { value: 'invalid' },
    });
    fireEvent.click(sendCodeButton());
    expect(apiService.getCaptcha).not.toHaveBeenCalled();
    expect(mockTrackEvent).not.toHaveBeenCalled();

    fillValidPhone();
    fireEvent.click(screen.getByRole('checkbox'));
    const pageSendButton = sendCodeButton();
    const dialog = openCaptcha();
    await waitFor(() =>
      expect(dialog.getByTestId('captcha-input')).toBeEnabled(),
    );

    const dialogSendButton = dialog.getByRole('button', {
      name: 'module.auth.captchaContinue',
    });
    expect(dialogSendButton).toBeDisabled();
    fireEvent.click(pageSendButton);
    fireEvent.click(dialogSendButton);
    expect(apiService.getCaptcha).toHaveBeenCalledTimes(1);
    expect(apiService.verifyCaptcha).not.toHaveBeenCalled();
    expect(apiService.sendSmsCode).not.toHaveBeenCalled();
    expect(mockTrackEvent.mock.calls).toEqual([
      ['learner_sms_captcha_open', {}],
    ]);

    fireEvent.click(dialog.getByRole('button', { name: 'common.core.cancel' }));
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    await waitFor(() => expect(pageSendButton).toHaveFocus());
  });

  test('opens captcha after confirming terms and leaves it hidden after cancelling terms', async () => {
    render(<PhoneLogin onLoginSuccess={jest.fn()} />);
    fillValidPhone();
    fireEvent.click(sendCodeButton());
    fireEvent.click(screen.getByRole('button', { name: mockTermsCancelLabel }));
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    expect(apiService.getCaptcha).not.toHaveBeenCalled();
    expect(mockTrackEvent).not.toHaveBeenCalled();

    fireEvent.click(sendCodeButton());
    fireEvent.click(screen.getByRole('button', { name: mockTermsAgreeLabel }));
    await waitFor(() =>
      expect(screen.getByTestId('captcha-input')).toBeEnabled(),
    );
    expect(apiService.getCaptcha).toHaveBeenCalledTimes(1);
    expect(apiService.sendSmsCode).not.toHaveBeenCalled();
    expect(mockTrackEvent.mock.calls).toEqual([
      ['learner_sms_captcha_open', {}],
    ]);
  });

  test.each(['throws', 'rejects'])(
    'sends SMS when tracking %s',
    async failure => {
      const error = new Error('tracking unavailable');
      if (failure === 'throws') {
        mockTrackEvent.mockImplementationOnce(() => {
          throw error;
        });
      } else {
        mockTrackEvent.mockRejectedValueOnce(error);
      }
      render(<PhoneLogin onLoginSuccess={jest.fn()} />);
      await requestSmsCode();

      await waitFor(() =>
        expect(apiService.sendSmsCode).toHaveBeenCalledTimes(1),
      );
      expect(mockTrackEvent.mock.calls).toEqual([
        ['learner_sms_captcha_open', {}],
      ]);
    },
  );

  test('keeps the phone editable during the SMS cooldown', async () => {
    render(<PhoneLogin onLoginSuccess={jest.fn()} />);

    const phoneInput = screen.getByLabelText('module.auth.phone');
    await requestSmsCode();

    await waitFor(() => expect(apiService.sendSmsCode).toHaveBeenCalled());
    expect(phoneInput).toBeEnabled();
  });

  test('uses one tailored toast for an SMS rate limit', async () => {
    (apiService.sendSmsCode as jest.Mock).mockResolvedValue({
      code: 1012,
      message: 'private backend detail',
    });
    render(<PhoneLogin onLoginSuccess={jest.fn()} />);

    await requestSmsCode();

    await waitFor(() => expect(mockToast).toHaveBeenCalledTimes(1));
    expect(mockToast).toHaveBeenCalledWith({
      title: 'module.auth.checkYourSms',
      description: 'server.user.smsSendTooFrequent',
    });
  });
});
