import { act, fireEvent, render, screen } from '@testing-library/react';
import { createInstance } from 'i18next';
import { I18nextProvider } from 'react-i18next';
import englishHeader from '@i18n/en-US/components/header.json';
import frenchHeader from '@i18n/fr-FR/components/header.json';
import { NavHeader } from './NavHeader';

jest.unmock('i18next');

const createPicker = async () => {
  const i18n = createInstance();
  await i18n.init({
    lng: 'en-US',
    resources: {
      'en-US': {
        translation: {
          component: { header: englishHeader },
        },
      },
      'fr-FR': {
        translation: {
          component: { header: frenchHeader },
        },
      },
    },
  });
  return i18n;
};

it('shows a close icon with one accessible name after the language changes', async () => {
  const i18n = await createPicker();
  const onClose = jest.fn();
  const onToggle = jest.fn();
  render(
    <I18nextProvider i18n={i18n}>
      <NavHeader
        showCollapseBtn={false}
        showCloseBtn
        onClose={onClose}
        onToggle={onToggle}
      />
    </I18nextProvider>,
  );

  const close = screen.getByRole('button', { name: 'Close' });
  expect(close).not.toHaveTextContent('X');
  expect(close.querySelector('svg')).toBeInTheDocument();
  expect(
    screen.queryByRole('button', { name: 'Close Close' }),
  ).not.toBeInTheDocument();
  expect(screen.queryByText('X')).not.toBeInTheDocument();

  fireEvent.click(close);
  expect(onClose).toHaveBeenCalledTimes(1);
  expect(onToggle).not.toHaveBeenCalled();

  await act(async () => {
    await i18n.changeLanguage('fr-FR');
  });

  const frenchClose = screen.getByRole('button', { name: 'Fermer' });
  expect(frenchClose).not.toHaveTextContent('X');
  expect(
    screen.queryByRole('button', { name: 'Fermer Fermer' }),
  ).not.toBeInTheDocument();
  expect(
    screen.queryByRole('button', { name: 'Close' }),
  ).not.toBeInTheDocument();
});
