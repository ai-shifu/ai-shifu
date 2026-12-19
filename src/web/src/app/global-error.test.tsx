/** @jest-environment-options {"customExportConditions": ["node", "node-addons"]} */

import { createInstance } from 'i18next';
import { renderToStaticMarkup } from 'react-dom/server';
import { I18nextProvider } from 'react-i18next';

import GlobalErrorPage from './global-error';

jest.unmock('i18next');

jest.mock('@/i18n', () => ({
  initialLanguage: 'ur-PK',
  normalizeLanguage: (language: string) => language,
}));

jest.mock('@/lib/i18n-locales', () => {
  process.env.NEXT_PUBLIC_I18N_META = JSON.stringify(
    jest.requireActual('../../../i18n/locales.json'),
  );
  return jest.requireActual('@/lib/i18n-locales');
});

jest.mock('@/components/error/AppErrorFallback', () => ({
  __esModule: true,
  default: ({ error }: { error: Error }) => <main>{error.message}</main>,
}));

const renderError = async (language?: string) => {
  const i18n = createInstance();
  if (language) {
    await i18n.init({ lng: language, resources: {}, fallbackLng: false });
  }
  return renderToStaticMarkup(
    <I18nextProvider i18n={i18n}>
      <GlobalErrorPage
        error={new Error('Original diagnostic')}
        reset={jest.fn()}
      />
    </I18nextProvider>,
  );
};

test.each([
  ['ar-SA', 'rtl'],
  ['ur-PK', 'rtl'],
  ['en-US', 'ltr'],
  ['de-DE', 'ltr'],
  ['es-ES', 'ltr'],
  ['fr-FR', 'ltr'],
  ['th-TH', 'ltr'],
  ['zh-CN', 'ltr'],
])(
  'renders the global error document in %s with %s direction',
  async (language, direction) => {
    const html = await renderError(language);

    expect(html).toContain(`<html lang="${language}" dir="${direction}">`);
    expect(html).toContain('<main>Original diagnostic</main>');
  },
);

test('uses the saved startup locale before i18next has initialized', async () => {
  const html = await renderError();

  expect(html).toContain('<html lang="ur-PK" dir="rtl">');
  expect(html).toContain('<main>Original diagnostic</main>');
});
