import {
  act,
  fireEvent,
  render as renderElement,
  screen,
  waitFor,
} from '@testing-library/react';
import { createInstance } from 'i18next';
import { I18nextProvider } from 'react-i18next';
import type { ReactElement } from 'react';
import englishErrors from '@i18n/en-US/common/errors.json';
import AppErrorFallback from './AppErrorFallback';

jest.unmock('i18next');
jest.mock('@/i18n', () => ({
  initialLanguage: 'zh-CN',
  normalizeLanguage: (language: string) => language,
}));

const i18n = createInstance();
const render = (element: ReactElement) =>
  renderElement(<I18nextProvider i18n={i18n}>{element}</I18nextProvider>);

beforeEach(async () => {
  await i18n.init({
    lng: 'zh-CN',
    fallbackLng: 'en-US',
    resources: {
      'zh-CN': { translation: {} },
      'fr-FR': { translation: {} },
      'en-US': { translation: { common: { errors: englishErrors } } },
    },
  });
});

it('keeps the bundled error screen available before i18next initializes', () => {
  const uninitializedI18n = createInstance();
  renderElement(
    <I18nextProvider i18n={uninitializedI18n}>
      <AppErrorFallback error={new Error('Original diagnostic')} />
    </I18nextProvider>,
  );

  expect(
    screen.getByRole('heading', { name: '应用程序发生错误' }),
  ).toBeInTheDocument();
  expect(screen.getByText('Original diagnostic')).toBeInTheDocument();
  expect(
    screen.getByRole('button', { name: '刷新后重试' }),
  ).toBeInTheDocument();
});

it('keeps the error screen usable in the selected language without fetched error labels', async () => {
  const writeText = jest.fn().mockResolvedValue(undefined);
  const originalClipboard = Object.getOwnPropertyDescriptor(
    navigator,
    'clipboard',
  );
  Object.defineProperty(navigator, 'clipboard', {
    configurable: true,
    value: { writeText },
  });

  try {
    const error = Object.assign(
      new Error('', { cause: 'Keep the diagnostic cause' }),
      {
        digest: 'test-digest',
      },
    );
    render(<AppErrorFallback error={error} />);
    expect(
      screen.getByRole('heading', { name: '应用程序发生错误' }),
    ).toBeInTheDocument();

    await act(async () => {
      await i18n.changeLanguage('fr-FR');
    });
    expect(
      screen.getByRole('heading', {
        name: 'Une erreur est survenue dans l’application',
      }),
    ).toBeInTheDocument();
    for (const text of [
      'Erreur de l’application',
      'Vous pouvez faire une capture d’écran ou copier les détails ci-dessous pour les transmettre à l’équipe technique.',
      'Nom de l’erreur',
      'Message',
      'Identifiant de diagnostic',
      'Cause',
      'URL',
      'Informations sur le navigateur',
      'Erreur cliente inconnue',
      'Keep the diagnostic cause',
      'test-digest',
    ]) {
      expect(
        screen.getByText(text, { selector: 'p, dt, dd' }),
      ).toBeInTheDocument();
    }
    expect(
      screen.getByRole('button', { name: 'Actualiser et réessayer' }),
    ).toBeInTheDocument();
    fireEvent.click(
      screen.getByRole('button', { name: 'Copier les détails de l’erreur' }),
    );
    expect(
      await screen.findByRole('button', { name: 'Copié' }),
    ).toBeInTheDocument();
    expect(writeText).toHaveBeenCalledWith(
      expect.stringContaining('test-digest'),
    );
  } finally {
    if (originalClipboard) {
      Object.defineProperty(navigator, 'clipboard', originalClipboard);
    } else {
      Reflect.deleteProperty(navigator, 'clipboard');
    }
  }
});

