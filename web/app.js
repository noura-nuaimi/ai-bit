// AIbit interface logic. The layout and styles are the original prototype's
// (original.css); this file fills them with live data from the backend.
// Every rule (XP, levels, quiz attempts, For You) is decided by the server.

const CAT_COLORS = { trends: '#7c6af7', tools: '#6af7c8', enterprise: '#f7c86a', global: '#f76ac8',
  events: '#6af7f7', research: '#a78bfa', arabworld: '#f59e0b' };
const STAGES = [['Baby', 1, 0], ['Toddler', 5, 1000], ['Child', 10, 2500], ['Teen', 20, 5000], ['Adult', 35, 9000], ['Master', 50, 15000]];
const SNAPSHOT_KEY = 'aibit_last_view';

let getToken = async () => null;   // replaced after sign-in in the hosted version
let signOut = null;                // set in the hosted version
let hosted = false;                // true when accounts are on (the shared, online version)
let view = null;                   // the edition on screen (an /api/edition answer)
let currentCat = 'foryou';
let unreadOnly = false;
const editions = new Map();        // date -> view, so switching dates is instant
const $ = (id) => document.getElementById(id);

const api = {
  async call(method, path, body) {
    const headers = body ? { 'Content-Type': 'application/json' } : {};
    const token = await getToken();
    if (token) headers.Authorization = `Bearer ${token}`;
    const response = await fetch(path, { method, headers, body: body ? JSON.stringify(body) : undefined });
    const data = await response.json().catch(() => ({}));
    if (!response.ok) throw new Error(data.detail || `Request failed (${response.status})`);
    return data;
  },
  edition: (date) => api.call('GET', '/api/edition' + (date ? `?date=${date}` : '')),
  read: (id) => api.call('POST', `/api/stories/${id}/read`),
  like: (id, liked) => api.call('POST', `/api/stories/${id}/like`, { liked }),
  quiz: (id, choice) => api.call('POST', `/api/stories/${id}/quiz`, { choice }),
  profile: (changes) => api.call('PUT', '/api/profile', changes),
  collect: () => api.call('POST', '/api/collect'),
  status: () => api.call('GET', '/api/status'),
  rewards: () => api.call('GET', '/api/rewards'),
};

function el(tag, attrs = {}, ...children) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(attrs)) {
    if (key === 'class') node.className = value;
    else if (key.startsWith('on')) node.addEventListener(key.slice(2), value);
    else if (value !== false && value != null) node.setAttribute(key, value);
  }
  for (const child of children) node.append(child);
  return node;
}

function toast(message) {
  const node = el('div', { class: 'xp-toast' }, message);
  $('toast-container').append(node);
  setTimeout(() => node.remove(), 4500);
}

const shortDate = (iso) => new Date(iso).toLocaleDateString('en-GB', { day: 'numeric', month: 'short', year: 'numeric' });

// A small copy of the last screen is kept on the device, so the app shows
// something at once when it is opened and then refreshes from the server.
function saveSnapshot() {
  try { localStorage.setItem(SNAPSHOT_KEY, JSON.stringify(view)); } catch (error) { /* a convenience only */ }
}
function readSnapshot() {
  try { return JSON.parse(localStorage.getItem(SNAPSHOT_KEY)); } catch (error) { return null; }
}

// ---- loading ---------------------------------------------------------------------

let loadedAt = 0;

async function load(date) {
  const wanted = date || null;
  if (!wanted) loadedAt = Date.now();
  if (wanted && editions.has(wanted)) {          // show the copy we already have, then refresh it
    view = editions.get(wanted);
    render();
  }
  let fresh;
  try {
    fresh = await api.edition(wanted);
  } catch (error) {
    if (!view) showNotice('AIbit cannot reach its server. Check your connection and open it again.');
    return;
  }
  editions.set(fresh.date, fresh);
  if (view && wanted && view.date !== fresh.date) return;     // the reader has moved to another date
  view = fresh;
  if (view.visit.missed_days > 0) toast(`${view.visit.missed_days} missed day(s): -${view.visit.missed_days * 10} XP`);
  else if (view.visit.first_visit_today) toast('+5 XP DAILY VISIT');
  if (!view.for_you.length && currentCat === 'foryou') currentCat = 'all';
  render();
  if (view.date === view.today) saveSnapshot();
  const index = view.dates.indexOf(view.date);                // fetch the day before quietly
  if (index > 0 && !editions.has(view.dates[index - 1])) {
    api.edition(view.dates[index - 1]).then((earlier) => editions.set(earlier.date, earlier)).catch(() => {});
  }
}

function render() {
  renderProgress(view.progress);
  renderDateNav();
  renderNotice();
  renderTabs();
  renderNews();
  renderGoals();
}

// ---- my Bit ----------------------------------------------------------------------

function renderProgress(p) {
  view.progress = p;
  for (const copy of editions.values()) copy.progress = p;
  $('player-name-display').textContent = p.name.toUpperCase();
  $('streak-display').replaceChildren(el('span', { class: 'em' }, '🔥'), ` ${p.streak} day streak`);
  $('xp-text').textContent = p.next_level_xp ? `${p.xp} / ${p.next_level_xp}` : `${p.xp}`;
  $('xp-bar').style.width = p.next_level_xp ? `${Math.min(100, (p.xp / p.next_level_xp) * 100)}%` : '100%';
  $('pet-level').textContent = `LVL ${p.level}`;
  $('pet-stage-name').textContent = p.stage.toUpperCase();
  $('stat-level').textContent = p.level;
  $('stat-xp').textContent = p.xp;
  $('stat-read').textContent = p.articles_read;
  $('stat-streak').textContent = p.streak;
  const unread = view.stories.filter((s) => !s.read).length;
  $('bit-status').textContent = unread ? `${unread} new stories to explore` : 'All caught up for today';
  $('streak-dots').replaceChildren(...p.last_seven_days.map((day) => el('div', {
    class: 'streak-dot' + (day.date === view.today ? ' today' : day.visited ? ' done' : ''), title: day.date })));
}

