const VIDEO_FRAME_SELECTOR = 'iframe[data-tag="video"]';
const SUSPENDED_SRC_ATTR = 'data-suspended-video-src';
const SUSPENDED_HEIGHT_ATTR = 'data-suspended-video-height';
const YOUTUBE_EMBED = /youtube(?:-nocookie)?\.com\/embed\//i;
const YOUTUBE_PAUSE_API = /[?&]enablejsapi=1(?:&|$)/;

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

const suspendMediaElement = (video: HTMLVideoElement): void => {
  if (!video.hasAttribute(SUSPENDED_SRC_ATTR)) {
    video.setAttribute(SUSPENDED_SRC_ATTR, video.getAttribute('src') ?? '');
  }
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
  if (!video.hasAttribute(SUSPENDED_SRC_ATTR)) return;
  const suspended = video.getAttribute(SUSPENDED_SRC_ATTR) ?? '';
  video.removeAttribute(SUSPENDED_SRC_ATTR);
  if (suspended) video.setAttribute('src', suspended);
};

const stopMediaElement = (video: HTMLVideoElement): void => {
  if (pauseMedia(video)) return;
  suspendMediaElement(video);
};

const lockFrameHeight = (iframe: HTMLIFrameElement): void => {
  if (iframe.style.height || iframe.hasAttribute(SUSPENDED_HEIGHT_ATTR)) return;
  const height = iframe.getBoundingClientRect().height;
  if (height <= 0) return;
  iframe.style.height = `${height}px`;
  iframe.setAttribute(SUSPENDED_HEIGHT_ATTR, String(height));
};

const suspendFrame = (iframe: HTMLIFrameElement): void => {
  if (!iframe.hasAttribute(SUSPENDED_SRC_ATTR)) {
    iframe.setAttribute(SUSPENDED_SRC_ATTR, iframe.getAttribute('src') ?? '');
    lockFrameHeight(iframe);
  }
  if (iframe.getAttribute('src') !== 'about:blank') {
    iframe.setAttribute('src', 'about:blank');
  }
};

const restoreFrame = (iframe: HTMLIFrameElement): void => {
  if (!iframe.hasAttribute(SUSPENDED_SRC_ATTR)) return;
  const suspended = iframe.getAttribute(SUSPENDED_SRC_ATTR) ?? '';
  iframe.removeAttribute(SUSPENDED_SRC_ATTR);
  if (suspended) iframe.setAttribute('src', suspended);
  else iframe.removeAttribute('src');
  if (iframe.hasAttribute(SUSPENDED_HEIGHT_ATTR)) {
    iframe.style.height = '';
    iframe.removeAttribute(SUSPENDED_HEIGHT_ATTR);
  }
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