it('uses loaded copy in the selected locale and falls back for empty values', async () => {
  await i18n.changeLanguage('fr-FR');
  i18n.addResourceBundle(
    'fr-FR',
    'translation',
    {
      common: {
        errors: {
          appError: { title: 'Erreur côté application', retryAfterRefresh: '' },
        },
      },
    },
    true,
    true,
  );
  render(<AppErrorFallback error={new Error('Original diagnostic')} />);

  expect(
    screen.getByRole('heading', { name: 'Erreur côté application' }),
  ).toBeInTheDocument();
  expect(
    screen.getByRole('button', { name: 'Actualiser et réessayer' }),
  ).toBeInTheDocument();
});

const originalLocation = window.location;
const chunkReloadStorageKey = 'ai-shifu:chunk-load-auto-reload-at';

const mockLocationReload = () => {
  const reload = jest.fn();
  Object.defineProperty(window, 'location', {
    configurable: true,
    value: {
      href: 'https://dev.ai-shifu.com/admin/billing?tab=packages',
      reload,
    },
  });
  return reload;
};

describe('AppErrorFallback chunk load recovery', () => {
  afterEach(() => {
    window.sessionStorage.clear();
    Object.defineProperty(window, 'location', {
      configurable: true,
      value: originalLocation,
    });
    jest.restoreAllMocks();
  });

  it('renders the selected-language reload banner without fetched resources', async () => {
    const reload = mockLocationReload();
    const error = new Error(
      'Loading chunk 5365 failed. (error: https://dev.ai-shifu.com/_next/static/chunks/5365.js)',
    );
    error.name = 'ChunkLoadError';

    render(<AppErrorFallback error={error} />);

    await waitFor(() => {
      expect(reload).toHaveBeenCalledTimes(1);
    });
    expect(
      screen.getByText('页面资源已更新，正在自动刷新...'),
    ).toBeInTheDocument();
  });

  it('still uses the legacy reload banner from older translation resources', async () => {
    mockLocationReload();
    const error = new Error('Loading chunk 5365 failed.');
    error.name = 'ChunkLoadError';
    i18n.addResourceBundle('zh-CN', 'translation', {
      common: {
        core: {
          pageResourcesUpdatedRefreshing: '正在刷新旧版页面资源…',
        },
      },
    });

    render(<AppErrorFallback error={error} />);

    expect(await screen.findByText('正在刷新旧版页面资源…')).toBeVisible();
  });

  it('shows the fallback instead of reloading repeatedly for the same chunk error', async () => {
    const reload = mockLocationReload();
    window.sessionStorage.setItem(chunkReloadStorageKey, String(Date.now()));
    const error = new Error('Loading chunk 5365 failed.');
    error.name = 'ChunkLoadError';

    render(<AppErrorFallback error={error} />);

    await waitFor(() => {
      expect(screen.getByText('应用程序发生错误')).toBeInTheDocument();
    });
    expect(reload).not.toHaveBeenCalled();
  });

  it('shows the fallback when session storage cannot save the reload marker', async () => {
    const reload = mockLocationReload();
    jest.spyOn(Storage.prototype, 'getItem').mockReturnValue(null);
    jest.spyOn(Storage.prototype, 'setItem').mockImplementation(() => {
      throw new DOMException('Access denied', 'SecurityError');
    });
    const error = new Error('Loading chunk 5365 failed.');
    error.name = 'ChunkLoadError';

    render(<AppErrorFallback error={error} />);

    await waitFor(() => {
      expect(screen.getByText('应用程序发生错误')).toBeInTheDocument();
    });
    expect(reload).not.toHaveBeenCalled();
  });

  it('clears the chunk reload marker for unrelated errors', async () => {
    mockLocationReload();
    window.sessionStorage.setItem(chunkReloadStorageKey, String(Date.now()));

    render(<AppErrorFallback error={new Error('Unexpected runtime error')} />);

    await waitFor(() => {
      expect(window.sessionStorage.getItem(chunkReloadStorageKey)).toBeNull();
    });
  });
});
