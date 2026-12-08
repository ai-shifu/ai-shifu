import { buildLoginRedirectPath } from '@/lib/url-utils';

const PENDING_SIGN_IN_KEY = 'classroom_pending_sign_in';

const getClassroomReturnPath = () =>
  buildLoginRedirectPath(window.location.href);

export const rememberClassroomSignIn = () => {
  try {
    window.sessionStorage.setItem(
      PENDING_SIGN_IN_KEY,
      getClassroomReturnPath(),
    );
  } catch {
    // The original sign-in redirect also works when browser storage is unavailable.
  }
};

export const getPendingClassroomSignIn = () => {
  try {
    const returnPath = getClassroomReturnPath();
    if (window.sessionStorage.getItem(PENDING_SIGN_IN_KEY) === returnPath) {
      return returnPath;
    }
  } catch {
    // This browser could not persist pending sign-in across documents.
  }
  return null;
};

export const clearPendingClassroomSignIn = () => {
  try {
    window.sessionStorage.removeItem(PENDING_SIGN_IN_KEY);
  } catch {
    // Storage availability does not affect successful sign-in.
  }
};
