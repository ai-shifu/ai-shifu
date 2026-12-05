import { memo, useMemo } from 'react';
import Image, { type StaticImageData } from 'next/image';
import { useTranslation } from 'react-i18next';

import { useEnvStore } from '@/store/env-store';

import imgLogoColumn from '@/assets/logos/ai-shifu-logo-vertical.png';
import { DEFAULT_WIDE_LOGO, resolveWideLogoSource } from './logo-source';

/**
 *
 * @param {direction} 'row' | 'col'
 * @param {size} number
 * @returns
 */
export const LogoWithText = ({ direction, size = 64 }) => {
  const { t } = useTranslation();
  const isRow = direction === 'row';
  const flexFlow = isRow ? 'row nowrap' : 'column nowrap';
  const logoHorizontal = useEnvStore(state => state.logoHorizontal);
  const logoVertical = useEnvStore(state => state.logoVertical);
  const logoWideUrl = useEnvStore(state => state.logoWideUrl);
  const logoSquareUrl = useEnvStore(state => state.logoSquareUrl);
  const homeUrl = useEnvStore(state => state.homeUrl);
  const wideLogoSrc: string | StaticImageData = useMemo(() => {
    return resolveWideLogoSource(logoWideUrl, logoHorizontal);
  }, [logoHorizontal, logoWideUrl]);

  const squareLogoSrc: string | StaticImageData = useMemo(() => {
    return logoSquareUrl || logoVertical || imgLogoColumn;
  }, [logoSquareUrl, logoVertical]);

  const wideWidth = useMemo(() => {
    if (
      typeof wideLogoSrc === 'object' &&
      'width' in wideLogoSrc &&
      wideLogoSrc.width &&
      wideLogoSrc.height
    ) {
      return Math.round((size * wideLogoSrc.width) / wideLogoSrc.height);
    }
    return Math.round(
      size * (DEFAULT_WIDE_LOGO.width / DEFAULT_WIDE_LOGO.height),
    );
  }, [size, wideLogoSrc]);

  return (
    <div
      style={{
        display: 'flex',
        flexFlow: flexFlow,
        alignItems: 'center',
        // ...commonStyles,
      }}
    >
      <a
        aria-label={t('common.core.home')}
        href={homeUrl || '/'}
        target={homeUrl && homeUrl !== '/' ? '_blank' : undefined}
        rel={homeUrl && homeUrl !== '/' ? 'noreferrer' : undefined}
      >
        <div
          style={{
            height: size,
            position: 'relative',
          }}
        >
          <Image
            src={wideLogoSrc}
            alt=''
            width={wideWidth}
            height={size}
            style={{
              width: 'auto',
              height: size,
              position: isRow ? 'relative' : 'absolute',
              top: 0,
              left: 0,
              opacity: isRow ? 1 : 0,
              transition: 'opacity 200ms ease',
            }}
            priority
          />
          <Image
            src={squareLogoSrc}
            alt=''
            width={size}
            height={size}
            style={{
              width: size,
              height: size,
              position: !isRow ? 'relative' : 'absolute',
              top: 0,
              left: 0,
              opacity: isRow ? 0 : 1,
              transition: 'opacity 200ms ease',
            }}
            priority
          />
        </div>
      </a>
    </div>
  );
};

export default memo(LogoWithText);
