import { syncEmbeddedLessonVideoPlayback } from './embedded-lesson-video-playback';

const appendVideoFrame = (src: string, title: string) => {
  const iframe = document.createElement('iframe');
  iframe.setAttribute('data-tag', 'video');
  iframe.setAttribute('title', title);
  iframe.setAttribute('src', src);
  return iframe;
};

const unpausableVideo = (src: string) => {
  const video = document.createElement('video');
  video.setAttribute('src', src);
  Object.defineProperty(video, 'pause', { value: undefined });
  video.load = jest.fn();
  return video;
};

const measuredFrame = (src: string) => {
  const iframe = appendVideoFrame(src, 'Lesson');
  Object.defineProperty(iframe, 'getBoundingClientRect', {
    value: () => ({ height: 180 }),
  });
  return iframe;
};

const frameBody = (iframe: HTMLIFrameElement) => {
  const doc = iframe.contentDocument;
  if (!doc) throw new Error(`missing document for ${iframe.title}`);
  if (!doc.documentElement) doc.append(doc.createElement('html'));
  if (!doc.body) doc.documentElement.append(doc.createElement('body'));
  return doc.body;
};

const mountPlaybackRoot = () => {
  const scroller = document.createElement('div');
  scroller.scrollTop = 320;
  const transcript = document.createElement('p');
  transcript.textContent = 'Where the explanation stays';
  const answer = document.createElement('input');
  answer.value = 'My draft response';
  scroller.append(transcript, answer);
  document.body.append(scroller);
  return { scroller, transcript, answer };
};