function renderGoals() {
  const today = view.stories.filter((s) => s.read);
  const solved = view.stories.filter((s) => s.quiz && s.quiz.solved).length;
  const done = {
    login: true, read3: today.length >= 3,
    cats3: new Set(today.map((s) => s.category)).size >= 3, quiz1: solved >= 1,
  };
  // A goal is only shown when today's edition makes it possible.
  const possible = {
    login: true, read3: view.stories.length >= 3,
    cats3: new Set(view.stories.map((s) => s.category)).size >= 3,
    quiz1: view.stories.some((s) => s.quiz),
  };
  document.querySelectorAll('#daily-checklist .checklist-item').forEach((item) => {
    item.hidden = !possible[item.dataset.goal];
    item.classList.toggle('done', Boolean(done[item.dataset.goal]));
  });
}

// ---- date arrows and the notice for a missing edition -----------------------------------

function renderDateNav() {
  const dates = view.dates;
  const index = dates.indexOf(view.date);
  $('edition-date').textContent = view.date === view.today ? 'Today' : shortDate(view.date + 'T12:00:00');
  $('prev-day').disabled = index === 0 || !dates.length;
  $('next-day').disabled = index === -1 || index >= dates.length - 1;
  $('prev-day').onclick = () => load(index === -1 ? dates[dates.length - 1] : dates[index - 1]);
  $('next-day').onclick = () => load(dates[index + 1]);
}

// ---- calendar: tap the date to see the month, with a dot for every edition ---------------------

let calendarMonth = null;       // first day of the month on show
function openCalendar() {
  const status = Object.fromEntries((view.calendar || []).map((day) => [day.date, day]));
  if (!calendarMonth) calendarMonth = new Date(view.date.slice(0, 7) + '-01T12:00:00');
  const year = calendarMonth.getFullYear();
  const month = calendarMonth.getMonth();
  const cells = ['Mo', 'Tu', 'We', 'Th', 'Fr', 'Sa', 'Su'].map((name) => el('div', { class: 'cal-head' }, name));
  const offset = (new Date(year, month, 1).getDay() + 6) % 7;          // weeks start on Monday
  for (let i = 0; i < offset; i += 1) cells.push(el('div', {}));
  const daysInMonth = new Date(year, month + 1, 0).getDate();
  for (let day = 1; day <= daysInMonth; day += 1) {
    const iso = `${year}-${String(month + 1).padStart(2, '0')}-${String(day).padStart(2, '0')}`;
    const edition = status[iso];
    const state = !edition ? '' : edition.read >= edition.stories ? ' done' : ' pending';
    const cell = el('button', { class: 'cal-day' + state + (iso === view.date ? ' shown' : ''), disabled: edition ? null : '' },
      String(day), edition ? el('span', { class: 'cal-dot' }) : '');
    if (edition) {
      cell.title = `${edition.read} of ${edition.stories} read`;
      cell.onclick = () => { $('feature-dialog').close(); calendarMonth = null; load(iso); };
    }
    cells.push(cell);
  }
  const move = (step) => () => { calendarMonth = new Date(year, month + step, 1, 12); openCalendar(); };
  openDialog('', calendarMonth.toLocaleDateString('en-GB', { month: 'long', year: 'numeric' }), 'calendar',
    el('div', { class: 'cal-nav' }, el('button', { class: 'feature-button', onclick: move(-1) }, '◀'),
      el('button', { class: 'feature-button', onclick: move(1) }, '▶')),
    el('div', { class: 'cal-grid' }, ...cells),
    el('div', { class: 'cal-legend' }, el('span', { class: 'cal-dot done' }), 'All read',
      el('span', { class: 'cal-dot pending' }), 'Stories left'));
}
$('edition-date').onclick = () => { if (view) { calendarMonth = null; openCalendar(); } };

function showNotice(text, canCollect = false) {
  $('edition-notice').hidden = !text;
  $('edition-notice-text').textContent = text || '';
  $('daily-update-button').hidden = !canCollect;
}

function renderNotice() {
  if (view.due) showNotice('Today’s edition has not been collected yet.', true);
  else if (!view.exists) showNotice(`Today’s edition arrives at ${view.edition_time}.`);
  else showNotice('');
}

$('daily-update-button').onclick = async (event) => {
  const button = event.currentTarget;
  button.disabled = true;
  button.textContent = 'Collecting… this takes a few minutes';
  try { await api.collect(); editions.clear(); await load(); } catch (error) { toast(error.message); }
  button.disabled = false;
  button.textContent = '↻ Collect today’s news';
};

// ---- tabs and stories ----------------------------------------------------------------

function storiesFor(cat) {
  let stories;
  if (cat === 'all') stories = view.stories;
  else if (cat === 'foryou') stories = view.for_you.map((id) => view.stories.find((s) => s.id === id)).filter(Boolean);
  else stories = view.stories.filter((s) => s.category === cat);
  if (cat === 'events') stories = [...stories].sort((a, b) => a.published_at.localeCompare(b.published_at));   // closest date first
  else if (cat !== 'foryou') stories = [...stories].sort((a, b) => Boolean(b.quiz) - Boolean(a.quiz));        // stories with a quiz first
  return unreadOnly ? stories.filter((s) => !s.read) : stories;
}

