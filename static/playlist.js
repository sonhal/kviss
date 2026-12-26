// Background music from YouTube (with_music.html): a playlist, or one long video that starts over when it ends. The
// game runs in a frame and the player stays out here, so the music plays on while the frame goes from page to page.
// app.js in the frame calls kvissMusic.show() for each page, and what the page is decides how loud the music is.
(() => {
  "use strict";

  const { code, board, playlist, video, shuffle } = document.body.dataset;
  const QUIET = 0.35; // the volume during a question, as a share of the volume on the board
  const FADE_MS = 400;
  const MAX_FAILURES = 10; // this many videos in a row that can't be played: give up
  const VOLUME_KEY = "kviss-musikk-volum";

  // --- the player ---------------------------------------------------------------

  let yt = null; // set when the player is ready
  let wanted = true; // the host wants music (as opposed to having paused it)
  let level = 1; // 1 on the board, QUIET during a question, 0 for a music question and the final
  let volume = 50;
  let now = 0; // the player's volume at this point of a fade
  let problem = "";
  let failures = 0;
  let fading = null, checkStart = null;
  try { volume = Number(localStorage.getItem(VOLUME_KEY) ?? volume); } catch (_) { /* no storage: the default */ }

  const playing = () => Boolean(yt) && [YT.PlayerState.PLAYING, YT.PlayerState.BUFFERING].includes(yt.getPlayerState());
  const audible = () => wanted && level > 0;

  function fadeTo(target, done) {
    clearInterval(fading);
    const from = now, began = performance.now();
    fading = setInterval(() => {
      const p = Math.min(1, (performance.now() - began) / FADE_MS);
      now = from + (target - from) * p;
      yt.setVolume(Math.round(now));
      if (p < 1) return;
      clearInterval(fading);
      fading = null;
      if (done) done();
    }, 40);
  }

  // The browser may block sound until the host has clicked somewhere: then the music counts as paused, and the
  // button starts it. While checkStart is set the player has been told to play, and isn't told again: a second
  // attempt at a video that can't be played would count, and skip, twice.
  function expectStart() {
    clearTimeout(checkStart);
    checkStart = setTimeout(() => {
      checkStart = null;
      if (!playing()) wanted = false;
      paint();
    }, 5000);
  }

  function play(how) {
    expectStart();
    how();
  }

  // Make the player do what `wanted` and `level` say.
  let first = null; // how to start the first time: on a random song
  function update() {
    if (yt && audible()) {
      if (!playing() && checkStart === null) play(first || (() => yt.playVideo()));
      first = null;
      fadeTo(volume * level);
    } else {
      clearTimeout(checkStart);
      checkStart = null;
      if (yt) fadeTo(0, () => { yt.pauseVideo(); paint(); });
    }
    paint();
  }

  function giveUp(text) {
    problem = text;
    wanted = false;
    update();
  }

  function started() {
    if (video) return update();
    const songs = yt.getPlaylist() || [];
    yt.setLoop(true);
    if (shuffle === "yes") {
      yt.setShuffle(true);
      // Shuffling keeps the video that is loaded, the list's first: start on a random one instead.
      if (songs.length) first = () => yt.playVideoAt(Math.floor(Math.random() * songs.length));
    }
    update();
  }

  function createPlayer() {
    const holder = document.createElement("div");
    holder.className = "music-yt";
    holder.setAttribute("aria-hidden", "true");
    holder.append(document.createElement("div"));
    document.body.append(holder);
    const player = new YT.Player(holder.firstElementChild, {
      host: "https://www.youtube-nocookie.com",
      width: 200,
      height: 200,
      ...(video ? { videoId: video } : {}),
      playerVars: {
        ...(video ? {} : { listType: "playlist", list: playlist }), controls: 0, disablekb: 1, fs: 0, rel: 0,
        playsinline: 1, iv_load_policy: 3, origin: location.origin,
      },
      events: {
        onReady: () => { yt = player; yt.unMute(); yt.setVolume(0); started(); },
        onStateChange: (e) => {
          if (e.data === YT.PlayerState.PLAYING) {
            clearTimeout(checkStart);
            checkStart = null;
            failures = 0;
            problem = "";
            // It was slow to start, and a music question has opened meanwhile.
            if (!audible() && !fading) yt.pauseVideo();
          } else if (video && e.data === YT.PlayerState.ENDED && audible()) {
            play(() => { yt.seekTo(0, true); yt.playVideo(); });
          }
          paint();
        },
        onAutoplayBlocked: () => { wanted = false; update(); },
        onError: () => {
          if (video) return giveUp("Videoen kan ikke spilles her");
          failures += 1;
          const songs = (yt && yt.getPlaylist()) || [];
          if (!songs.length) giveUp("Fant ikke spillelisten");
          else if (failures >= Math.min(MAX_FAILURES, songs.length)) giveUp("Spillelisten kan ikke spilles her");
          else play(() => yt.nextVideo()); // the owner doesn't allow this one outside YouTube, or it is gone
        },
      },
    });
  }

  // --- the controls, in the top bar of the page in the frame ----------------------

  let controls = null; // { box, toggle, next, slider } on the page shown now

  function paint() {
    if (!controls) return;
    const on = audible() && (playing() || checkStart !== null);
    controls.toggle.textContent = problem ? `🎵 ${problem}` : on ? "❚❚ Musikk" : "▶ Musikk";
    if (problem) controls.toggle.setAttribute("aria-live", "polite");
    controls.next.hidden = Boolean(video); // one video: nothing to skip to
    controls.next.disabled = !yt || Boolean(problem);
  }

  function addControls(doc) {
    const nav = doc.querySelector(".topbar nav");
    if (!nav) return;
    const box = doc.createElement("span");
    box.className = "playlist-controls";
    const button = (label, onclick) => {
      const el = doc.createElement("button");
      el.type = "button";
      el.className = "tool";
      if (label) el.setAttribute("aria-label", label);
      el.addEventListener("click", onclick);
      box.append(el);
      return el;
    };
    const toggle = button("", () => {
      wanted = !(wanted && playing());
      if (wanted) { problem = ""; failures = 0; }
      update();
    });
    const next = button("Neste sang", () => { wanted = true; play(() => yt.nextVideo()); update(); });
    next.textContent = "⏭";
    const slider = doc.createElement("input");
    slider.type = "range";
    slider.min = 0;
    slider.max = 100;
    slider.value = volume;
    slider.setAttribute("aria-label", "Volum på bakgrunnsmusikken");
    slider.addEventListener("input", () => {
      volume = Number(slider.value);
      try { localStorage.setItem(VOLUME_KEY, String(volume)); } catch (_) { /* only for this page, then */ }
      if (yt && audible()) fadeTo(volume * level);
    });
    box.append(slider);
    nav.prepend(box);
    controls = { box, toggle, next, slider };
  }

  // --- the game in the frame --------------------------------------------------------

  // The game's own pages stay in the frame; anything else (home, a new game) replaces this page, and the music ends.
  const inGame = (url) => url.origin === location.origin
    && [`/brett/${code}`, `/admin/${code}`].some((p) => url.pathname === p || url.pathname.startsWith(`${p}/`));
  // The pages to come back to after a reload; not the addresses forms are posted to.
  const PAGE = new RegExp(`^/(brett|admin)/${code}(/regler|/vertsvisning|/q/\\d+/\\d+)?$`);

  window.kvissMusic = {
    show(win) {
      const doc = win.document;
      const page = doc.body.classList;
      level = doc.querySelector(".music") || page.contains("page-final-round") || page.contains("page-final") ? 0
        : page.contains("page-question") ? QUIET : 1;
      doc.querySelector(".playlist-start")?.remove();
      controls = null;
      if (level) addControls(doc); // nothing to control while the game needs the sound for itself
      document.title = doc.title;
      if (PAGE.test(win.location.pathname)) history.replaceState(null, "", `#${win.location.pathname}`);
      doc.addEventListener("click", (e) => {
        const link = e.target.closest("a[href]");
        if (link && !link.target && !inGame(new URL(link.href))) link.target = "_top";
      });
      update();
    },
  };

  const frame = document.createElement("iframe");
  frame.name = "game";
  frame.title = document.title;
  frame.addEventListener("load", () => {
    let url = null;
    try { url = new URL(frame.contentWindow.location.href); } catch (_) { /* refused, e.g. by a proxy's headers */ }
    if (url && url.href === "about:blank") return;
    if (!url || url.protocol === "chrome-error:") location.replace(board);
    else if (!inGame(url)) location.replace(url.href); // a form led out of the game, e.g. Avslutt spill
    else frame.contentWindow.focus(); // the space bar plays a music question's clip
  });
  const asked = location.hash.slice(1);
  frame.src = PAGE.test(asked) ? asked : board;
  document.body.prepend(frame);

  window.onYouTubeIframeAPIReady = createPlayer;
  const script = document.createElement("script");
  script.src = "https://www.youtube.com/iframe_api";
  script.onerror = () => giveUp("Fikk ikke kontakt med YouTube");
  document.head.append(script);
})();
