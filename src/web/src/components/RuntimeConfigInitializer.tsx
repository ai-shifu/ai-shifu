'use client';

import { useEffect } from 'react';
import { usePathname } from 'next/navigation';
import { initializeEnvData } from '@/lib/initialize-runtime-config';
import { useEnvStore } from '@/store';

const extractCourseScope = (pathname: string | null): string => {
  if (!pathname) {
    return '';
  }
  const segments = pathname.split('/').filter(Boolean);
  return segments[0] === 'c' && segments[1] ? segments[1] : '';
};

const RuntimeConfigInitializer = () => {
  const pathname = usePathname();
  const hasRouterPathname = typeof pathname === 'string';
  const courseScope = extractCourseScope(pathname);
  const faviconUrl = useEnvStore(state => state.faviconUrl);
  useEffect(() => {
    const targetPathname = hasRouterPathname
      ? courseScope
        ? `/c/${courseScope}`
        : '/'
      : undefined;
    void initializeEnvData(targetPathname);
  }, [courseScope, hasRouterPathname]);

  useEffect(() => {
    if (!faviconUrl) return;
    const href = `${faviconUrl}${faviconUrl.includes('?') ? '&' : '?'}v=${Date.now()}`;

    const selectors = [
      "link[rel='icon']",
      "link[rel='shortcut icon']",
      "link[rel='apple-touch-icon']",
    ];
    const existingLinks = selectors
      .map(selector =>
        Array.from(document.head.querySelectorAll<HTMLLinkElement>(selector)),
      )
      .flat();

    if (existingLinks.length > 0) {
      const previousHrefs = existingLinks.map(link => link.href);
      existingLinks.forEach(link => {
        // Override existing tags that Next injects from static favicon files
        link.href = href;
      });

      return () => {
        existingLinks.forEach((link, index) => {
          link.href = previousHrefs[index];
        });
      };
    }

    const link = document.createElement('link');
    link.rel = 'icon';
    link.href = href;
    link.type = 'image/png';
    link.sizes = '32x32';

    document.head.appendChild(link);

    return () => {
      if (document.head.contains(link)) {
        document.head.removeChild(link);
      }
    };
  }, [faviconUrl]);

  return null;
};

export default RuntimeConfigInitializer;