function renderTabs() {
  document.querySelectorAll('.cat-btn').forEach((button) => {
    const cat = button.dataset.cat;
    button.classList.toggle('active', cat === currentCat);
    if (CAT_COLORS[cat]) button.style.setProperty('--cat-color', CAT_COLORS[cat]);
    button.onclick = () => { currentCat = cat; renderTabs(); renderNews(); };
  });
  $('unread-filter').classList.toggle('active', unreadOnly);
  $('unread-filter').setAttribute('aria-pressed', String(unreadOnly));
}
$('unread-filter').onclick = () => { unreadOnly = !unreadOnly; renderTabs(); renderNews(); };

function renderNews() {
  const area = $('news-area');
  const stories = storiesFor(currentCat);
  const unread = stories.filter((s) => !s.read).length;
  area.replaceChildren(el('div', { class: 'news-feed-meta' },
    el('span', {}, ''), el('span', {}, unreadOnly ? `${unread} unread` : `${stories.length} stories · ${unread} unread`)));
  if (!stories.length) {
    const message = !view.exists ? 'No edition for this date yet.'
      : unreadOnly ? 'Nothing unread here. Nice work.'
      : currentCat === 'foryou' ? 'You have read everything picked for you today.' : 'Nothing new in this category today.';
    area.append(el('div', { class: 'empty-feed' }, message));
    return;
  }
  area.append(el('div', { class: 'news-grid', id: 'news-grid' }, ...stories.map(storyCard)));
}

function storyCard(story) {
  const card = el('div', { class: 'news-card' + (story.read ? ' read' : '') + (story.in_uae ? ' local-event' : '') });
  card.style.setProperty('--cat-color', CAT_COLORS[story.category]);
  card.append(
    el('div', { class: 'story-flags' },
      el('div', { class: 'news-cat-tag' }, view.categories[story.category]),
      story.in_uae ? el('span', { class: 'local-event-badge' }, '🇦🇪 In your country · UAE') : '',
      story.brief_origin === 'model' ? el('span', { class: 'ai-tag', title: 'This summary was written by an AI model from the source text' }, 'AI summary') : '',
      story.quiz ? el('span', { class: 'ai-tag quiz-tag' }, story.quiz.solved ? 'Quiz ✓' : 'Quiz') : '',
      ),
    el('h2', { class: 'news-headline' }, story.title));
  if (story.is_event) card.append(el('div', { class: 'event-details' },
    el('span', {}, 'Starts ' + shortDate(story.published_at)), story.place ? el('span', {}, story.place) : ''));
  if (story.brief) card.append(el('p', { class: 'news-brief' }, story.brief));
  if (story.detail) {
    card.classList.add('has-detail');
    card.append(el('div', { class: 'news-detail' }, el('strong', {}, 'From the source'), el('p', {}, story.detail)),
      el('div', { class: 'detail-hint' }, 'Tap to read more'));
    card.addEventListener('click', (event) => {
      if (event.target.closest('button, a')) return;          // the buttons keep their own job
      const open = card.classList.toggle('open');
      card.querySelector('.detail-hint').textContent = open ? 'Tap to close' : 'Tap to read more';
    });
  }

  const buttons = el('div', { class: 'news-btns' });
  if (!story.read) {
    buttons.append(el('button', { class: 'read-btn', onclick: () => markRead(story) }, `Read · +${story.xp} XP`));
  } else if (story.quiz) {
    buttons.append(el('button', { class: 'quiz-btn', onclick: () => openQuiz(story) },
      story.quiz.finished ? (story.quiz.solved ? '✓ Quiz complete' : 'Quiz finished') : 'Check your reading'));
  }
  buttons.append(
    el('button', { class: 'read-btn' + (story.liked ? ' liked' : ''), 'aria-pressed': String(story.liked),
      onclick: () => toggleLike(story) }, story.liked ? '♥ Liked' : '♡ Like'),
    el('button', { class: 'read-btn', onclick: () => share(story) }, 'Share ↗'),
    el('a', { class: 'read-btn', href: story.url, target: '_blank', rel: 'noopener noreferrer' },
      story.brief_origin === 'model' ? 'Source ↗' : 'Read more ↗'));
  card.append(el('div', { class: 'news-footer' },
    el('div', { class: 'news-source' }, `${story.source} · ${shortDate(story.published_at)}`), buttons));
  return card;
}

async function markRead(story) {
  try {
    const result = await api.read(story.id);
    story.read = true;
    toast(result.xp_earned ? `+${result.xp_earned} XP` : 'XP LIMIT FOR THIS EDITION REACHED');
    celebrate(view.progress, result.progress, result.new_rewards);
    renderProgress(result.progress); renderNews(); renderGoals();
    if (view.date === view.today) saveSnapshot();
  } catch (error) { toast(error.message); }
}

async function toggleLike(story) {
  try {
    story.liked = (await api.like(story.id, !story.liked)).liked;      // shapes tomorrow's For you picks
    renderNews();
  } catch (error) { toast(error.message); }
}

async function share(story) {
  const text = `${story.title}\n${story.url}`;
  try {
    if (navigator.share) await navigator.share({ title: story.title, url: story.url });
    else { await navigator.clipboard.writeText(text); toast('LINK COPIED'); }
  } catch (error) { /* the reader closed the share sheet */ }
}

