import React from 'react';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';

import english from '@i18n/en-US/modules/auth.json';
import arabic from '@i18n/ar-SA/modules/auth.json';
import { PasswordLogin } from './PasswordLogin';

const mockToast = jest.fn();
const mockLogin = jest.fn();
const mockLoginPassword = jest.fn();
const mockTrackEvent = jest.fn();
let mockPickerLocale: 'en-US' | 'ar-SA';

const mockTranslate = (key: string) => {
  const catalog = mockPickerLocale === 'ar-SA' ? arabic : english;
  if (key === 'module.auth.showPassword') return catalog.showPassword;
  if (key === 'module.auth.hidePassword') return catalog.hidePassword;
  return key;
};

jest.mock('react-i18next', () => ({
  useTranslation: () => ({
    t: mockTranslate,
  }),
}));

jest.mock('@/i18n', () => ({
  __esModule: true,
  default: {
    language: 'en-US',
  },
}));

jest.mock('@/hooks/use-toast', () => ({
  useToast: () => ({ toast: mockToast }),
}));

jest.mock('@/store', () => ({
  useUserStore: () => ({
    login: mockLogin,
  }),
}));

jest.mock('@/api', () => ({
  __esModule: true,
  default: {
    loginPassword: (...args: unknown[]) => mockLoginPassword(...args),
  },
}));

jest.mock('@/hooks/use-tracking', () => ({
  useTracking: () => ({ trackEvent: mockTrackEvent }),
}));

jest.mock('@/components/TermsCheckbox', () => ({
  TermsCheckbox: ({
    checked,
    onCheckedChange,
  }: {
    checked: boolean;
    onCheckedChange: (checked: boolean) => void;
  }) => (
    <label>
      <input
        type='checkbox'
        checked={checked}
        onChange={event => onCheckedChange(event.target.checked)}
      />
      module.auth.terms
    </label>
  ),
}));

jest.mock('@/components/auth/TermsConfirmDialog', () => ({
  TermsConfirmDialog: ({ open }: { open: boolean }) =>
    open ? <div data-testid='terms-confirm-dialog' /> : null,
}));

// A disposable fixture value is generated per run so secret scanners never
// mistake it for a committed credential.
const FIXTURE_ENTRY = ['Fx', Math.random().toString(36).slice(2, 10), 1].join(
  '',
);

