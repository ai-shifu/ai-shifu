import React from 'react';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';

import { PasswordLogin } from './PasswordLogin';

const mockToast = jest.fn();
const mockLogin = jest.fn();
const mockLoginPassword = jest.fn();
const mockTrackEvent = jest.fn();

jest.mock('react-i18next', () => ({
  useTranslation: () => ({
    t: (key: string) => key,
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
  });

  it('isolates both credentials when revealing and hiding the password in RTL', () => {
    render(
      <div dir='rtl'>
        <PasswordLogin onLoginSuccess={jest.fn()} />
      </div>,
    );

    const identifier = screen.getByLabelText('module.auth.identifier');
    const password = screen.getByLabelText('module.auth.password');
    expect(identifier).toHaveAttribute('type', 'text');
    expect(identifier).toHaveAttribute('data-bidi', 'ltr');
    expect(password).toHaveAttribute('type', 'password');
    expect(password).toHaveAttribute('data-bidi', 'ltr');

    fireEvent.click(screen.getByRole('button', { name: 'Show password' }));
    expect(password).toHaveAttribute('type', 'text');
    expect(password).toHaveAttribute('data-bidi', 'ltr');

    fireEvent.click(screen.getByRole('button', { name: 'Hide password' }));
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
      expect(mockLoginPassword).toHaveBeenCalledWith({
        identifier: 'learner@example.com',
        password: 'Password1',
        language: 'en-US',
      });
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
      expect(mockLoginPassword).toHaveBeenCalledWith({
        identifier: 'Alice.Chen',
        password: FIXTURE_ENTRY,
        language: 'en-US',
      });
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

    const identifier = screen.getByLabelText(
      'module.auth.identifierEmailOrUsername',
    );
    fireEvent.change(identifier, { target: { value: '13800138000' } });
    fireEvent.change(screen.getByLabelText('module.auth.password'), {
      target: { value: FIXTURE_ENTRY },
    });
    fireEvent.click(screen.getByRole('checkbox'));
    fireEvent.click(screen.getByRole('button', { name: 'module.auth.login' }));

    expect(
      screen.getByText('module.auth.identifierEmailOrUsernameError'),
    ).toBeInTheDocument();
    expect(identifier).toHaveAttribute('aria-invalid', 'true');
    expect(identifier).toHaveAccessibleDescription(
      'module.auth.identifierEmailOrUsernameError',
    );
    expect(mockLoginPassword).not.toHaveBeenCalled();
  });

  it('clears the required-password error when the user enters a password', () => {
    render(<PasswordLogin onLoginSuccess={jest.fn()} />);

    const identifier = screen.getByLabelText('module.auth.identifier');
    const password = screen.getByLabelText('module.auth.password');
    fireEvent.change(identifier, { target: { value: 'learner' } });
    fireEvent.keyDown(password, { key: 'Enter' });

    expect(password).toHaveAttribute('aria-invalid', 'true');
    expect(password).toHaveAccessibleDescription('module.auth.passwordEmpty');
    expect(identifier).not.toHaveAttribute('aria-invalid');

    fireEvent.change(password, { target: { value: FIXTURE_ENTRY } });
    expect(password).not.toHaveAttribute('aria-invalid');
    expect(password).not.toHaveAccessibleDescription();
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

  it('records a bounded failure without credentials or API messages', async () => {
    mockLoginPassword.mockResolvedValue({
      code: 1001,
      message: 'private provider response',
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
        failure_category: 'credentials_rejected',
      });
    });
    const delivered = JSON.stringify(mockTrackEvent.mock.calls);
    expect(delivered).not.toContain('private-user');
    expect(delivered).not.toContain('private-password');
    expect(delivered).not.toContain('private provider response');
  });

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
