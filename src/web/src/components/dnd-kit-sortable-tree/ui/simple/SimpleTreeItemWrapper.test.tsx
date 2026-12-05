jest.unmock('i18next');

import React from 'react';
import i18next from 'i18next';
import { act, render, screen } from '@testing-library/react';
import { I18nextProvider } from 'react-i18next';
import { SimpleTreeItemWrapper } from './SimpleTreeItemWrapper';

const outlineCopy = {
  'en-US': jest.requireActual(
    '../../../../../../i18n/en-US/components/outline-tree.json',
  ),
  'zh-CN': jest.requireActual(
    '../../../../../../i18n/zh-CN/components/outline-tree.json',
  ),
};

async function renderHandle(language: 'en-US' | 'zh-CN') {
  const i18n = i18next.createInstance();
  await i18n.init({
    lng: language,
    fallbackLng: false,
    resources: {
      'en-US': {
        translation: { component: { outlineTree: outlineCopy['en-US'] } },
      },
      'zh-CN': {
        translation: { component: { outlineTree: outlineCopy['zh-CN'] } },
      },
    },
    interpolation: { escapeValue: false },
    returnNull: false,
  });
  render(
    <I18nextProvider i18n={i18n}>
      <SimpleTreeItemWrapper
        item={{ id: 'lesson-1' }}
        parent={null}
        depth={1}
        indentationWidth={20}
        isLast={false}
        isOver={false}
        isOverParent={false}
      />
    </I18nextProvider>,
  );
  return i18n;
}

it('names the reorder handle in the active language', async () => {
  const i18n = await renderHandle('en-US');
  expect(screen.getByRole('button', { name: 'Reorder' })).toBeInTheDocument();

  await act(async () => {
    await i18n.changeLanguage('zh-CN');
  });
  expect(screen.getByRole('button', { name: '调整顺序' })).toBeInTheDocument();
});
