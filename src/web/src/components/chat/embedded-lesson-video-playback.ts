const VIDEO_FRAME_SELECTOR = 'iframe[data-tag="video"]';
const BLANK_FRAME_SRC = 'about:blank';
const YOUTUBE_EMBED = /youtube(?:-nocookie)?\.com\/embed\//i;
const YOUTUBE_PAUSE_API = /[?&]enablejsapi=1(?:&|$)/;

type LessonMedia = HTMLVideoElement | HTMLIFrameElement;

// Lesson markup must not be able to supply or overwrite suspension state.
const suspendedSources = new WeakMap<LessonMedia, string | null>();
const lockedFrameHeights = new WeakMap<HTMLIFrameElement, string>();

type PausablePlayer = {
  pause?: () => void;
};

type PlayerWindow = Window & {
  player?: PausablePlayer;
};

const callPause = (pause: (() => void) | undefined): boolean => {
  if (!pause) return false;
  try {
    pause();
    return true;
  } catch {
    return false;
  }
};

const frameWindow = (iframe: HTMLIFrameElement): Window | null => {
  try {
    return iframe.contentWindow;
  } catch {
    return null;
  }
};

const frameDocument = (iframe: HTMLIFrameElement): Document | null => {
  try {
    return iframe.contentDocument;
  } catch {
    return null;
  }
};

const isVideoFrame = (iframe: HTMLIFrameElement): boolean =>
  iframe.matches(VIDEO_FRAME_SELECTOR);

const pauseMedia = (video: HTMLVideoElement): boolean =>
  callPause(
    typeof video.pause === 'function' ? () => video.pause() : undefined,
  );

const restoreSource = (
  media: LessonMedia,
  placeholder: string | null,
): void => {
  const src = suspendedSources.get(media);
  if (src === undefined) return;
  suspendedSources.delete(media);
  if (media.getAttribute('src') !== placeholder) return;
  if (!src) {
    media.removeAttribute('src');
    return;
  }

  try {
    const { protocol } = new URL(src, media.baseURI);
    if (protocol === 'https:' || protocol === 'http:') {
      media.src = src;
    }
  } catch {
    // Keep malformed sources detached.
  }
};

const suspendMediaElement = (video: HTMLVideoElement): void => {
  const src = video.getAttribute('src');
  if (src === null && suspendedSources.has(video)) return;
  suspendedSources.set(video, src);
  video.removeAttribute('src');
  if (typeof video.load === 'function') {
    try {
      video.load();
    } catch {
      // The resource is already detached.
    }
  }
};

const restoreMediaElement = (video: HTMLVideoElement): void => {
  restoreSource(video, null);
};

const stopMediaElement = (video: HTMLVideoElement): void => {
  if (pauseMedia(video)) return;
  suspendMediaElement(video);
};

const lockFrameHeight = (iframe: HTMLIFrameElement): void => {
  if (iframe.style.height) return;
  const height = iframe.getBoundingClientRect().height;
  if (height <= 0) return;
  iframe.style.height = `${height}px`;
  lockedFrameHeights.set(iframe, iframe.style.height);
};

const suspendFrame = (iframe: HTMLIFrameElement): void => {
  const src = iframe.getAttribute('src');
  if (src === BLANK_FRAME_SRC) return;
  suspendedSources.set(iframe, src);
  lockFrameHeight(iframe);
  iframe.src = BLANK_FRAME_SRC;
};

const restoreFrame = (iframe: HTMLIFrameElement): void => {
  restoreSource(iframe, BLANK_FRAME_SRC);
  const lockedHeight = lockedFrameHeights.get(iframe);
  if (lockedHeight === undefined) return;
  lockedFrameHeights.delete(iframe);
  if (iframe.style.height === lockedHeight) iframe.style.height = '';
};

const framePlayer = (iframe: HTMLIFrameElement): PausablePlayer | undefined => {
  try {
    return (frameWindow(iframe) as PlayerWindow | null)?.player;
  } catch {
    return undefined;
  }
};

const pauseYouTubeFrame = (iframe: HTMLIFrameElement): boolean => {
  const src = iframe.getAttribute('src') ?? '';
  if (!YOUTUBE_EMBED.test(src) || !YOUTUBE_PAUSE_API.test(src)) return false;
  const playerWindow = frameWindow(iframe);
  if (!playerWindow || typeof playerWindow.postMessage !== 'function') {
    return false;
  }
  return callPause(() => {
    playerWindow.postMessage(
      JSON.stringify({ event: 'command', func: 'pauseVideo', args: '' }),
      '*',
    );
  });
};

const pauseFrame = (iframe: HTMLIFrameElement): boolean => {
  const doc = frameDocument(iframe);
  const videos = doc ? Array.from(doc.querySelectorAll('video')) : [];
  if (videos.length > 0 && videos.every(pauseMedia)) return true;
  const player = framePlayer(iframe);
  const pause = player?.pause;
  if (typeof pause === 'function' && callPause(() => pause.call(player))) {
    return true;
  }
  return pauseYouTubeFrame(iframe);
};

const syncVideoFrame = (iframe: HTMLIFrameElement, active: boolean): void => {
  if (active) {
    restoreFrame(iframe);
    frameDocument(iframe)
      ?.querySelectorAll('video')
      .forEach(restoreMediaElement);
    return;
  }
  if (pauseFrame(iframe)) return;
  suspendFrame(iframe);
};

/**
 * Pause lesson videos when the Learning Simulation pane is inactive.
 * A frame with no pause API is blanked in place so the transcript and answers
 * stay mounted.
 */
export const syncEmbeddedLessonVideoPlayback = (
  root: ParentNode,
  active: boolean,
): void => {
  root.querySelectorAll('video').forEach(video => {
    if (active) restoreMediaElement(video);
    else stopMediaElement(video);
  });

  root.querySelectorAll('iframe').forEach(iframe => {
    if (isVideoFrame(iframe)) {
      syncVideoFrame(iframe, active);
      return;
    }
    const doc = frameDocument(iframe);
    if (!doc || doc === root) return;
    syncEmbeddedLessonVideoPlayback(doc, active);
  });
};
