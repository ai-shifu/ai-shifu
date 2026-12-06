import {
  act,
  render as renderElement,
  screen,
  waitFor,
} from '@testing-library/react';
import { createInstance } from 'i18next';
import type { ReactElement } from 'react';
import { I18nextProvider } from 'react-i18next';
import frenchErrors from '@i18n/fr-FR/common/errors.json';
import chineseCore from '@i18n/zh-CN/common/core.json';
import AppErrorFallback from './AppErrorFallback';

jest.unmock('i18next');
jest.mock('@/i18n', () => ({}));

const i18n = createInstance();
const render = (element: ReactElement) =>
  renderElement(<I18nextProvider i18n={i18n}>{element}</I18nextProvider>);

beforeEach(async () => {
  await i18n.init({
    lng: 'zh-CN',
    resources: {
      'zh-CN': { translation: { common: { core: chineseCore } } },
      'fr-FR': { translation: { common: { errors: frenchErrors } } },
    },
  });
});

it('updates the message for an empty error when the interface language changes', async () => {
  render(<AppErrorFallback error={new Error(' ')} />);
  expect(screen.getByText('未知客户端错误')).toBeInTheDocument();

  await act(async () => {
    await i18n.changeLanguage('fr-FR');
  });

  expect(screen.getByText('Erreur cliente inconnue')).toBeInTheDocument();
});

it('preserves the original diagnostic when the error has a message', async () => {
  await i18n.changeLanguage('fr-FR');
  render(<AppErrorFallback error={new Error('Original diagnostic')} />);

  expect(screen.getByText('Original diagnostic')).toBeInTheDocument();
  expect(screen.queryByText('Erreur cliente inconnue')).not.toBeInTheDocument();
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

  it('automatically reloads once when a deployed chunk cannot be loaded', async () => {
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