describe('embedded lesson video playback', () => {
  afterEach(() => {
    document.body.replaceChildren();
  });

  test('ignores suspension attributes on nodes it never suspended', () => {
    const root = document.createElement('div');
    const iframe = appendVideoFrame('about:blank', 'Blank lesson');
    iframe.style.height = '120px';
    iframe.dataset.suspendedVideoHeight = '420px';
    iframe.dataset.suspendedVideoSrc = '/other-lesson.html';
    const video = document.createElement('video');
    video.dataset.suspendedVideoSrc = '/other-clip.mp4';
    root.append(iframe, video);

    syncEmbeddedLessonVideoPlayback(root, true);

    expect(iframe.getAttribute('src')).toBe('about:blank');
    expect(iframe.style.height).toBe('120px');
    expect(video.hasAttribute('src')).toBe(false);
  });

  test('restores only the original sources and layout across repeated syncs', () => {
    const root = document.createElement('div');
    const iframe = measuredFrame('lessons/player.html?part=2');
    const video = unpausableVideo('https://media.example/clip.mp4');
    root.append(iframe, video);

    syncEmbeddedLessonVideoPlayback(root, false);
    syncEmbeddedLessonVideoPlayback(root, false);
    expect(iframe.getAttribute('src')).toBe('about:blank');
    expect(iframe.style.height).toBe('180px');
    expect(video.hasAttribute('src')).toBe(false);

    iframe.dataset.suspendedVideoHeight = '420px';
    iframe.dataset.suspendedVideoSrc = '/other-lesson.html';
    video.dataset.suspendedVideoSrc = '/other-clip.mp4';
    syncEmbeddedLessonVideoPlayback(root, true);
    syncEmbeddedLessonVideoPlayback(root, true);

    expect(iframe.getAttribute('src')).toBe('lessons/player.html?part=2');
    expect(iframe.style.height).toBe('');
    expect(video.getAttribute('src')).toBe('https://media.example/clip.mp4');
  });

  test('keeps sources and layout updated while the pane was inactive', () => {
    const root = document.createElement('div');
    const iframe = measuredFrame('/first.html');
    const video = unpausableVideo('/first.mp4');
    root.append(iframe, video);

    syncEmbeddedLessonVideoPlayback(root, false);
    iframe.src = '/next.html';
    iframe.style.height = '240px';
    video.src = '/next.mp4';
    syncEmbeddedLessonVideoPlayback(root, true);

    expect(iframe.getAttribute('src')).toBe('/next.html');
    expect(iframe.style.height).toBe('240px');
    expect(video.getAttribute('src')).toBe('/next.mp4');
  });

  test.each(['java\tScript:', 'data:text/html,placeholder', 'https://['])(
    'leaves unsafe sources suspended for %s',
    src => {
      const root = document.createElement('div');
      const iframe = appendVideoFrame(src, 'Lesson');
      const video = unpausableVideo(src);
      root.append(iframe, video);

      syncEmbeddedLessonVideoPlayback(root, false);
      syncEmbeddedLessonVideoPlayback(root, true);

      expect(iframe.getAttribute('src')).toBe('about:blank');
      expect(video.hasAttribute('src')).toBe(false);
    },
  );

  test('pauses a playing lesson video and blanks a frame with no pause API', () => {
    const { scroller, transcript, answer } = mountPlaybackRoot();
    const pausable = appendVideoFrame('/lesson-video.html', 'Pausable lesson');
    const external = appendVideoFrame(
      'https://player.example/embed/lesson',
      'External lesson',
    );
    const slide = document.createElement('iframe');
    slide.className = 'content-render-iframe';
    slide.setAttribute('src', '/slide.html');
    scroller.append(pausable, external, slide);

    const lessonVideo = pausable.contentDocument!.createElement('video');
    let lessonPaused = false;
    const pauseLesson = jest.fn(() => {
      lessonPaused = true;
    });
    const playLesson = jest.fn();
    Object.defineProperty(lessonVideo, 'paused', {
      configurable: true,
      get: () => lessonPaused,
    });
    Object.defineProperty(lessonVideo, 'pause', {
      configurable: true,
      value: pauseLesson,
    });
    Object.defineProperty(lessonVideo, 'play', {
      configurable: true,
      value: playLesson,
    });
    frameBody(pausable).append(lessonVideo);

    const slideVideo = slide.contentDocument!.createElement('video');
    const pauseSlide = jest.fn();
    Object.defineProperty(slideVideo, 'pause', {
      configurable: true,
      value: pauseSlide,
    });
    frameBody(slide).append(slideVideo);

    Object.defineProperty(external, 'contentDocument', {
      configurable: true,
      get() {
        throw new DOMException('blocked', 'SecurityError');
      },
    });
    Object.defineProperty(external, 'contentWindow', {
      configurable: true,
      get() {
        throw new DOMException('blocked', 'SecurityError');
      },
    });

    syncEmbeddedLessonVideoPlayback(scroller, true);
    expect(pauseLesson).not.toHaveBeenCalled();
    expect(external.getAttribute('src')).toBe(
      'https://player.example/embed/lesson',
    );

    syncEmbeddedLessonVideoPlayback(scroller, false);

    expect(pauseLesson).toHaveBeenCalledTimes(1);
    expect(lessonPaused).toBe(true);
    expect(playLesson).not.toHaveBeenCalled();
    expect(pausable.getAttribute('src')).toBe('/lesson-video.html');
    expect(frameBody(pausable).contains(lessonVideo)).toBe(true);
    expect(pauseSlide).toHaveBeenCalledTimes(1);
    expect(slide.getAttribute('src')).toBe('/slide.html');
    expect(external.getAttribute('src')).toBe('about:blank');
    expect(scroller.scrollTop).toBe(320);
    expect(answer.value).toBe('My draft response');
    expect(answer.isConnected).toBe(true);
    expect(transcript.isConnected).toBe(true);
    expect(scroller).toHaveTextContent('Where the explanation stays');

    syncEmbeddedLessonVideoPlayback(scroller, true);

    expect(playLesson).not.toHaveBeenCalled();
    expect(external.getAttribute('src')).toBe(
      'https://player.example/embed/lesson',
    );
    expect(scroller.scrollTop).toBe(320);
    expect(answer.value).toBe('My draft response');
  });

  test('uses a player pause API without blanking the frame', () => {
    const root = document.createElement('div');
    document.body.append(root);
    const iframe = appendVideoFrame('/player.html', 'Player lesson');
    root.append(iframe);
    const pause = jest.fn();
    const playerWindow = iframe.contentWindow as Window & {
      player?: { pause: () => void };
    };
    playerWindow.player = { pause };

    syncEmbeddedLessonVideoPlayback(root, false);

    expect(pause).toHaveBeenCalledTimes(1);
    expect(iframe.getAttribute('src')).toBe('/player.html');
  });

  test('pauses a YouTube embed that exposes the player API', () => {
    const root = document.createElement('div');
    const iframe = appendVideoFrame(
      'https://www.youtube.com/embed/lesson?enablejsapi=1',
      'YouTube lesson',
    );
    root.append(iframe);
    const postMessage = jest.fn();
    Object.defineProperty(iframe, 'contentDocument', {
      configurable: true,
      get() {
        throw new DOMException('blocked', 'SecurityError');
      },
    });
    Object.defineProperty(iframe, 'contentWindow', {
      configurable: true,
      get: () => ({ postMessage }),
    });

    syncEmbeddedLessonVideoPlayback(root, false);

    expect(postMessage).toHaveBeenCalledWith(
      JSON.stringify({ event: 'command', func: 'pauseVideo', args: '' }),
      '*',
    );
    expect(iframe.getAttribute('src')).toContain('enablejsapi=1');
  });

  test('pauses a YouTube embed when the player getter throws', () => {
    const root = document.createElement('div');
    const iframe = appendVideoFrame(
      'https://www.youtube.com/embed/lesson?enablejsapi=1',
      'YouTube lesson',
    );
    root.append(iframe);
    const postMessage = jest.fn();
    const playerWindow = {};
    Object.defineProperty(playerWindow, 'player', {
      configurable: true,
      get() {
        throw new DOMException('blocked', 'SecurityError');
      },
    });
    Object.defineProperty(playerWindow, 'postMessage', {
      configurable: true,
      value: postMessage,
    });
    Object.defineProperty(iframe, 'contentDocument', {
      configurable: true,
      get() {
        throw new DOMException('blocked', 'SecurityError');
      },
    });
    Object.defineProperty(iframe, 'contentWindow', {
      configurable: true,
      get: () => playerWindow,
    });

    syncEmbeddedLessonVideoPlayback(root, false);

    expect(postMessage).toHaveBeenCalledWith(
      JSON.stringify({ event: 'command', func: 'pauseVideo', args: '' }),
      '*',
    );
    expect(iframe.getAttribute('src')).toContain('enablejsapi=1');
  });

  test('blanks a YouTube embed that has no pause API', () => {
    const root = document.createElement('div');
    const iframe = appendVideoFrame(
      'https://www.youtube.com/embed/lesson',
      'YouTube lesson',
    );
    root.append(iframe);
    Object.defineProperty(iframe, 'contentDocument', {
      configurable: true,
      get() {
        throw new DOMException('blocked', 'SecurityError');
      },
    });
    Object.defineProperty(iframe, 'contentWindow', {
      configurable: true,
      get() {
        throw new DOMException('blocked', 'SecurityError');
      },
    });

    syncEmbeddedLessonVideoPlayback(root, false);

    expect(iframe.getAttribute('src')).toBe('about:blank');
    syncEmbeddedLessonVideoPlayback(root, true);
    expect(iframe.getAttribute('src')).toBe(
      'https://www.youtube.com/embed/lesson',
    );
  });

  test('pauses a lesson video element that is not inside a frame', () => {
    const root = document.createElement('div');
    document.body.append(root);
    const video = document.createElement('video');
    const pause = jest.fn();
    Object.defineProperty(video, 'pause', { configurable: true, value: pause });
    video.setAttribute('src', '/clip.mp4');
    root.append(video);

    syncEmbeddedLessonVideoPlayback(root, false);

    expect(pause).toHaveBeenCalledTimes(1);
    expect(video.getAttribute('src')).toBe('/clip.mp4');
    expect(video.isConnected).toBe(true);
  });
});
