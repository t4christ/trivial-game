(() => {
  const $ = (id) => document.getElementById(id);
  const game = $('game');
  const song = $('song');
  let state = null;

  const show = (id) => ['ready', 'game', 'checking'].forEach((s) => { $(s).hidden = s !== id; });

  async function post(url, body) {
    const reply = await fetch(url, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', 'X-CSRFToken': game.dataset.csrf },
      body: JSON.stringify(body || {}),
    });
    const data = await reply.json().catch(() => ({}));
    if (!reply.ok) throw Object.assign(new Error(data.error || 'Something went wrong. Please try again.'), { final: reply.status < 500 });
    return data;
  }

  function problem(text) {
    $('problem').textContent = text;
    $('problem').hidden = false;
    $('start').disabled = false;
  }

  $('start').addEventListener('click', async () => {
    $('start').disabled = true;
    $('problem').hidden = true;
    if (song && localStorage.getItem('muted') !== 'yes') song.play().catch(() => {});
    try {
      const data = await post(game.dataset.start);
      state = { ...data, answers: [], ends: performance.now() + data.seconds * 1000 };
      show('game');
      ask();
      tick();
    } catch (error) {
      if (song) song.pause();
      problem(error instanceof TypeError ? 'No connection. Check your network and try again.' : error.message);
    }
  });

  function ask() {
    const at = state.answers.length;
    const { text, options } = state.questions[at];
    $('progress').textContent = `Question ${at + 1} of ${state.questions.length}`;
    $('question').textContent = text;
    $('options').replaceChildren(...Object.entries(options).map(([letter, label]) => {
      const button = document.createElement('button');
      const key = document.createElement('b');
      const words = document.createElement('span');
      button.type = 'button';
      button.className = 'option';
      key.textContent = letter;
      words.textContent = label;
      button.append(key, words);
      button.addEventListener('click', () => answer(letter));
      return button;
    }));
    $('question').focus({ preventScroll: true });
    window.scrollTo(0, 0);
  }

  function answer(letter) {
    if (!state || state.done) return;
    // Ignore a double tap meant for the previous question.
    const now = performance.now();
    if (now - (state.last || 0) < 250) return;
    state.last = now;
    state.answers.push(letter);
    if (state.answers.length === state.questions.length) finish();
    else ask();
  }

  document.addEventListener('keydown', (event) => {
    if (event.ctrlKey || event.metaKey || event.altKey || event.repeat) return;
    const letter = event.key.toUpperCase();
    if (state && !state.done && 'ABCD'.includes(letter) && letter.length === 1) answer(letter);
  });

  function tick() {
    if (state.done) return;
    const left = Math.max(0, state.ends - performance.now());
    $('seconds').textContent = Math.ceil(left / 1000);
    $('time-left').style.transform = `scaleX(${left / (state.seconds * 1000)})`;
    game.classList.toggle('hurry', left < 10000);
    if (left <= 0) finish();
    else setTimeout(tick, 100);
  }

  async function finish() {
    state.done = true;
    if (song) song.pause();
    show('checking');
    $('retry').hidden = true;
    $('checking-note').textContent = 'Keep this page open.';
    for (let attempt = 0; attempt < 3; attempt += 1) {
      try {
        const data = await post(`/game/${state.game}/submit/`, { answers: state.answers });
        window.location.replace(data.result);
        return;
      } catch (error) {
        if (error.final) { $('checking-note').textContent = error.message; return; }
        await new Promise((resolve) => { setTimeout(resolve, 700); });
      }
    }
    $('checking-note').textContent = 'We couldn’t send your answers. Check your connection.';
    $('retry').hidden = false;
  }
  $('retry').addEventListener('click', finish);

  if (song) {
    const label = () => { $('mute').textContent = localStorage.getItem('muted') === 'yes' ? 'Play music' : 'Mute music'; };
    song.volume = 0.5;
    label();
    $('mute').addEventListener('click', () => {
      const mute = localStorage.getItem('muted') !== 'yes';
      localStorage.setItem('muted', mute ? 'yes' : 'no');
      if (mute) song.pause(); else song.play().catch(() => {});
      label();
    });
  }
})();
