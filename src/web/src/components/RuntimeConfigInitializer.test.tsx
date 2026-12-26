import React from 'react';
import { render } from '@testing-library/react';
import RuntimeConfigInitializer from './RuntimeConfigInitializer';

let mockFaviconUrl = '';
let mockPathname: string | null = '/';
const mockInitializeEnvData = jest.fn();

jest.mock('next/navigation', () => ({
  usePathname: () => mockPathname,
}));

jest.mock('@/lib/initialize-runtime-config', () => ({
  initializeEnvData: (pathname?: string) => mockInitializeEnvData(pathname),
}));

jest.mock('@/store', () => ({
  useEnvStore: (selector: (state: { faviconUrl: string }) => unknown) =>
    selector({ faviconUrl: mockFaviconUrl }),
}));

describe('runtime site favicon', () => {
  beforeEach(() => {
    mockFaviconUrl = '';
    mockPathname = '/';
    mockInitializeEnvData.mockReset();
    document.head.innerHTML = '';
  });

  afterEach(() => {
    document.head.innerHTML = '';
  });

  test('restores the platform icons when a custom favicon is cleared', () => {
    const originalHrefs = ['/favicon.ico', '/shortcut.ico', '/apple-icon.png'];
    const links = ['icon', 'shortcut icon', 'apple-touch-icon'].map(
      (rel, index) => {
        const link = document.createElement('link');
        link.rel = rel;
        link.setAttribute('href', originalHrefs[index]);
        document.head.appendChild(link);
        return link;
      },
    );
    mockFaviconUrl = '/customer-favicon.ico';

    const { rerender } = render(<RuntimeConfigInitializer />);

    for (const link of links) {
      expect(link.getAttribute('href')).toMatch(
        /^\/customer-favicon\.ico\?v=\d+$/,
      );
    }

    Object.assign(window.location, { pathname: '/admin' });
    rerender(<RuntimeConfigInitializer />);
    expect(mockInitializeEnvData).toHaveBeenCalledTimes(1);

    mockFaviconUrl = '';
    rerender(<RuntimeConfigInitializer />);

    links.forEach((link, index) => {
      expect(new URL(link.href).pathname).toBe(originalHrefs[index]);
    });
  });

  test('removes an injected customer icon when runtime has no favicon', () => {
    mockFaviconUrl = '/customer-favicon.ico';
    const { rerender } = render(<RuntimeConfigInitializer />);
    expect(document.head.querySelector("link[rel='icon']")).not.toBeNull();

    mockFaviconUrl = '';
    rerender(<RuntimeConfigInitializer />);

    expect(document.head.querySelector("link[rel='icon']")).toBeNull();
  });

  test('reinitializes runtime config when navigating between courses', () => {
    mockPathname = '/';
    const { rerender } = render(<RuntimeConfigInitializer />);
    expect(mockInitializeEnvData).toHaveBeenCalledTimes(1);
    expect(mockInitializeEnvData).toHaveBeenLastCalledWith('/');

    mockPathname = '/admin';
    rerender(<RuntimeConfigInitializer />);
    expect(mockInitializeEnvData).toHaveBeenCalledTimes(1);

    mockPathname = '/c/course-a';
    rerender(<RuntimeConfigInitializer />);
    expect(mockInitializeEnvData).toHaveBeenCalledTimes(2);
    expect(mockInitializeEnvData).toHaveBeenLastCalledWith('/c/course-a');

    mockPathname = '/c/course-b';
    rerender(<RuntimeConfigInitializer />);
    expect(mockInitializeEnvData).toHaveBeenCalledTimes(3);
    expect(mockInitializeEnvData).toHaveBeenLastCalledWith('/c/course-b');

    mockPathname = '/';
    rerender(<RuntimeConfigInitializer />);
    expect(mockInitializeEnvData).toHaveBeenCalledTimes(4);
    expect(mockInitializeEnvData).toHaveBeenLastCalledWith('/');
  });
});
