import React from 'react';
import {
  act,
  fireEvent,
  render,
  screen,
  waitFor,
} from '@testing-library/react';

import apiService from '@/api';
import PasswordModal from './PasswordModal';

const mockToast = jest.fn();
const mockTrackEvent = jest.fn();
let mockIdentityGeneration = 0;
const mockUserStoreState = {
  userInfo: { user_id: 'self', mobile: '', email: '', has_password: true },
  isLoggedIn: true,
  clearRevokedSession: jest.fn(),
  getToken: jest.fn(() => 'submitted-session'),
};
const api = jest.mocked(apiService);
const PHONE = '13800000000';
const EMAIL = 'learner@example.com';
const CODE = '2468';
const smsRequest = {
  expected_user_id: 'self',
  expected_mobile: PHONE,
  language: 'en-US',
};

// Disposable fixture values are generated per run so secret scanners never
// mistake them for a committed credential.
const makeFixtureValue = (suffix: number) =>
  ['Fx', Math.random().toString(36).slice(2, 10), suffix].join('');
const CURRENT_ENTRY = makeFixtureValue(1);
const NEXT_ENTRY = makeFixtureValue(2);

jest.mock('react-i18next', () => ({
  useTranslation: () => ({ t: (key: string) => key }),
}));

jest.mock('@/i18n', () => ({
  __esModule: true,
  default: { language: 'en-US' },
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

jest.mock('@/hooks/use-tracking', () => ({
  EVENT_NAMES: jest.requireActual('@/lib/tracking').EVENT_NAMES,
  useTracking: () => ({ trackEvent: mockTrackEvent }),
}));

jest.mock('@/lib/tracking', () => ({
  ...jest.requireActual('@/lib/tracking'),
  getTrackingIdentityGeneration: () => mockIdentityGeneration,
}));

jest.mock('@/api', () => ({
  __esModule: true,
  default: {
    getCaptcha: jest.fn(),
    verifyCaptcha: jest.fn(),
    sendSmsCode: jest.fn(),
    sendPasswordSmsCode: jest.fn(),
    sendEmailCode: jest.fn(),
    changePassword: jest.fn(),
    resetPassword: jest.fn(),
    setPassword: jest.fn(),
  },
}));

const renderModal = ({ mobile = '', email = '' } = {}) => {
  mockUserStoreState.userInfo = {
    ...mockUserStoreState.userInfo,
    mobile,
    email,
  };
  const onClose = jest.fn();
  const modal = (open: boolean) => (
    <PasswordModal
      mode='change'
      open={open}
      onClose={onClose}
    />
  );
  const { rerender } = render(modal(true));
  return { onClose, setOpen: (open: boolean) => rerender(modal(open)) };
};

const field = (name: string) =>
  screen.getByLabelText(`module.settings.${name}`);
const button = (name: string) =>
  screen.getByRole('button', { name: `module.settings.${name}` });
const fill = (name: string, value: string) =>
  fireEvent.change(field(name), { target: { value } });
const fillNewPassword = (next = NEXT_ENTRY, confirm = next) => {
  fill('newPassword', next);
  fill('confirmPassword', confirm);
};
const submit = () => fireEvent.click(button('changePassword'));

const expectSessionPreserved = () => {
  expect(mockUserStoreState.clearRevokedSession).not.toHaveBeenCalled();
  expect(window.location.replace).not.toHaveBeenCalled();
  expect(mockToast).not.toHaveBeenCalledWith({
    title: 'module.settings.passwordResetSuccess',
  });
};

const expectReturnToLogin = async () => {
  await waitFor(() => expect(window.location.replace).toHaveBeenCalledTimes(1));
  expect(window.location.replace).toHaveBeenCalledWith(
    expect.stringMatching(/^\/login\?redirect=/),
  );
  expect(mockToast).toHaveBeenCalledWith({
    title: 'module.settings.passwordResetSuccess',
  });
  expect(mockUserStoreState.clearRevokedSession).toHaveBeenCalledTimes(1);
  expect(mockUserStoreState.clearRevokedSession).toHaveBeenCalledWith(
    'submitted-session',
  );
  expect(mockTrackEvent.mock.invocationCallOrder.at(-1)).toBeLessThan(
    mockUserStoreState.clearRevokedSession.mock.invocationCallOrder[0],
  );
};

const verificationEvents = (
  method: string,
  action: string,
  result = 'success',
) => [
  ['user_password_verification_attempt', { action, method }],
  ['user_password_verification_result', { action, method, result }],
];

const requestSmsChallenge = async () => {
  api.sendPasswordSmsCode.mockResolvedValueOnce({ captcha_required: true });
  fireEvent.click(button('sendCode'));
  const captcha = await screen.findByLabelText('module.auth.captchaPrompt');
  await waitFor(() => expect(captcha).toBeEnabled());
  return captcha;
};

describe('Change password', () => {
  beforeEach(() => {
    jest.clearAllMocks();
    mockUserStoreState.isLoggedIn = true;
    mockUserStoreState.userInfo.user_id = 'self';
    mockIdentityGeneration = 0;
    mockTrackEvent.mockResolvedValue(undefined);
    mockUserStoreState.getToken.mockReturnValue('submitted-session');
    mockUserStoreState.clearRevokedSession.mockReset().mockReturnValue(true);
    api.changePassword.mockResolvedValue({ success: true });
    api.resetPassword.mockResolvedValue({ success: true });
    api.sendEmailCode.mockResolvedValue({ expire_in: 60 });
    api.sendPasswordSmsCode.mockReset().mockResolvedValue({
      captcha_required: false,
      expire_in: 60,
    });
    api.getCaptcha.mockResolvedValue({
      captcha_id: 'challenge',
      image: 'data:image/png;base64,abc',
      expires_in: 300,
    });
    api.verifyCaptcha.mockResolvedValue({ captcha_ticket: 'ticket' });
  });

  afterEach(() => {
    expect(api.setPassword).not.toHaveBeenCalled();
    expect(api.sendSmsCode).not.toHaveBeenCalled();
    const events = JSON.stringify(mockTrackEvent.mock.calls);
    for (const value of [
      PHONE,
      EMAIL,
      CODE,
      'self',
      'ticket',
      '1234',
      'challenge',
      'session',
      CURRENT_ENTRY,
      NEXT_ENTRY,
      'invalid credentials',
    ]) {
      expect(events).not.toContain(value);
    }
  });

  it('excludes guests from the form and its verification events', () => {
    mockUserStoreState.isLoggedIn = false;
    renderModal({ mobile: PHONE });
    expect(screen.queryByRole('dialog')).toBeNull();
    expect(api.getCaptcha).not.toHaveBeenCalled();
    expect(mockTrackEvent).not.toHaveBeenCalled();
  });

  it.each([
    ['no contacts', 'self', ' ', ' '],
    ['no account ID', '', PHONE, EMAIL],
  ])(
    'warns and returns to login after a current-password change with %s',
    async (_, userId, mobile, email) => {
      mockUserStoreState.userInfo.user_id = userId;
      const { onClose } = renderModal({ mobile, email });
      expect(screen.queryByText('module.settings.verifyByCode')).toBeNull();
      expect(
        screen.getByText('module.settings.passwordResetNotice'),
      ).toBeVisible();
      expect(api.getCaptcha).not.toHaveBeenCalled();
      fill('currentPassword', CURRENT_ENTRY);
      fillNewPassword();
      submit();

      expectSessionPreserved();
      await expectReturnToLogin();
      expect(onClose).toHaveBeenCalledTimes(1);
      expect(api.changePassword).toHaveBeenCalledTimes(1);
      expect(api.changePassword).toHaveBeenCalledWith({
        ...(userId ? { expected_user_id: userId } : {}),
        old_password: CURRENT_ENTRY,
        new_password: NEXT_ENTRY,
      });
      expect(mockTrackEvent.mock.calls).toEqual([
        ...verificationEvents('current_password', 'change_password'),
        ['user_password_change_result', { result: 'success' }],
      ]);
      expect(api.resetPassword).not.toHaveBeenCalled();
    },
  );

  it('requires proof, a strong password and matching confirmation before tracking or submitting', () => {
    renderModal({ email: EMAIL });
    fillNewPassword();
    expect(button('changePassword')).toBeDisabled();
    fill('verificationCode', CODE);
    // Seven code points, even though the emoji takes two UTF-16 units.
    fillNewPassword('short1🙂');
    submit();
    expect(
      screen.getByText('module.auth.passwordTooShort'),
    ).toBeInTheDocument();

    fireEvent.click(button('verifyByPassword'));
    expect(button('changePassword')).toBeDisabled();
    fill('currentPassword', CURRENT_ENTRY);
    fillNewPassword(NEXT_ENTRY, CURRENT_ENTRY);
    submit();
    expect(
      screen.getByText('module.settings.passwordMismatch'),
    ).toBeInTheDocument();
    expect(api.changePassword).not.toHaveBeenCalled();
    expect(api.resetPassword).not.toHaveBeenCalled();
    expect(mockTrackEvent).not.toHaveBeenCalled();
    expectSessionPreserved();
  });

  it('requests an SMS for the signed-in account without a CAPTCHA and signs out after reset', async () => {
    renderModal({ mobile: PHONE, email: EMAIL });
    expect(field('phone')).toHaveValue(PHONE);
    expect(field('phone')).toHaveAttribute('readonly');
    expect(
      screen.getByText('module.settings.passwordResetNotice'),
    ).toBeVisible();
    expect(
      screen.queryByLabelText('module.settings.currentPassword'),
    ).toBeNull();
    expect(screen.queryByTestId('captcha-input')).toBeNull();
    expect(mockTrackEvent).not.toHaveBeenCalled();
    const send = button('sendCode');
    fireEvent.click(send);
    fireEvent.click(send);
    expect(api.sendPasswordSmsCode.mock.calls).toStrictEqual([[smsRequest]]);
    expect(mockTrackEvent).toHaveBeenCalledTimes(1);
    await waitFor(() => expect(button('resendCountdown')).toBeDisabled());
    expect(api.getCaptcha).not.toHaveBeenCalled();
    expect(api.verifyCaptcha).not.toHaveBeenCalled();
    expect(api.sendEmailCode).not.toHaveBeenCalled();
    expect(mockTrackEvent.mock.calls).toEqual(
      verificationEvents('phone', 'send_code'),
    );
    expect(mockTrackEvent.mock.invocationCallOrder[0]).toBeLessThan(
      api.sendPasswordSmsCode.mock.invocationCallOrder[0],
    );
    fill('verificationCode', CODE);
    fillNewPassword();
    submit();
    submit();
    expect(api.resetPassword).toHaveBeenCalledTimes(1);
    expect(api.resetPassword).toHaveBeenCalledWith({
      identifier: PHONE,
      code: CODE,
      new_password: NEXT_ENTRY,
      expected_user_id: 'self',
    });
    expect(mockTrackEvent).toHaveBeenCalledTimes(3);
    expectSessionPreserved();
    await expectReturnToLogin();
    expect(mockTrackEvent.mock.calls).toEqual([
      ...verificationEvents('phone', 'send_code'),
      ...verificationEvents('phone', 'change_password'),
    ]);
    expect(api.changePassword).not.toHaveBeenCalled();
  });

  it('prompts only on demand and sends the ticket only after a user retries', async () => {
    mockTrackEvent
      .mockImplementationOnce(() => {
        throw new Error('analytics unavailable');
      })
      .mockRejectedValue(new Error('unavailable'));
    renderModal({ mobile: PHONE });
    const captcha = await requestSmsChallenge();
    expect(api.getCaptcha).toHaveBeenCalledTimes(1);
    expect(api.sendPasswordSmsCode.mock.calls).toStrictEqual([[smsRequest]]);
    expect(mockToast.mock.calls).toEqual([
      [{ title: 'module.auth.captchaRequired' }],
    ]);
    expect(button('sendCode')).toBeDisabled();
    expect(mockTrackEvent.mock.calls).toEqual(
      verificationEvents('phone', 'send_code', 'captcha_required'),
    );

    fireEvent.change(captcha, { target: { value: '1234' } });
    fireEvent.click(button('sendCode'));
    expect(api.verifyCaptcha).toHaveBeenCalledTimes(1);
    expect(mockTrackEvent).toHaveBeenCalledTimes(2);
    await waitFor(() => expect(button('resendCountdown')).toBeDisabled());
    expect(screen.queryByTestId('captcha-input')).toBeNull();
    expect(api.sendPasswordSmsCode.mock.calls).toStrictEqual([
      [smsRequest],
      [{ ...smsRequest, captcha_ticket: 'ticket' }],
    ]);
    expect(mockToast).toHaveBeenLastCalledWith({
      title: 'module.auth.sendSuccess',
      description: 'module.settings.codeSent',
    });
    expect(mockTrackEvent.mock.calls).toEqual([
      ...verificationEvents('phone', 'send_code', 'captcha_required'),
      ...verificationEvents('phone', 'send_code'),
    ]);
    expect(mockTrackEvent.mock.invocationCallOrder[2]).toBeLessThan(
      api.sendPasswordSmsCode.mock.invocationCallOrder[1],
    );
  });

  it('does not prefetch an image or block retries after ordinary SMS errors', async () => {
    api.sendPasswordSmsCode.mockRejectedValueOnce(
      new Error('invalid credentials'),
    );
    renderModal({ mobile: PHONE });
    fireEvent.click(button('sendCode'));
    await waitFor(() => expect(button('sendCode')).toBeEnabled());
    expect(api.getCaptcha).not.toHaveBeenCalled();
    expect(mockToast).not.toHaveBeenCalled();
    fireEvent.click(button('sendCode'));
    await waitFor(() => expect(button('resendCountdown')).toBeDisabled());
    expect(api.sendPasswordSmsCode.mock.calls).toStrictEqual([
      [smsRequest],
      [smsRequest],
    ]);
    expect(mockTrackEvent.mock.calls).toEqual([
      ...verificationEvents('phone', 'send_code', 'failed'),
      ...verificationEvents('phone', 'send_code'),
    ]);
  });

  it('does not send or count a retry when image verification fails', async () => {
    api.verifyCaptcha.mockRejectedValueOnce(
      Object.assign(new Error('invalid credentials'), { code: 1009 }),
    );
    renderModal({ mobile: PHONE });
    const captcha = await requestSmsChallenge();
    fireEvent.change(captcha, { target: { value: '1234' } });
    fireEvent.click(button('sendCode'));
    await waitFor(() => expect(captcha).toHaveValue(''));
    expect(mockToast).toHaveBeenCalledWith(
      expect.objectContaining({ title: 'server.user.checkCodeError' }),
    );
    expect(api.getCaptcha).toHaveBeenCalledTimes(2);
    expect(api.sendPasswordSmsCode).toHaveBeenCalledTimes(1);
    expect(mockTrackEvent.mock.calls).toEqual(
      verificationEvents('phone', 'send_code', 'captcha_required'),
    );
  });

  it('refreshes the image after a ticketed SMS request fails', async () => {
    renderModal({ mobile: PHONE });
    const captcha = await requestSmsChallenge();
    api.sendPasswordSmsCode.mockRejectedValueOnce(
      new Error('invalid credentials'),
    );
    fireEvent.change(captcha, { target: { value: '1234' } });
    fireEvent.click(button('sendCode'));
    await waitFor(() => expect(captcha).toHaveValue(''));
    expect(button('sendCode')).toBeDisabled();
    expect(api.getCaptcha).toHaveBeenCalledTimes(2);
    expect(mockTrackEvent.mock.calls).toEqual([
      ...verificationEvents('phone', 'send_code', 'captcha_required'),
      ...verificationEvents('phone', 'send_code', 'failed'),
    ]);
  });

  it('keeps the SMS cooldown while allowing email delivery', async () => {
    renderModal({ mobile: PHONE, email: EMAIL });
    fireEvent.click(button('sendCode'));
    await waitFor(() => expect(button('resendCountdown')).toBeDisabled());

    fireEvent.click(button('verifyByEmail'));
    expect(button('sendCode')).toBeEnabled();
    fireEvent.click(button('verifyByPhone'));
    expect(button('resendCountdown')).toBeDisabled();
    expect(api.getCaptcha).not.toHaveBeenCalled();
    fireEvent.click(button('verifyByEmail'));
    fireEvent.click(button('sendCode'));
    await waitFor(() => expect(button('resendCountdown')).toBeDisabled());
    expect(api.sendPasswordSmsCode).toHaveBeenCalledTimes(1);
    expect(api.sendEmailCode).toHaveBeenCalledTimes(1);
  });

  it('does not prompt or load an image for a challenge received after close', async () => {
    let finish!: () => void;
    api.sendPasswordSmsCode.mockReturnValueOnce(
      new Promise(resolve => {
        finish = () => resolve({ captcha_required: true });
      }),
    );
    const { setOpen } = renderModal({ mobile: PHONE });
    fireEvent.click(button('sendCode'));
    setOpen(false);
    await act(async () => finish());
    expect(api.getCaptcha).not.toHaveBeenCalled();
    expect(mockToast).not.toHaveBeenCalled();
    expect(mockTrackEvent.mock.calls).toEqual(
      verificationEvents('phone', 'send_code', 'captcha_required'),
    );
  });

  it('discards a CAPTCHA ticket that arrives after close', async () => {
    let finish!: () => void;
    api.verifyCaptcha.mockReturnValueOnce(
      new Promise(resolve => {
        finish = () => resolve({ captcha_ticket: 'ticket' });
      }),
    );
    const { setOpen } = renderModal({ mobile: PHONE });
    const captcha = await requestSmsChallenge();
    fireEvent.change(captcha, { target: { value: '1234' } });
    fireEvent.click(button('sendCode'));
    expect(api.verifyCaptcha).toHaveBeenCalledTimes(1);
    setOpen(false);
    await act(async () => finish());
    expect(api.sendPasswordSmsCode).toHaveBeenCalledTimes(1);
    expect(mockTrackEvent.mock.calls).toEqual(
      verificationEvents('phone', 'send_code', 'captcha_required'),
    );
  });

  it('handles email delivery and reset retries without a CAPTCHA or early sign-out', async () => {
    const { onClose } = renderModal({ mobile: '12345', email: EMAIL });
    expect(field('email')).toHaveValue(EMAIL);
    expect(field('email')).toHaveAttribute('readonly');
    expect(api.getCaptcha).not.toHaveBeenCalled();
    api.sendEmailCode.mockRejectedValueOnce(new Error('invalid credentials'));
    const send = button('sendCode');
    fireEvent.click(send);
    fireEvent.click(send);
    expect(api.sendEmailCode).toHaveBeenCalledTimes(1);
    expect(api.sendEmailCode).toHaveBeenCalledWith({
      email: EMAIL,
      language: 'en-US',
    });
    expect(mockTrackEvent).toHaveBeenCalledTimes(1);
    await waitFor(() => expect(send).toBeEnabled());
    fireEvent.click(send);
    await waitFor(() => expect(mockTrackEvent).toHaveBeenCalledTimes(4));

    api.resetPassword.mockRejectedValueOnce(new Error('invalid credentials'));
    fill('verificationCode', CODE);
    fillNewPassword();
    submit();
    await waitFor(() => expect(mockTrackEvent).toHaveBeenCalledTimes(6));
    expect(onClose).not.toHaveBeenCalled();
    expectSessionPreserved();
    fill('verificationCode', '3579');
    submit();
    await expectReturnToLogin();
    expect(api.resetPassword).toHaveBeenLastCalledWith({
      identifier: EMAIL,
      code: '3579',
      new_password: NEXT_ENTRY,
      expected_user_id: 'self',
    });
    expect(mockTrackEvent.mock.calls).toEqual([
      ...verificationEvents('email', 'send_code', 'failed'),
      ...verificationEvents('email', 'send_code'),
      ...verificationEvents('email', 'change_password', 'failed'),
      ...verificationEvents('email', 'change_password'),
    ]);
  });

  it('discards proof on channel changes and restores the default when reopened', async () => {
    const { setOpen } = renderModal({ mobile: PHONE, email: EMAIL });
    const captcha = await requestSmsChallenge();
    fireEvent.change(captcha, { target: { value: '1234' } });
    fill('verificationCode', CODE);
    fireEvent.click(button('verifyByEmail'));
    expect(field('email')).toHaveValue(EMAIL);
    expect(field('verificationCode')).toHaveValue('');
    expect(screen.queryByTestId('captcha-input')).toBeNull();
    fireEvent.click(button('verifyByPhone'));
    await waitFor(() =>
      expect(screen.getByTestId('captcha-input')).toBeEnabled(),
    );
    expect(screen.getByTestId('captcha-input')).toHaveValue('');
    fireEvent.click(button('verifyByEmail'));
    fill('verificationCode', CODE);
    fireEvent.click(button('verifyByPassword'));
    expect(
      screen.getByText('module.settings.passwordResetNotice'),
    ).toBeVisible();
    fill('currentPassword', CURRENT_ENTRY);
    fireEvent.click(button('verifyByCode'));
    expect(field('verificationCode')).toHaveValue('');
    fireEvent.click(button('verifyByPassword'));
    expect(field('currentPassword')).toHaveValue('');
    fillNewPassword();
    setOpen(false);
    setOpen(true);
    expect(field('phone')).toHaveValue(PHONE);
    expect(screen.queryByTestId('captcha-input')).toBeNull();
    expect(field('verificationCode')).toHaveValue('');
    expect(field('newPassword')).toHaveValue('');
    expect(field('confirmPassword')).toHaveValue('');
    expect(mockTrackEvent.mock.calls).toEqual(
      verificationEvents('phone', 'send_code', 'captcha_required'),
    );
  });

  it('keeps the session on fallback failure and returns to login after a successful retry', async () => {
    const { onClose } = renderModal({ email: EMAIL });
    fireEvent.click(button('verifyByPassword'));
    expect(
      screen.getByText('module.settings.passwordResetNotice'),
    ).toBeVisible();
    fill('currentPassword', CURRENT_ENTRY);
    fillNewPassword();
    api.changePassword.mockRejectedValueOnce(new Error('invalid credentials'));
    submit();
    await waitFor(() => expect(mockTrackEvent).toHaveBeenCalledTimes(3));
    expect(api.changePassword).toHaveBeenCalledWith({
      old_password: CURRENT_ENTRY,
      new_password: NEXT_ENTRY,
      expected_user_id: 'self',
    });
    expect(onClose).not.toHaveBeenCalled();
    expectSessionPreserved();
    fill('currentPassword', makeFixtureValue(3));
    submit();
    await expectReturnToLogin();
    expect(onClose).toHaveBeenCalledTimes(1);
    expect(mockTrackEvent.mock.calls).toEqual([
      ...verificationEvents('fallback', 'change_password', 'failed'),
      ['user_password_change_result', { result: 'failed' }],
      ...verificationEvents('fallback', 'change_password'),
      ['user_password_change_result', { result: 'success' }],
    ]);
    expect(api.resetPassword).not.toHaveBeenCalled();
  });

  it('still sends, resets and signs out when analytics throws or rejects', async () => {
    mockTrackEvent
      .mockImplementationOnce(() => {
        throw new Error('analytics unavailable');
      })
      .mockRejectedValue(new Error('unavailable'));
    renderModal({ email: EMAIL });
    fireEvent.click(button('sendCode'));
    await waitFor(() => expect(mockTrackEvent).toHaveBeenCalledTimes(2));
    fill('verificationCode', CODE);
    fillNewPassword();
    submit();
    await expectReturnToLogin();
    expect(api.sendEmailCode).toHaveBeenCalledTimes(1);
    expect(api.resetPassword).toHaveBeenCalledTimes(1);
    expect(mockTrackEvent).toHaveBeenCalledTimes(4);
  });

  it.each(['', 'guest'])(
    'returns to login when another tab has already replaced the session with "%s"',
    async nextToken => {
      renderModal();
      fill('currentPassword', CURRENT_ENTRY);
      fillNewPassword();
      submit();
      mockUserStoreState.getToken.mockReturnValue(nextToken);
      await expectReturnToLogin();
    },
  );

  it.each(['email', 'current_password'])(
    'does not sign out or attribute a late %s result to a different session',
    async method => {
      const byCode = method === 'email';
      const { onClose } = renderModal(byCode ? { email: EMAIL } : {});
      if (byCode) fill('verificationCode', CODE);
      else fill('currentPassword', CURRENT_ENTRY);
      fillNewPassword();
      submit();
      expect(
        byCode ? api.resetPassword : api.changePassword,
      ).toHaveBeenCalledTimes(1);
      mockIdentityGeneration++;
      mockUserStoreState.getToken.mockReturnValue('new-login');
      mockUserStoreState.clearRevokedSession.mockReturnValue(false);
      await waitFor(() => expect(onClose).toHaveBeenCalledTimes(1));
      expect(mockUserStoreState.clearRevokedSession).toHaveBeenCalledWith(
        'submitted-session',
      );
      expect(window.location.replace).not.toHaveBeenCalled();
      expect(mockToast).not.toHaveBeenCalled();
      expect(mockTrackEvent.mock.calls).toEqual([
        [
          'user_password_verification_attempt',
          { action: 'change_password', method },
        ],
      ]);
    },
  );

  it('returns to login even if local session cleanup fails after a reset', async () => {
    mockUserStoreState.clearRevokedSession.mockImplementationOnce(() => {
      throw new Error('cleanup failed');
    });
    renderModal({ email: EMAIL });
    fill('verificationCode', CODE);
    fillNewPassword();
    submit();
    await expectReturnToLogin();
    expect(mockTrackEvent.mock.calls).toEqual(
      verificationEvents('email', 'change_password'),
    );
  });
});
