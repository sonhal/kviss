// The parts of the YouTube IFrame Player API (https://www.youtube.com/iframe_api) the builder uses.

declare namespace YT {
  const PlayerState: { ENDED: 0; PLAYING: 1 };

  interface PlayerOptions {
    host?: string;
    width?: number;
    height?: number;
    playerVars?: Record<string, string | number>;
    events?: {
      onReady?: (event: { target: Player }) => void;
      onError?: (event: { data: number }) => void;
    };
  }

  class Player {
    constructor(element: HTMLElement | string, options: PlayerOptions);
    loadVideoById(options: { videoId: string; startSeconds?: number }): void;
    stopVideo(): void;
    getCurrentTime(): number;
    getPlayerState(): number;
  }
}

interface Window {
  YT?: { Player?: typeof YT.Player };
  onYouTubeIframeAPIReady?: () => void;
}