// Level-ups and new rewards are shown one after another in the same pop-up.
const popups = [];
function celebrate(before, after, newRewards = []) {
  if (after.level > before.level) {
    const evolved = after.stage_number > before.stage_number;
    popups.push({ title: evolved ? '⭐ YOUR BIT EVOLVED! ⭐' : '⭐ LEVEL UP! ⭐',
      body: evolved ? `Level ${after.level} · ${after.stage}` : `You reached level ${after.level}.`, stage: after.stage_number });
  }
  for (const reward of newRewards) {
    popups.push({ title: '🏆 REWARD UNLOCKED!', body: `${reward.name} · ${reward.description}`, stage: after.stage_number });
  }
  if (!$('levelup-modal').classList.contains('show')) nextPopup();
}
function nextPopup() {
  const popup = popups.shift();
  $('levelup-modal').classList.toggle('show', Boolean(popup));
  if (!popup) return;
  $('levelup-title').textContent = popup.title;
  $('modal-body').textContent = popup.body;
  drawPet($('modal-pet'), popup.stage, false);
}
$('levelup-close').onclick = nextPopup;

// ---- quiz ---------------------------------------------------------------------------------

function openQuiz(story) {
  const quiz = story.quiz;
  $('quiz-category').textContent = view.categories[story.category];
  $('quiz-question').textContent = quiz.question;
  $('quiz-feedback').className = 'quiz-feedback';
  $('quiz-feedback').textContent = quiz.finished ? '' : quiz.attempts_used ? 'One attempt left.' : 'First try: 5 XP. Second try: 3 XP.';
  $('quiz-evidence').textContent = quiz.finished && quiz.evidence ? `The source says: “${quiz.evidence}”` : '';
  $('quiz-options').replaceChildren(...quiz.options.map((text, index) => {
    const option = el('button', { class: 'quiz-option', onclick: (event) => answerQuiz(story, index, event.currentTarget) }, text);
    if (quiz.finished) { option.disabled = true; if (index === quiz.answer_index) option.classList.add('correct'); }
    return option;
  }));
  $('quiz-modal').classList.add('show');
}
$('quiz-close').onclick = () => $('quiz-modal').classList.remove('show');

async function answerQuiz(story, choice, button) {
  try {
    const result = await api.quiz(story.id, choice);
    const quiz = story.quiz;
    quiz.attempts_used += 1;
    button.classList.add(result.correct ? 'correct' : 'wrong');
    button.disabled = true;
    const feedback = $('quiz-feedback');
    if (result.finished) {
      Object.assign(quiz, { finished: true, solved: result.correct, answer_index: result.answer_index, evidence: result.evidence });
      const options = [...$('quiz-options').children];
      options.forEach((option) => { option.disabled = true; });
      options[result.answer_index].classList.add('correct');
      feedback.className = 'quiz-feedback ' + (result.correct ? 'success' : 'fail');
      feedback.textContent = !result.correct ? 'NOT THIS TIME' : result.xp_earned ? `CORRECT! +${result.xp_earned} XP` : 'CORRECT! (XP LIMIT FOR THIS EDITION REACHED)';
      $('quiz-evidence').textContent = `The source says: “${result.evidence}”`;
    } else {
      feedback.className = 'quiz-feedback fail';
      feedback.textContent = 'NOT QUITE. ONE ATTEMPT LEFT.';
    }
    celebrate(view.progress, result.progress, result.new_rewards);
    renderProgress(result.progress); renderNews(); renderGoals();
  } catch (error) { toast(error.message); }
}

// ---- dialogs ------------------------------------------------------------------------------

function openDialog(kicker, title, kind, ...body) {
  const dialog = $('feature-dialog');
  dialog.className = 'feature-dialog' + (kind ? ` ${kind}` : '');
  dialog.replaceChildren(
    el('div', { class: 'dialog-top' },
      el('div', {}, kicker ? el('div', { class: 'dialog-kicker' }, kicker) : '', el('h2', { id: 'feature-dialog-title' }, title)),
      el('button', { class: 'dialog-close', 'aria-label': 'Close', onclick: () => dialog.close() }, '×')),
    ...body);
  if (!dialog.open) dialog.showModal();
  return dialog;
}

function openInterests() {
  const chosen = new Set(view.progress.interests);
  const grid = el('div', { class: 'interest-grid' }, ...Object.entries(view.categories).map(([key, label]) => {
    const box = el('input', { type: 'checkbox', name: 'interest', value: key });
    box.checked = chosen.has(key);               // the live value, not only the starting attribute
    return el('label', { class: 'interest-choice' }, box, el('span', {}, label));
  }));
  const save = el('button', { class: 'feature-button primary', onclick: async () => {
    const interests = [...grid.querySelectorAll('input')].filter((box) => box.checked).map((box) => box.value);
    try {
      await api.profile({ interests });
      view.progress.interests = interests;
      $('feature-dialog').close();
      currentCat = 'foryou';
      editions.clear();
      await load(view.date);
    } catch (error) { toast(error.message); }
  } }, 'Save interests');
  openDialog('Make your briefing yours', 'Your interests', '',
    el('p', { class: 'dialog-description' }, 'Pick as many as you like. Your interests, likes and reading shape the next edition\u2019s For you picks.'),
    grid, el('div', { class: 'dialog-actions' }, save));
}

$('growth-btn').onclick = () => {
  const p = view.progress;
  const rows = STAGES.map(([name, level, xp], index) => {
    const picture = el('canvas', { width: 64, height: 64, class: 'stage-bit' });
    drawPet(picture, index + 1, false);
    return el('div', { class: 'stage-row' + (index + 1 === p.stage_number ? ' current' : '') }, picture,
      el('div', {}, el('strong', {}, name), el('span', {}, `Level ${level}+ · ${xp} XP`)),
      index + 1 === p.stage_number ? el('span', { class: 'stage-here' }, 'You are here') : '');
  });
  openDialog('Read, learn, evolve', 'How Bit grows', '',
    el('div', { class: 'stage-list' }, ...rows),
    el('p', { class: 'dialog-description' },
      'Reading earns 3 XP (5 for Research). A quiz earns 5 XP on the first try or 3 on the second. A daily visit earns 5. One edition can give at most 250 XP, and a missed day costs 10, so the Bit grows over weeks and can shrink.'));
};

