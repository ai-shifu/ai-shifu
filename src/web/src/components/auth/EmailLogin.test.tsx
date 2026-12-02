import { act, fireEvent, render, screen } from '@testing-library/react';

import apiService from '@/api';
import { useUserStore } from '@/store';
import { EmailLogin } from './EmailLogin';

const mockToast = jest.fn();
const mockTrackEvent = jest.fn();
const mockClearReferralContext = jest.fn();

jest.mock('@/api', () => ({
  __esModule: true,
  default: {
    emailLogin: jest.fn(),
    sendEmailCode: jest.fn(),
  },
}));

jest.mock('@/i18n', () => ({
  __esModule: true,
  default: { language: 'en-US' },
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

jest.mock('@/lib/referral-context', () => ({
  buildReferralLoginPayload: (metadata: object | undefined) => metadata || {},
  clearReferralContext: () => mockClearReferralContext(),
}));

jest.mock('@/store', () => {
  const mockState = {
    login: jest.fn(),
    logout: jest.fn(),
    getToken: jest.fn(() => ''),
  };
  const useUserStoreMock = jest.fn(
    (selector?: (state: typeof mockState) => unknown) =>
      selector ? selector(mockState) : mockState,
  );
  (useUserStoreMock as { getState?: () => typeof mockState }).getState = () =>
    mockState;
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
  }: {
    open: boolean;
    onConfirm: () => void;
  }) =>
    open ? (
      <button
        type='button'
        aria-label='module.auth.agree'
        onClick={onConfirm}
      />
    ) : null,
}));

const mockEmailLogin = apiService.emailLogin as jest.Mock;
const mockSendEmailCode = apiService.sendEmailCode as jest.Mock;
type MockStoreState = {
  login: jest.Mock;
  logout: jest.Mock;
  getToken: jest.Mock;
};

const submitEmail = async () => {
  fireEvent.change(screen.getByLabelText('module.auth.email'), {
    target: { value: 'learner@example.com' },
  });
  fireEvent.click(screen.getByRole('checkbox'));
  await act(async () => {
    fireEvent.click(
      screen.getByRole('button', { name: 'module.auth.sendVerificationCode' }),
    );
  });
  expect(mockSendEmailCode).toHaveBeenCalledWith(
    {
      email: 'learner@example.com',
      language: 'en-US',
    },
    { skipErrorToast: true },
  );
};

