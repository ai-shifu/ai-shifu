import { createRoot } from 'react-dom/client';
import { createElement } from 'react';
import i18n from 'i18next';
import { initReactI18next } from 'react-i18next';
import chatCopy from '../../../src/i18n/en-US/modules/chat.json';
import ListenModeSlideRenderer from '@/app/c/[[...id]]/components/chat/ListenModeSlideRenderer';

const root = document.getElementById('root');
if (!root) {
  throw new Error('Classroom layout root is missing');
}

void i18n.use(initReactI18next).init({
  lng: 'en-US',
  fallbackLng: 'en-US',
  resources: {
    'en-US': {
      translation: {
        module: {
          chat: chatCopy,
        },
      },
    },
  },
  interpolation: { escapeValue: false },
});

createRoot(root).render(
  createElement(ListenModeSlideRenderer, {
    variant: 'classroom',
    items: [],
    mobileStyle: true,
    sectionTitle: 'Choose a first step for this lesson',
    chatRef: { current: null },
  }),
);