$('rewards-btn').onclick = async () => {
  let rewards;
  try { rewards = await api.rewards(); } catch (error) { toast(error.message); return; }
  const sections = [...new Set(rewards.map((r) => r.section))].map((section) => el('div', { class: 'reward-section' },
    el('div', { class: 'reward-section-title' }, section),
    el('div', { class: 'reward-grid' }, ...rewards.filter((r) => r.section === section).map((r) =>
      el('div', { class: 'reward-card' + (r.unlocked ? ' unlocked' : '') },
        el('strong', {}, r.name), el('span', {}, r.description))))));
  const won = rewards.filter((r) => r.unlocked).length;
  openDialog(`${won} of ${rewards.length} unlocked`, '🏆 Rewards', '', ...sections);
};

async function openSources() {
  const status = await api.status();
  const mark = (allowed) => el('td', { class: allowed ? 'yes' : 'no' }, allowed ? 'Yes' : 'No');
  const table = el('table', { class: 'sources-table' },
    el('tr', {}, ...['Source', 'Licence', 'Excerpt', 'Summary', 'Quiz', 'Evidence'].map((h) => el('th', {}, h))),
    ...status.sources.map((s) => {
      return el('tr', {}, el('td', {}, `${s.name} (${s.region})`), el('td', {}, s.licence),
        mark(s.allow_excerpt), mark(s.allow_summary), mark(s.allow_quiz),
        el('td', {}, el('a', { href: s.access_evidence, target: '_blank', rel: 'noopener' }, 'access'), ' · ',
          el('a', { href: s.reuse_evidence, target: '_blank', rel: 'noopener' }, 'reuse')));
    }));
  const cats = Object.keys(view.categories);
  const editionsTable = el('table', { class: 'sources-table' },
    el('tr', {}, ...['Edition', 'Stories', 'AI summaries', 'Quizzes', ...cats.map((c) => view.categories[c])].map((h) => el('th', {}, h))),
    ...status.editions.map((e) => el('tr', {}, el('td', {}, e.date), el('td', {}, String(e.stories)),
      el('td', {}, String(e.summaries)), el('td', {}, String(e.quizzes)),
      ...cats.map((c) => el('td', {}, e.categories[c] ? `${e.categories[c].stories} (${e.categories[c].quizzes} quiz)` : '0')))));
  openDialog('Where the news comes from', 'Sources and permissions', 'wide',
    el('p', { class: 'dialog-description' },
      `AIbit only reads the feeds and APIs listed here, and each publisher's terms decide what it may show. An edition takes at most 5 stories per category. Language model: ${status.model.message}.`),
    el('div', { class: 'sources-wrap' }, table),
    el('h3', { class: 'dialog-subtitle' }, 'What each edition contained'),
    el('div', { class: 'sources-wrap' }, editionsTable));
}

// ---- settings -----------------------------------------------------------------------------

function openSettings() {
  const p = view.progress;
  const name = el('input', { class: 'login-field', type: 'text', value: p.name, maxlength: 40, 'aria-label': 'Your name' });
  const saveName = el('button', { class: 'feature-button', onclick: async () => {
    try {
      await api.profile({ name: name.value });
      renderProgress({ ...view.progress, name: name.value.trim() });
      saveName.textContent = 'Saved ✓';
    } catch (error) { toast(error.message); }
  } }, 'Save');
  const row = (label, hint, control) => el('div', { class: 'setting-row' },
    el('div', {}, el('strong', {}, label), hint ? el('span', {}, hint) : ''), control);

  const rows = [el('div', { class: 'setting-block' }, el('strong', {}, 'Your name'),
    el('div', { class: 'setting-inline' }, name, saveName))];
  rows.push(row('My interests', p.interests.length ? p.interests.map((key) => view.categories[key]).join(', ') : 'None chosen yet',
    el('button', { class: 'feature-button', onclick: openInterests }, 'Choose')));
  if (hosted) {
    const toggle = el('input', { type: 'checkbox', class: 'switch', 'aria-label': 'Morning email' });
    toggle.checked = p.email_digest;
    toggle.onchange = async () => {
      try { await api.profile({ email_digest: toggle.checked }); view.progress.email_digest = toggle.checked; }
      catch (error) { toggle.checked = !toggle.checked; toast(error.message); }
    };
    rows.push(row('Morning email', 'One short email when the daily edition is ready', toggle));
    rows.push(row('Test the email', 'Sends today’s email to you only',
      el('button', { class: 'feature-button', onclick: async () => {
        try {
          const result = await api.call('POST', '/api/digest/test');
          toast(result.sent ? 'TEST EMAIL SENT' : result.note.toUpperCase());
        } catch (error) { toast(error.message); }
      } }, 'Send')));
  }
  const edition = view.exists
    ? `${view.stories.length} stories collected at ${new Date(view.created_at).toLocaleTimeString('en-GB', { hour: '2-digit', minute: '2-digit' })} · summaries by ${view.model}`
    : 'Not collected yet';
  rows.push(row('Daily edition', `${edition}. A new edition arrives every day at ${view.edition_time} (${view.timezone}).`, ''));
  rows.push(row('Sources and permissions', 'Every source, its licence and what AIbit may show',
    el('button', { class: 'feature-button', onclick: openSources }, 'View')));
  rows.push(row('Pilot study', p.pilot_done ? 'Thank you, your answers are saved' : 'Two minutes: tell us which stories are useful to you',
    el('button', { class: 'feature-button', onclick: openPilot }, p.pilot_done ? 'Redo' : 'Start')));
  if (p.is_admin) rows.push(row('Admin', 'Readers, editions and the prompt. Only your account sees this.',
    el('button', { class: 'feature-button', onclick: openAdmin }, 'Open')));
  if (signOut) rows.push(el('button', { class: 'feature-button signout', onclick: signOut }, 'Sign out'));
  openDialog('', 'Settings', 'settings', ...rows);
}
$('settings-btn').onclick = () => { if (view) openSettings(); };