describe('EmailLogin', () => {
  beforeEach(() => {
    jest.clearAllMocks();
    mockSendEmailCode.mockResolvedValue({ code: 0, data: { expire_in: 300 } });
    mockEmailLogin.mockResolvedValue({
      code: 0,
      data: {
        userInfo: { user_id: 'user-1', email: 'learner@example.com' },
        token: 'token-1',
      },
    });
    const storeState = (
      useUserStore as unknown as { getState: () => MockStoreState }
    ).getState();
    storeState.login.mockReset().mockResolvedValue(undefined);
    storeState.logout.mockReset().mockResolvedValue(undefined);
    storeState.getToken.mockReset().mockReturnValue('');
  });

  test('shows a disabled login button before sending a code', () => {
    render(<EmailLogin onLoginSuccess={jest.fn()} />);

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

    expect(mockEmailLogin).not.toHaveBeenCalled();
    expect(mockTrackEvent).not.toHaveBeenCalled();
  });

  test('keeps login disabled while sending a code and after delivery fails', async () => {
    let rejectSend!: (error: Error) => void;
    mockSendEmailCode.mockImplementationOnce(
      () =>
        new Promise((_, reject) => {
          rejectSend = reject;
        }),
    );
    render(<EmailLogin onLoginSuccess={jest.fn()} />);

    await submitEmail();
    const loginButton = screen.getByRole('button', {
      name: 'module.auth.submitVerificationCode',
    });
    const codeInput = screen.getByPlaceholderText(
      'module.auth.verificationCodePlaceholder',
    );
    expect(loginButton).toBeDisabled();
    expect(codeInput).toBeDisabled();

    await act(async () => {
      rejectSend(new Error('Email delivery failed'));
    });

    expect(loginButton).toBeVisible();
    expect(loginButton).toBeDisabled();
    expect(codeInput).toBeDisabled();
    fireEvent.click(loginButton);
    fireEvent.keyDown(codeInput, { key: 'Enter' });
    expect(mockEmailLogin).not.toHaveBeenCalled();
    expect(mockTrackEvent).not.toHaveBeenCalled();
  });

  test.each(['click', 'Enter'])(
    'only submits email login with all four code digits via %s',
    async submission => {
      const onLoginSuccess = jest.fn();
      render(<EmailLogin onLoginSuccess={onLoginSuccess} />);
      await submitEmail();

      const loginButton = screen.getByRole('button', {
        name: 'module.auth.submitVerificationCode',
      });
      const codeInput = screen.getByPlaceholderText(
        'module.auth.verificationCodePlaceholder',
      );
      expect(loginButton).toBeDisabled();
      fireEvent.click(loginButton);
      fireEvent.keyDown(codeInput, { key: 'Enter' });
      fireEvent.change(codeInput, { target: { value: '123' } });
      expect(loginButton).toBeDisabled();
      fireEvent.click(loginButton);
      fireEvent.keyDown(codeInput, { key: 'Enter' });
      expect(mockEmailLogin).not.toHaveBeenCalled();
      expect(mockTrackEvent).not.toHaveBeenCalled();

      fireEvent.change(codeInput, { target: { value: '1234' } });
      expect(loginButton).toBeEnabled();
      await act(async () => {
        if (submission === 'Enter') {
          fireEvent.keyDown(codeInput, { key: 'Enter' });
        } else {
          fireEvent.click(loginButton);
        }
      });

      expect(mockEmailLogin).toHaveBeenCalledTimes(1);
      expect(mockEmailLogin).toHaveBeenCalledWith(
        {
          email: 'learner@example.com',
          code: '1234',
          language: 'en-US',
          login_context: undefined,
          course_id: undefined,
        },
        { skipErrorToast: true },
      );
      expect(onLoginSuccess).toHaveBeenCalledTimes(1);
      expect(mockTrackEvent.mock.calls).toEqual([
        ['learner_login_attempt', { login_method: 'email' }],
        ['learner_login_result', { login_method: 'email', outcome: 'success' }],
      ]);
    },
  );

  test('blocks repeated email submission while pending and allows retry after failure', async () => {
    let resolveLogin!: (response: { code: number; message: string }) => void;
    mockEmailLogin.mockImplementationOnce(
      () =>
        new Promise(resolve => {
          resolveLogin = resolve;
        }),
    );
    render(<EmailLogin onLoginSuccess={jest.fn()} />);
    await submitEmail();

    const codeInput = screen.getByPlaceholderText(
      'module.auth.verificationCodePlaceholder',
    );
    const loginButton = screen.getByRole('button', {
      name: 'module.auth.submitVerificationCode',
    });
    fireEvent.change(codeInput, { target: { value: '1234' } });
    fireEvent.click(loginButton);
    expect(loginButton).toBeDisabled();
    fireEvent.click(loginButton);
    fireEvent.keyDown(codeInput, { key: 'Enter' });
    expect(mockEmailLogin).toHaveBeenCalledTimes(1);
    expect(mockTrackEvent.mock.calls).toEqual([
      ['learner_login_attempt', { login_method: 'email' }],
    ]);

    await act(async () => {
      resolveLogin({
        code: 1031,
        message: 'Email code rejected',
      });
    });
    expect(loginButton).toBeEnabled();
    await act(async () => {
      fireEvent.click(loginButton);
    });
    expect(mockEmailLogin).toHaveBeenCalledTimes(2);
  });

  test('highlights an expired email code returned as a request error', async () => {
    mockEmailLogin.mockRejectedValueOnce(
      Object.assign(new Error('Provider response'), { code: 1013 }),
    );
    render(<EmailLogin onLoginSuccess={jest.fn()} />);
    await submitEmail();

    const codeInput = screen.getByLabelText('module.auth.verificationCode');
    fireEvent.change(codeInput, { target: { value: '1234' } });
    await act(async () => {
      fireEvent.keyDown(codeInput, { key: 'Enter' });
    });
    expect(codeInput).toHaveAttribute('aria-invalid', 'true');
    expect(codeInput).toHaveClass('glow', 'shake');
    expect(codeInput).toHaveAccessibleDescription('module.auth.otpExpired');
  });

  test('cleans up the active countdown when unmounted', async () => {
    jest.useFakeTimers();
    try {
      const { unmount } = render(<EmailLogin onLoginSuccess={jest.fn()} />);
      await submitEmail();

      expect(
        screen.getByRole('button', { name: 'module.auth.secondsLater:60' }),
      ).toBeDisabled();
      expect(jest.getTimerCount()).toBe(1);

      unmount();
      expect(jest.getTimerCount()).toBe(0);
    } finally {
      jest.useRealTimers();
    }
  });

  test('uses one tailored toast for a rate-limited resend', async () => {
    mockSendEmailCode.mockResolvedValue({
      code: 1033,
      message: 'private backend detail',
    });
    render(<EmailLogin onLoginSuccess={jest.fn()} />);

    await submitEmail();

    expect(mockToast).toHaveBeenCalledTimes(1);
    expect(mockToast).toHaveBeenCalledWith({
      title: 'module.auth.checkYourEmail',
      description: 'server.user.emailSendTooFrequent',
    });
  });

  test('trims a pasted email before validation and submission', async () => {
    render(<EmailLogin onLoginSuccess={jest.fn()} />);

    fireEvent.change(screen.getByLabelText('module.auth.email'), {
      target: { value: '  learner@example.com  ' },
    });
    expect(
      screen.queryByText('module.auth.emailError'),
    ).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole('checkbox'));
    await act(async () => {
      fireEvent.click(
        screen.getByRole('button', {
          name: 'module.auth.sendVerificationCode',
        }),
      );
    });

    expect(mockSendEmailCode).toHaveBeenCalledWith(
      {
        email: 'learner@example.com',
        language: 'en-US',
      },
      { skipErrorToast: true },
    );
    expect(screen.getByLabelText('module.auth.email')).toHaveValue(
      'learner@example.com',
    );
  });

  test('allows correction after cooldown and clears the stale code', async () => {
    jest.useFakeTimers();
    try {
      render(<EmailLogin onLoginSuccess={jest.fn()} />);
      await submitEmail();

      const codeInput = screen.getByPlaceholderText(
        'module.auth.verificationCodePlaceholder',
      );
      fireEvent.change(codeInput, { target: { value: '12341234' } });
      expect(codeInput).toHaveValue('1234');

      for (let second = 0; second < 60; second += 1) {
        await act(async () => {
          jest.advanceTimersByTime(1000);
        });
      }

      const emailInput = screen.getByLabelText('module.auth.email');
      expect(emailInput).toBeEnabled();
      fireEvent.change(emailInput, {
        target: { value: 'corrected@example.com' },
      });

      expect(codeInput).toBeDisabled();
      expect(codeInput).toHaveValue('');
      const loginButton = screen.getByRole('button', {
        name: 'module.auth.submitVerificationCode',
      });
      expect(loginButton).toBeVisible();
      expect(loginButton).toBeDisabled();
      fireEvent.click(loginButton);
      fireEvent.keyDown(codeInput, { key: 'Enter' });
      expect(mockEmailLogin).not.toHaveBeenCalled();
      expect(mockTrackEvent).not.toHaveBeenCalled();
    } finally {
      jest.useRealTimers();
    }
  });

  test('resumes a pending resend after terms are accepted when the code field is already shown', async () => {
    jest.useFakeTimers();
    try {
      render(<EmailLogin onLoginSuccess={jest.fn()} />);
      await submitEmail();
      expect(mockSendEmailCode).toHaveBeenCalledTimes(1);

      fireEvent.click(screen.getByRole('checkbox'));
      for (let second = 0; second < 60; second += 1) {
        await act(async () => {
          jest.advanceTimersByTime(1000);
        });
      }

      const resend = screen.getByRole('button', {
        name: 'module.auth.sendVerificationCode',
      });
      expect(resend).toBeEnabled();
      fireEvent.click(resend);
      expect(mockSendEmailCode).toHaveBeenCalledTimes(1);
      expect(
        screen.getByRole('button', { name: 'module.auth.agree' }),
      ).toBeVisible();

      expect(mockTrackEvent).not.toHaveBeenCalled();
      await act(async () => {
        fireEvent.click(
          screen.getByRole('button', { name: 'module.auth.agree' }),
        );
      });

      expect(mockTrackEvent.mock.calls).toEqual([
        ['learner_login_code_resend_resumed', { login_method: 'email' }],
      ]);
      expect(mockSendEmailCode).toHaveBeenCalledTimes(2);
      expect(mockSendEmailCode).toHaveBeenLastCalledWith(
        {
          email: 'learner@example.com',
          language: 'en-US',
        },
        { skipErrorToast: true },
      );
      expect(screen.getByRole('checkbox')).toBeChecked();
    } finally {
      jest.useRealTimers();
    }
  });
});
