import { render, screen } from '@testing-library/react';

import { ImageCaptchaInput } from './ImageCaptchaInput';

jest.mock('react-i18next', () => ({
  useTranslation: () => ({
    t: (key: string) => key,
  }),
}));

describe('ImageCaptchaInput', () => {
  it('exposes a captcha error without highlight styling or visible copy', () => {
    render(
      <ImageCaptchaInput
        value='9999'
        image=''
        error='server.user.checkCodeExpired'
        onChange={jest.fn()}
        onRefresh={jest.fn()}
      />,
    );

    const input = screen.getByTestId('captcha-input');
    const description = screen.getByText('server.user.checkCodeExpired');
    expect(input).toHaveAttribute('aria-invalid', 'true');
    expect(input).toHaveAccessibleDescription('server.user.checkCodeExpired');
    expect(description).not.toBeVisible();
    expect(description).not.toHaveClass('text-red-500');
    expect(input).not.toHaveClass('glow');
    expect(input).not.toHaveClass('shake');
    expect(
      screen.getByText('module.auth.captcha', { selector: 'label' }),
    ).not.toHaveClass('text-red-500');
  });
});