// ---- admin page (the owner's account on the online version only) ---------------------------------

async function openAdmin() {
  let data;
  try { data = await api.call('GET', '/api/admin/overview'); } catch (error) { toast(error.message); return; }
  const when = (iso) => (iso ? new Date(iso).toLocaleString('en-GB', { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' }) : '–');
  const readers = el('table', { class: 'sources-table' },
    el('tr', {}, ...['Reader', 'Email', 'Bit', 'XP', 'Streak', 'Last check-in', 'Last action', 'Read', 'Quizzes', 'Likes', 'Pilot (For you vs newest)', 'Interests']
      .map((h) => el('th', {}, h))),
    ...data.readers.map((r) => el('tr', {}, ...[r.name, r.email || '–', `${r.stage} · level ${r.level}`, r.xp, r.streak,
      r.last_visit || '–', when(r.last_action), r.stories_read, r.quizzes_solved, r.likes, r.pilot || 'not done',
      r.interests.map((key) => view.categories[key]).join(', ') || '–'].map((value) => el('td', {}, String(value))))));
  const editionsTable = el('table', { class: 'sources-table' },
    el('tr', {}, ...['Edition', 'Stories', 'AI summaries', 'Quizzes'].map((h) => el('th', {}, h))),
    ...data.editions.map((e) => el('tr', {}, ...[e.date, e.stories, e.summaries, e.quizzes].map((v) => el('td', {}, String(v))))));
  const prompt = el('textarea', { class: 'prompt-box', rows: 14, spellcheck: 'false' });
  prompt.value = data.prompt;
  const note = el('p', { class: 'dialog-description' });
  const describe = (version) => { note.textContent = `In use: ${version}. Reference file: ${data.prompt_file}. Model: ${data.model}. A change applies to the next edition, not to stories already written.`; };
  describe(data.prompt_version);
  const save = (value) => async () => {
    try {
      const result = await api.call('PUT', '/api/admin/prompt', { prompt: value === null ? null : prompt.value });
      describe(result.prompt_version);
      if (value === null) openAdmin();
    } catch (error) { note.textContent = error.message; }
  };
  openDialog('Only you can see this', 'Admin', 'wide',
    el('h3', { class: 'dialog-subtitle' }, `Readers (${data.readers.length})`), el('div', { class: 'sources-wrap' }, readers),
    el('h3', { class: 'dialog-subtitle' }, 'Editions'), el('div', { class: 'sources-wrap' }, editionsTable),
    el('h3', { class: 'dialog-subtitle' }, 'Summary and quiz prompt'), note, prompt,
    el('div', { class: 'dialog-actions' }, el('button', { class: 'feature-button primary', onclick: save(true) }, 'Save prompt'),
      el('button', { class: 'feature-button', onclick: save(null) }, 'Back to the file version')));
}

// ---- pilot study: which stories are useful? (the list mixes two selections without saying which) ----

const PILOT_QUESTIONS = { easy: 'AIbit was easy to use', summaries: 'The summaries helped me understand the stories',
  quizzes: 'The quizzes matched what I had read', again: 'I would open AIbit again tomorrow' };

async function openPilot() {
  let form;
  try { form = await api.call('GET', '/api/pilot'); } catch (error) { toast(error.message); return; }
  const result = { task_seconds: null, task_stories: [] };
  if (form.challenge.length < 3) { rateStories(form, result); return; }
  openDialog('Pilot study · part 1 of 2', 'The 5-minute challenge', 'pilot',
    el('p', { class: 'dialog-description' },
      'You will get 3 short stories from 3 different topics, each with one question. Read the story first: it is hidden when the question appears. A timer runs from the moment you tap Start, so begin when you have a few quiet minutes.'),
    el('div', { class: 'dialog-actions' },
      el('button', { class: 'feature-button primary', onclick: () => runChallenge(form, result, 0, Date.now()) }, 'Start')));
}

// One story of the timed task: read it, then answer its question (two tries, as everywhere in the app).
function runChallenge(form, result, index, startedAt) {
  const story = form.challenge[index];
  const clock = el('span', { class: 'pilot-clock' });
  const tick = () => {
    const seconds = Math.round((Date.now() - startedAt) / 1000);
    clock.textContent = `${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, '0')}`;
  };
  tick();
  const timer = setInterval(() => { if (clock.isConnected) tick(); else clearInterval(timer); }, 1000);
  const feedback = el('p', { class: 'quiz-feedback' });
  const question = el('div', { class: 'pilot-question' });
  const next = el('button', { class: 'feature-button primary', hidden: '' }, index === 2 ? 'Finish' : 'Next story');
  next.onclick = () => {
    clearInterval(timer);
    result.task_stories.push(story.id);
    if (index < 2) { runChallenge(form, result, index + 1, startedAt); return; }
    result.task_seconds = Math.round((Date.now() - startedAt) / 1000);
    rateStories(form, result);
  };
  const brief = el('p', { class: 'news-brief' }, story.brief);
  const detail = story.detail
    ? el('details', { class: 'pilot-detail' }, el('summary', {}, 'Read more from the source'), el('p', {}, story.detail)) : null;
  const ask = el('button', { class: 'feature-button primary', onclick: async () => {
    try {
      if (!story.read) { const read = await api.read(story.id); renderProgress(read.progress); }
    } catch (error) { feedback.textContent = error.message; return; }
    ask.hidden = true;
    brief.remove();                           // the question is answered from memory, not by looking it up
    if (detail) detail.remove();
    if (story.quiz.finished) { feedback.textContent = 'You already answered this one.'; next.hidden = false; return; }
    question.replaceChildren(el('strong', {}, story.quiz.question), ...story.quiz.options.map((text, choice) =>
      el('button', { class: 'quiz-option', onclick: async (event) => {
        const option = event.currentTarget;                 // kept now: it is gone after the wait below
        try {
          const answer = await api.quiz(story.id, choice);
          option.classList.add(answer.correct ? 'correct' : 'wrong');
          option.disabled = true;
          renderProgress(answer.progress);
          if (answer.finished) {
            question.querySelectorAll('.quiz-option').forEach((option) => { option.disabled = true; });
            question.querySelectorAll('.quiz-option')[answer.answer_index].classList.add('correct');
            feedback.textContent = answer.correct ? 'Correct!' : 'Not this time.';
            next.hidden = false;
          } else { feedback.textContent = 'Not quite. One more try.'; }
        } catch (error) { feedback.textContent = error.message; }
      } }, text)));
  } }, 'I have read it · show the question');
  openDialog(`Story ${index + 1} of 3`, story.title, 'pilot',
    el('div', { class: 'pilot-top' }, el('span', { class: 'news-cat-tag' }, view.categories[story.category]), clock),
    brief, detail || '',
    ask, question, feedback, el('div', { class: 'dialog-actions' }, next));
  $('feature-dialog').querySelector('.dialog-close').hidden = true;      // closing would spoil the timing
}

// Part 2: which stories are useful? (the list mixes two selections without saying which)
function rateStories(form, result) {
  const ratings = {};
  const answers = {};
  const choice = (group, value, label, store, key) => el('button', { class: 'pilot-choice', onclick: (event) => {
    store[key] = value;
    group.querySelectorAll('.pilot-choice').forEach((b) => b.classList.remove('picked'));
    event.currentTarget.classList.add('picked');
  } }, label);
  const stories = form.stories.map((s) => {
    const buttons = el('div', { class: 'pilot-buttons' });
    buttons.append(choice(buttons, true, 'Useful to me', ratings, s.id), choice(buttons, false, 'Not useful', ratings, s.id));
    return el('div', { class: 'pilot-story' }, el('span', { class: 'news-cat-tag' }, view.categories[s.category]),
      el('strong', {}, s.title), s.brief ? el('p', {}, s.brief) : '', buttons);
  });
  const questions = Object.entries(PILOT_QUESTIONS).map(([key, text]) => {
    const buttons = el('div', { class: 'pilot-buttons scale' });
    for (let score = 1; score <= 5; score += 1) buttons.append(choice(buttons, score, String(score), answers, key));
    return el('div', { class: 'pilot-story' }, el('strong', {}, text), el('small', {}, '1 = strongly disagree · 5 = strongly agree'), buttons);
  });
  const error = el('p', { class: 'login-error' });
  const send = el('button', { class: 'feature-button primary', onclick: async () => {
    if (Object.keys(ratings).length < form.stories.length || Object.keys(answers).length < 4) {
      error.textContent = 'Please answer every item first.'; return;
    }
    try {
      await api.call('POST', '/api/pilot', { ratings, answers, ...result });
      view.progress.pilot_done = true;
      $('feature-dialog').close();
      editions.clear(); load(view.date);
      toast('THANK YOU! YOUR ANSWERS ARE SAVED');
    } catch (problem) { error.textContent = problem.message; }
  } }, 'Send my answers');
  const done = result.task_seconds
    ? `Challenge done in ${Math.floor(result.task_seconds / 60)}:${String(result.task_seconds % 60).padStart(2, '0')}. Now the last part.` : '';
  openDialog(result.task_seconds ? 'Pilot study · part 2 of 2' : 'Pilot study', 'Which of these would you want to read?', 'pilot',
    el('p', { class: 'dialog-description' }, `${done} Mark each story as useful to you or not. There are no right answers.`),
    ...stories, el('h3', { class: 'dialog-subtitle' }, 'Four quick questions'), ...questions, error,
    el('div', { class: 'dialog-actions' }, send));
}

// ---- theme and phone navigation -------------------------------------------------------------

function applyTheme(theme) {
  document.documentElement.dataset.theme = theme;
  $('theme-btn').textContent = theme === 'dark' ? '☀️' : '🌙';
}
// The app follows the device's light or dark setting. Tapping the button
// overrides it; choosing the same as the device hands control back to the device.
const systemDark = window.matchMedia('(prefers-color-scheme: dark)');
const systemTheme = () => (systemDark.matches ? 'dark' : 'light');
function chosenTheme() {
  try { return localStorage.getItem('aibit_theme'); } catch (error) { return null; }
}
$('theme-btn').onclick = () => {
  const next = document.documentElement.dataset.theme === 'dark' ? 'light' : 'dark';
  applyTheme(next);
  try {
    if (next === systemTheme()) localStorage.removeItem('aibit_theme');
    else localStorage.setItem('aibit_theme', next);
  } catch (error) { /* a convenience only */ }
};
systemDark.addEventListener('change', () => { if (!chosenTheme()) applyTheme(systemTheme()); });
applyTheme(chosenTheme() || systemTheme());

document.querySelectorAll('.mobile-nav button').forEach((button) => {
  button.onclick = () => {
    const target = button.dataset.view;
    document.body.classList.toggle('mobile-detail', target === 'bit');
    document.querySelectorAll('.mobile-nav button').forEach((b) => b.classList.toggle('active', b === button));
    window.scrollTo({ top: 0 });
  };
});

// The menu shrinks while scrolling down and grows back when scrolling up.
let lastScroll = 0;
window.addEventListener('scroll', () => {
  const now = window.scrollY;
  if (Math.abs(now - lastScroll) < 8) return;
  document.querySelector('.mobile-nav').classList.toggle('compact', now > lastScroll && now > 80);
  lastScroll = now;
}, { passive: true });

// ---- sign-in (hosted version only) -----------------------------------------------------------

const FIREBASE_SDK = 'https://www.gstatic.com/firebasejs/10.12.2/';
const GOOGLE_MARK = 'https://www.gstatic.com/firebasejs/ui/2.0.0/images/auth/google.svg';   // Google's own button mark
const SIGN_IN_ERRORS = {
  'auth/invalid-credential': 'That email and password do not match an account. If you joined with Google, use Continue with Google. New here? Tap Create account.',
  'auth/wrong-password': 'That password is not right.',
  'auth/user-not-found': 'No account with this email yet. Tap Create account.',
  'auth/email-already-in-use': 'This email already has an account. Tap Sign in, or use Continue with Google.',
  'auth/weak-password': 'Please use a password of at least 6 characters.',
  'auth/invalid-email': 'Please enter a valid email address.',
  'auth/missing-password': 'Please enter your password.',
  'auth/too-many-requests': 'Too many tries. Please wait a minute and try again.',
  'auth/popup-blocked': 'The Google window was blocked. Open AIbit in Safari or Chrome, or use email and password.',
  'auth/popup-closed-by-user': '',
  'auth/network-request-failed': 'No connection. Please try again.',
};

function loadScript(src) {
  return new Promise((resolve, reject) => {
    document.head.append(el('script', { src, onload: resolve, onerror: reject }));
  });
}

async function startHosted(firebaseConfig) {
  await loadScript(FIREBASE_SDK + 'firebase-app-compat.js');
  await loadScript(FIREBASE_SDK + 'firebase-auth-compat.js');
  firebase.initializeApp(firebaseConfig);
  const auth = firebase.auth();
  const dialog = $('feature-dialog');
  dialog.addEventListener('cancel', (event) => { if (!auth.currentUser) event.preventDefault(); });

  function showLogin() {
    const email = el('input', { class: 'login-field', type: 'email', placeholder: 'Email', autocomplete: 'email', inputmode: 'email' });
    const password = el('input', { class: 'login-field', type: 'password', placeholder: 'Password', autocomplete: 'current-password' });
    const error = el('p', { class: 'login-error', role: 'alert' });
    const fail = (problem) => {
      error.textContent = problem.code in SIGN_IN_ERRORS ? SIGN_IN_ERRORS[problem.code] : 'Sign-in did not work. Please try again.';
    };
    const withPassword = (action) => () => {
      error.textContent = '';
      if (!email.value.trim() || !password.value) { error.textContent = 'Enter your email and a password first.'; return; }
      action(email.value.trim(), password.value).catch(fail);
    };
    const bit = el('canvas', { width: 64, height: 64, class: 'login-bit' });
    drawPet(bit, 1, false);
    const mark = el('img', { src: GOOGLE_MARK, alt: '', width: 18, height: 18 });
    mark.onerror = () => mark.remove();
    dialog.className = 'feature-dialog login';
    dialog.replaceChildren(
      bit, el('h2', { id: 'feature-dialog-title' }, 'Sign in to your Bit'),
      email, password, error,
      el('div', { class: 'login-actions' },
        el('button', { class: 'feature-button primary', onclick: withPassword((e, p) => auth.signInWithEmailAndPassword(e, p)) }, 'Sign in'),
        el('button', { class: 'feature-button', onclick: withPassword((e, p) => auth.createUserWithEmailAndPassword(e, p)) }, 'Create account')),
      el('div', { class: 'login-or' }, 'or'),
      el('button', { class: 'google-button', onclick: () => { error.textContent = ''; auth.signInWithPopup(new firebase.auth.GoogleAuthProvider()).catch(fail); } },
        mark, 'Continue with Google'));
    if (!dialog.open) dialog.showModal();
  }

  signOut = () => {
    try { localStorage.removeItem(SNAPSHOT_KEY); } catch (error) { /* nothing to clear */ }
    editions.clear();
    auth.signOut();
  };
  auth.onAuthStateChanged((user) => {
    if (user) {
      getToken = () => user.getIdToken();
      if (dialog.open) dialog.close();
      load();
    } else {
      getToken = async () => null;
      view = null;
      showLogin();
    }
  });
}

async function start() {
  animateBit($('pet-canvas'), () => (view ? view.progress.stage_number : 1));
  const snapshot = readSnapshot();
  if (snapshot && snapshot.progress) {           // show the last screen at once, then refresh
    view = snapshot;
    render();
  } else {
    showNotice('Waking up your Bit…');
  }
  const config = await api.call('GET', '/api/config').catch(() => ({ mode: 'local' }));
  hosted = config.mode === 'hosted' && Boolean(config.firebase);
  if (hosted) await startHosted(config.firebase);
  else load();
}

// A phone or a Mac keeps the app open in the background for days. When the reader
// comes back after a while, fetch the newest edition instead of showing yesterday's screen.
function refreshIfStale() {
  if (document.visibilityState !== 'visible' || !view || !loadedAt) return;
  if (Date.now() - loadedAt < 5 * 60 * 1000) return;
  editions.clear();
  load();
}
document.addEventListener('visibilitychange', refreshIfStale);   // phone: the app comes back to the screen
window.addEventListener('focus', refreshIfStale);                // Mac: the window is clicked again

start();
