import store from 'store';

const TOKEN_KEY = 'token';
const TOKEN_FAKED_KEY = 'token_faked';

const createStore = key => {
  return {
    get: () => {
      return store.get(key);
    },
    set: v => {
      store.set(key, v);
    },
    remove: () => {
      store.remove(key);
    },
  };
};

const createBoolStore = key => {
  return {
    get: () => {
      return !!parseInt(store.get(key));
    },
    set: v => {
      const val = v ? 1 : 0;
      store.set(key, val);
    },
    remove: () => {
      store.remove(key);
    },
  };
};

export const tokenStore = createStore(TOKEN_KEY);
const tokenFakedStore = createBoolStore(TOKEN_FAKED_KEY);

export const isSessionTokenStorageEvent = (event: StorageEvent) =>
  (event.key === TOKEN_KEY || event.key === null) &&
  event.storageArea === window.localStorage;

const readSession = () => ({
  token: tokenStore.get(),
  faked: tokenFakedStore.get(),
});

type LocalSessionTokenListener = (
  previousSession: ReturnType<typeof readSession>,
  token: string,
  navigationPending: boolean,
) => void;
const localSessionTokenListeners = new Set<LocalSessionTokenListener>();

export const subscribeToLocalSessionTokenChanges = (
  listener: LocalSessionTokenListener,
) => {
  localSessionTokenListeners.add(listener);
  return () => {
    localSessionTokenListeners.delete(listener);
  };
};

const notifyLocalSessionTokenChange = (
  previousSession: ReturnType<typeof readSession>,
  navigationPending = false,
) => {
  const token = tokenStore.get() || '';
  if ((previousSession.token || '') !== token) {
    localSessionTokenListeners.forEach(listener =>
      listener(previousSession, token, navigationPending),
    );
  }
};

export const tokenTool = {
  setGuestFlag: (faked: boolean) => tokenFakedStore.set(faked),
  get: readSession,
  set: ({ token, faked }) => {
    const previousSession = readSession();
    tokenStore.set(token);
    tokenFakedStore.set(faked);
    notifyLocalSessionTokenChange(previousSession);
  },
  remove: ({ navigationPending = false } = {}) => {
    const previousSession = readSession();
    tokenStore.remove();
    tokenFakedStore.remove();
    notifyLocalSessionTokenChange(previousSession, navigationPending);
  },
};