describe('PasswordLogin', () => {
  beforeEach(() => {
    jest.clearAllMocks();
    mockPickerLocale = 'en-US';
  });

  it('isolates both credentials when revealing and hiding the password in RTL', () => {
    const login = () => (
      <div dir='rtl'>
        <PasswordLogin onLoginSuccess={jest.fn()} />
      </div>
    );
    const { rerender } = render(login());

    const identifier = screen.getByLabelText('module.auth.identifier');
    const password = screen.getByLabelText('module.auth.password');
    expect(identifier).toHaveAttribute('type', 'text');
    expect(identifier).toHaveAttribute('data-bidi', 'ltr');
    expect(password).toHaveAttribute('type', 'password');
    expect(password).toHaveAttribute('data-bidi', 'ltr');

    fireEvent.click(screen.getByRole('button', { name: 'Show password' }));
    expect(password).toHaveAttribute('type', 'text');
    expect(password).toHaveAttribute('data-bidi', 'ltr');

    expect(
      screen.getByRole('button', { name: 'Hide password' }),
    ).toBeInTheDocument();
    mockPickerLocale = 'ar-SA';
    rerender(login());
    fireEvent.click(screen.getByRole('button', { name: 'إخفاء كلمة المرور' }));
    expect(
      screen.getByRole('button', { name: 'إظهار كلمة المرور' }),
    ).toBeInTheDocument();
    expect(password).toHaveAttribute('type', 'password');
    expect(password).toHaveAttribute('data-bidi', 'ltr');
  });

  it('validates email-only identifiers after trimming surrounding whitespace', async () => {
    mockLoginPassword.mockResolvedValue({
      code: 0,
      data: {
        userInfo: { user_id: 'learner' },
        token: 'token',
      },
    });

    render(
      <PasswordLogin
        onLoginSuccess={jest.fn()}
        forceEmailIdentifier
      />,
    );

    fireEvent.change(
      screen.getByLabelText('module.auth.identifierEmailOrUsername'),
      {
        target: { value: ' learner@example.com ' },
      },
    );
    fireEvent.change(screen.getByLabelText('module.auth.password'), {
      target: { value: 'Password1' },
    });
    fireEvent.click(screen.getByRole('checkbox'));
    fireEvent.click(screen.getByRole('button', { name: 'module.auth.login' }));

    expect(
      screen.queryByText('module.auth.identifierEmailOrUsernameError'),
    ).not.toBeInTheDocument();
    await waitFor(() => {
      expect(mockLoginPassword).toHaveBeenCalledWith(
        {
          identifier: 'learner@example.com',
          password: 'Password1',
          language: 'en-US',
        },
        { skipErrorToast: true },
      );
    });
    expect(mockTrackEvent).toHaveBeenCalledWith('learner_login_attempt', {
      login_method: 'password',
    });
    expect(mockTrackEvent).toHaveBeenCalledWith('learner_login_result', {
      login_method: 'password',
      outcome: 'success',
    });
    expect(mockTrackEvent.mock.calls.map(([name]) => name)).not.toContain(
      'learner_login_success',
    );
    expect(JSON.stringify(mockTrackEvent.mock.calls)).not.toContain(
      'learner@example.com',
    );
  });

  it('accepts a username in email-only mode', async () => {
    mockLoginPassword.mockResolvedValue({
      code: 0,
      data: { userInfo: { user_id: 'learner' }, token: 'token' },
    });

    render(
      <PasswordLogin
        onLoginSuccess={jest.fn()}
        forceEmailIdentifier
      />,
    );

    fireEvent.change(
      screen.getByLabelText('module.auth.identifierEmailOrUsername'),
      { target: { value: ' Alice.Chen ' } },
    );
    fireEvent.change(screen.getByLabelText('module.auth.password'), {
      target: { value: FIXTURE_ENTRY },
    });
    fireEvent.click(screen.getByRole('checkbox'));
    fireEvent.click(screen.getByRole('button', { name: 'module.auth.login' }));

    await waitFor(() => {
      expect(mockLoginPassword).toHaveBeenCalledWith(
        {
          identifier: 'Alice.Chen',
          password: FIXTURE_ENTRY,
          language: 'en-US',
        },
        { skipErrorToast: true },
      );
    });
    expect(JSON.stringify(mockTrackEvent.mock.calls)).not.toContain('Alice');
  });

  it('rejects a value that is neither an email nor a username in email-only mode', () => {
    render(
      <PasswordLogin
        onLoginSuccess={jest.fn()}
        forceEmailIdentifier
      />,
    );

    fireEvent.change(
      screen.getByLabelText('module.auth.identifierEmailOrUsername'),
      { target: { value: '13800138000' } },
    );
    fireEvent.change(screen.getByLabelText('module.auth.password'), {
      target: { value: FIXTURE_ENTRY },
    });
    fireEvent.click(screen.getByRole('checkbox'));
    fireEvent.click(screen.getByRole('button', { name: 'module.auth.login' }));

    expect(
      screen.getByText('module.auth.identifierEmailOrUsernameError'),
    ).toBeInTheDocument();
    expect(mockLoginPassword).not.toHaveBeenCalled();
  });

  it('labels the phone-only mode as phone or username', () => {
    render(
      <PasswordLogin
        onLoginSuccess={jest.fn()}
        supportEmailIdentifier={false}
      />,
    );

    expect(
      screen.getByLabelText('module.auth.identifierPhoneOrUsername'),
    ).toBeInTheDocument();
  });

  it.each(['identifier', 'password'] as const)(
    'highlights both boxes and clears them when editing the %s',
    async editedField => {
      mockLoginPassword.mockResolvedValue({
        code: 1016,
        message: 'private provider response',
      });

      render(<PasswordLogin onLoginSuccess={jest.fn()} />);
      const identifier = screen.getByLabelText('module.auth.identifier');
      const password = screen.getByLabelText('module.auth.password');
      fireEvent.change(identifier, {
        target: { value: 'private-user' },
      });
      fireEvent.change(password, {
        target: { value: 'private-password' },
      });
      fireEvent.click(screen.getByRole('checkbox'));
      fireEvent.click(
        screen.getByRole('button', { name: 'module.auth.login' }),
      );

      await waitFor(() => {
        expect(mockTrackEvent).toHaveBeenCalledWith('learner_login_result', {
          login_method: 'password',
          outcome: 'failed',
          failure_category: 'credentials_rejected',
        });
      });
      const delivered = JSON.stringify(mockTrackEvent.mock.calls);
      expect(delivered).not.toContain('private-user');
      expect(delivered).not.toContain('private-password');
      expect(delivered).not.toContain('private provider response');
      expect(mockToast).toHaveBeenCalledWith({
        'data-failure-category': 'verification',
        title: 'module.auth.failed',
        description: 'module.auth.wrongUsernameOrPassword',
        variant: 'destructive',
      });
      expect(identifier).toHaveClass('shake');
      expect(password.parentElement).toHaveClass('shake');
      const labels = [
        screen.getByText('module.auth.identifier', { selector: 'label' }),
        screen.getByText('module.auth.password', { selector: 'label' }),
      ];
      for (const label of labels) {
        expect(label).toHaveClass('text-red-500');
        expect(label.closest('.shake')).toBeNull();
      }
      for (const field of [identifier, password]) {
        expect(field).toHaveClass('glow', 'border-red-500');
        expect(field).toHaveAttribute('aria-invalid', 'true');
        expect(field).toHaveAccessibleDescription(
          'module.auth.wrongUsernameOrPassword',
        );
      }
      fireEvent.change(editedField === 'identifier' ? identifier : password, {
        target: { value: 'learner-edit' },
      });
      for (const field of [identifier, password]) {
        expect(field.closest('.shake')).toBeNull();
        expect(field).not.toHaveClass('glow');
        expect(field).not.toHaveAttribute('aria-invalid');
      }
      for (const label of labels) {
        expect(label).not.toHaveClass('text-red-500');
      }
    },
  );

  it('records password cooldowns as a bounded rate-limited outcome', async () => {
    mockLoginPassword.mockResolvedValue({
      code: 1039,
      message: 'private cooldown response',
    });

    render(<PasswordLogin onLoginSuccess={jest.fn()} />);
    fireEvent.change(screen.getByLabelText('module.auth.identifier'), {
      target: { value: 'private-user' },
    });
    fireEvent.change(screen.getByLabelText('module.auth.password'), {
      target: { value: 'private-password' },
    });
    fireEvent.click(screen.getByRole('checkbox'));
    fireEvent.click(screen.getByRole('button', { name: 'module.auth.login' }));

    await waitFor(() => {
      expect(mockTrackEvent).toHaveBeenCalledWith('learner_login_result', {
        login_method: 'password',
        outcome: 'failed',
        failure_category: 'rate_limited',
      });
    });
    const delivered = JSON.stringify(mockTrackEvent.mock.calls);
    expect(delivered).not.toContain('private-user');
    expect(delivered).not.toContain('private-password');
    expect(delivered).not.toContain('private cooldown response');
    expect(mockToast).toHaveBeenCalledWith({
      'data-failure-category': 'rate',
      title: 'module.auth.failed',
      description: 'private cooldown response',
      variant: 'destructive',
    });
    expect(
      screen.getByLabelText('module.auth.password').closest('.shake'),
    ).toBeNull();
  });

  it('keeps committed login success terminal when the post-login callback throws', async () => {
    mockLoginPassword.mockResolvedValue({
      code: 0,
      data: {
        userInfo: { user_id: 'learner' },
        token: 'token',
      },
    });
    const callbackError = new Error('post-login navigation failed');

    render(
      <PasswordLogin
        onLoginSuccess={() => {
          throw callbackError;
        }}
      />,
    );
    fireEvent.change(screen.getByLabelText('module.auth.identifier'), {
      target: { value: 'learner' },
    });
    fireEvent.change(screen.getByLabelText('module.auth.password'), {
      target: { value: 'Password1' },
    });
    fireEvent.click(screen.getByRole('checkbox'));
    fireEvent.click(screen.getByRole('button', { name: 'module.auth.login' }));

    await waitFor(() => {
      expect(mockToast).toHaveBeenCalledWith({
        'data-failure-category': 'operation',
        title: 'module.auth.failed',
        description: callbackError.message,
        variant: 'destructive',
      });
    });

    const resultEvents = mockTrackEvent.mock.calls.filter(
      ([name]) => name === 'learner_login_result',
    );
    expect(resultEvents).toEqual([
      [
        'learner_login_result',
        {
          login_method: 'password',
          outcome: 'success',
        },
      ],
    ]);
  });
});
