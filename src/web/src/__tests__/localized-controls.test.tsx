import { act, fireEvent, render, screen, within } from '@testing-library/react';
import { createInstance } from 'i18next';
import { I18nextProvider } from 'react-i18next';
import englishNavigation from '@i18n/en-US/components/navigation.json';
import frenchNavigation from '@i18n/fr-FR/components/navigation.json';
import englishChat from '@i18n/en-US/modules/chat.json';
import chineseChat from '@i18n/zh-CN/modules/chat.json';
import frenchChat from '@i18n/fr-FR/modules/chat.json';
import frenchCore from '@i18n/fr-FR/common/core.json';
import InteractionBlock from '@/components/chat/InteractionBlock';
import { Breadcrumb } from '@/components/ui/Breadcrumb';
import { Pagination } from '@/components/ui/Pagination';

jest.unmock('i18next');

const createPicker = async () => {
  const i18n = createInstance();
  await i18n.init({
    lng: 'en-US',
    resources: {
      'en-US': {
        translation: {
          component: { navigation: englishNavigation },
          module: { chat: englishChat },
        },
      },
      'zh-CN': { translation: { module: { chat: chineseChat } } },
      'fr-FR': {
        translation: {
          component: { navigation: frenchNavigation },
          module: { chat: frenchChat },
          common: { core: frenchCore },
        },
      },
    },
  });
  return i18n;
};

it('updates breadcrumb and pagination landmark names as the interface language changes', async () => {
  const i18n = await createPicker();
  render(
    <I18nextProvider i18n={i18n}>
      <Breadcrumb />
      <Pagination />
      <Pagination aria-label='Custom navigation' />
    </I18nextProvider>,
  );

  expect(
    screen.getByRole('navigation', { name: 'Breadcrumb' }),
  ).toBeInTheDocument();
  expect(
    screen.getByRole('navigation', { name: 'Pagination' }),
  ).toBeInTheDocument();
  await act(async () => {
    await i18n.changeLanguage('fr-FR');
  });
  expect(
    screen.getByRole('navigation', { name: 'Fil d’Ariane' }),
  ).toBeInTheDocument();
  expect(
    screen.getByRole('navigation', { name: 'Pagination des résultats' }),
  ).toBeInTheDocument();
  expect(
    screen.getByRole('navigation', { name: 'Custom navigation' }),
  ).toBeInTheDocument();
});

it('names the Ask button once as the interface language changes', async () => {
  const i18n = await createPicker();
  render(
    <I18nextProvider i18n={i18n}>
      <InteractionBlock
        shifu_bid='course-1'
        element_bid='element-1'
      />
    </I18nextProvider>,
  );

  const askButton = screen.getByRole('button', { name: 'Ask' });
  expect(askButton.querySelector('img')).toHaveAttribute('alt', '');
  await act(async () => {
    await i18n.changeLanguage('zh-CN');
  });
  expect(screen.getByRole('button', { name: '追问' })).toBe(askButton);
  await act(async () => {
    await i18n.changeLanguage('fr-FR');
  });
  expect(screen.getByRole('button', { name: 'Demander' })).toBeInTheDocument();
  expect(
    screen.queryByRole('button', { name: 'Ask Ask' }),
  ).not.toBeInTheDocument();
  expect(
    screen.queryByRole('button', { name: 'Demander Demander' }),
  ).not.toBeInTheDocument();
});

it('localizes the regeneration button and still confirms before regenerating', async () => {
  const i18n = await createPicker();
  const onRefresh = jest.fn();
  render(
    <I18nextProvider i18n={i18n}>
      <InteractionBlock
        shifu_bid='course-1'
        element_bid='element-1'
        showGenerateBtn
        disableAskButton
        onRefresh={onRefresh}
      />
    </I18nextProvider>,
  );

  expect(
    screen.getByRole('button', { name: 'Regenerate' }),
  ).toBeInTheDocument();
  await act(async () => {
    await i18n.changeLanguage('fr-FR');
  });
  fireEvent.click(screen.getByRole('button', { name: 'Régénérer' }));
  expect(onRefresh).not.toHaveBeenCalled();
  const confirmation = screen.getByRole('dialog');
  fireEvent.click(within(confirmation).getByRole('button', { name: 'OK' }));
  expect(onRefresh).toHaveBeenCalledWith('element-1');
});
