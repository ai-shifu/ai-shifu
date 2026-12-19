jest.unmock('i18next');

import { render, screen, within } from '@testing-library/react';
import i18next from 'i18next';
import ICU from 'i18next-icu';
import { I18nextProvider, initReactI18next } from 'react-i18next';

import enAuth from '../../../../i18n/en-US/modules/auth.json';
import { TermsConfirmDialog } from './TermsConfirmDialog';

const mockAgreementUrl = 'https://example.com/agreement';
const mockPrivacyUrl = 'https://example.com/privacy';

jest.mock('@/i18n', () => ({
  normalizeLanguage: (lang?: string | null) =>
    (lang || 'en-US').replaceAll('_', '-'),
}));

jest.mock('@/store', () => ({
  useEnvStore: (
    selector: (state: {
      legalUrls: {
        agreement: Record<string, string>;
        privacy: Record<string, string>;
      };
    }) => unknown,
  ) =>
    selector({
      legalUrls: {
        agreement: { 'en-US': mockAgreementUrl },
        privacy: { 'en-US': mockPrivacyUrl },
      },
    }),
}));

describe('TermsConfirmDialog consent announcement', () => {
  const i18n = i18next.createInstance().use(new ICU()).use(initReactI18next);

  beforeAll(async () => {
    await i18n.init({
      lng: 'en-US',
      fallbackLng: false,
      interpolation: { escapeValue: false },
      react: { useSuspense: false },
      resources: {
        'en-US': {
          translation: {
            module: { auth: enAuth },
          },
        },
      },
    });
  });

  it('exposes the consent text as the alert dialog description', () => {
    render(
      <I18nextProvider i18n={i18n}>
        <TermsConfirmDialog
          open
          onOpenChange={jest.fn()}
          onConfirm={jest.fn()}
          onCancel={jest.fn()}
        />
      </I18nextProvider>,
    );

    const dialog = screen.getByRole('alertdialog', {
      name: enAuth.termsDialogTitle,
    });
    expect(dialog).toHaveAccessibleDescription(
      new RegExp(
        `${enAuth.termsDialogDescription}\\s+${enAuth.serviceAgreement}\\s+and\\s+${enAuth.privacyPolicy}`,
      ),
    );

    const description = document.getElementById(
      dialog.getAttribute('aria-describedby') ?? '',
    );
    expect(description).not.toBeNull();
    const describedBy = within(description as HTMLElement);
    expect(
      describedBy.getByRole('link', { name: enAuth.serviceAgreement }),
    ).toHaveAttribute('href', mockAgreementUrl);
    expect(
      describedBy.getByRole('link', { name: enAuth.privacyPolicy }),
    ).toHaveAttribute('href', mockPrivacyUrl);
  });
});
