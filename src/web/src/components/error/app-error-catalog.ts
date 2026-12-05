import arabic from '@i18n/ar-SA/common/errors.json';
import german from '@i18n/de-DE/common/errors.json';
import english from '@i18n/en-US/common/errors.json';
import spanish from '@i18n/es-ES/common/errors.json';
import french from '@i18n/fr-FR/common/errors.json';
import thai from '@i18n/th-TH/common/errors.json';
import urdu from '@i18n/ur-PK/common/errors.json';
import chinese from '@i18n/zh-CN/common/errors.json';

// Bundle only the small crash catalog so errors still render if the i18n API fails.
const appErrorCatalogs: Record<string, typeof english> = {
  'ar-SA': arabic,
  'de-DE': german,
  'en-US': english,
  'es-ES': spanish,
  'fr-FR': french,
  'th-TH': thai,
  'ur-PK': urdu,
  'zh-CN': chinese,
};

export const getAppErrorCatalog = (language: string) =>
  (appErrorCatalogs[language] ?? english).appError;
