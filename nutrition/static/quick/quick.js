/* The quick-log page (/quick/). It opens from the copy the phone keeps (see
   sw.js), shows what this phone last heard from the server at once, and then
   asks the server for fresh data. Online the app sits behind Google's
   sign-in: requests say they come from a script, so an expired sign-in
   answers 401 instead of sending the page to the sign-in screen. */
(function () {
  'use strict';
  var C = window.QuickCore;
  var KEY = { foods: 'quick.foods', today: 'quick.today', theme: 'quick.theme' };
  var TIMEOUT_MS = 30000;          // a cold start plus a sleeping database
  var WAKING_AFTER_MS = 1500;      // no answer by then: say the server is starting
  var SEARCH_RESULTS = 24;         // as the add sheet (today.SHEET_RESULTS)
  var COLORS = ['#1f6f5c', '#e08a3c', '#2d7dd2', '#7768ae', '#c9603f',
                '#4c9f70', '#5a7d7c', '#d64550'];      // ui._PLACEHOLDER_COLORS
  var WEEKDAYS = ['Sun', 'Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat'];
  var MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct',
                'Nov', 'Dec'];

  var state = {
    foods: load(KEY.foods),        // GET /api/quick/foods, as last received
    today: load(KEY.today),        // GET /api/quick/today
    byId: {},
    term: '',
    status: '',                    // '', 'loading', 'waking', 'offline', 'signin', 'error'
    detail: '',
    updatedAt: null,
    busy: false
  };

  function $(id) { return document.getElementById(id); }

  function load(key) {
    try { return JSON.parse(localStorage.getItem(key) || 'null'); } catch (e) { return null; }
  }

  function save(key, value) {
    try { localStorage.setItem(key, JSON.stringify(value)); } catch (e) { /* full or blocked */ }
  }

  function el(tag, cls, text) {
    var node = document.createElement(tag);
    if (cls) node.className = cls;
    if (text != null) node.textContent = text;
    return node;
  }

  function dayEnd() { return state.foods ? state.foods.day_end : '00:00'; }
  function currentDay() { return C.dayOf(new Date(), dayEnd()); }

  function index() {
    state.byId = {};
    ((state.foods && state.foods.foods) || []).forEach(function (f) { state.byId[f.id] = f; });
  }

  // --- the server ---------------------------------------------------------------
  function Problem(kind, detail) { this.kind = kind; this.detail = detail || ''; }

  function api(path) {
    var ctrl = window.AbortController ? new AbortController() : null;
    var timer = setTimeout(function () { if (ctrl) ctrl.abort(); }, TIMEOUT_MS);
    return fetch(path, {
      credentials: 'same-origin', cache: 'no-store', redirect: 'manual',
      headers: { 'X-Requested-With': 'XMLHttpRequest', 'Accept': 'application/json' },
      signal: ctrl ? ctrl.signal : undefined
    }).then(function (r) {
      clearTimeout(timer);
      // 401 from the sign-in in front of the app, or a redirect to its page
      if (r.status === 401 || r.type === 'opaqueredirect') throw new Problem('signin');
      if (!r.ok) throw new Problem('error', 'the server answered ' + r.status);
      return r.json();
    }, function () {
      clearTimeout(timer);
      if (ctrl && ctrl.signal.aborted) throw new Problem('error', 'no answer in 30 seconds');
      throw new Problem('offline');
    });
  }

  function refresh() {
    if (state.busy) return;
    state.busy = true;
    setStatus('loading');
    var waking = setTimeout(function () {
      if (state.status === 'loading') setStatus('waking');
    }, WAKING_AFTER_MS);
    var day = currentDay();
    Promise.all([api('/api/quick/foods'), api('/api/quick/today?day=' + day)])
      .then(function (answers) {
        state.foods = answers[0];
        save(KEY.foods, state.foods);
        index();
        // the "day ends at" setting may have changed: then ask for that day
        var now = currentDay();
        return now === day ? answers[1] : api('/api/quick/today?day=' + now);
      })
      .then(function (today) {
        state.today = today;
        save(KEY.today, today);
        state.updatedAt = new Date();
        setStatus('');
      })
      .catch(function (problem) {
        setStatus(problem instanceof Problem ? problem.kind : 'error',
                  problem && problem.detail);
      })
      .then(function () {
        clearTimeout(waking);
        state.busy = false;
        render();
      });
  }

  // --- signing in again -----------------------------------------------------------
  var signin = { window: null, timer: null, tries: 0 };

  function signInAgain() {
    // Google's advice for an expired sign-in: open this in a new window; it
    // only renews the sign-in. Then try again until it works.
    signin.window = window.open('/?gcp-iap-mode=DO_SESSION_REFRESH');
    signin.tries = 0;
    clearInterval(signin.timer);
    signin.timer = setInterval(function () {
      signin.tries += 1;
      api('/api/quick/today?day=' + currentDay()).then(function () {
        clearInterval(signin.timer);
        try { if (signin.window) signin.window.close(); } catch (e) { /* gone */ }
        refresh();
      }, function () {
        if (signin.tries > 60) clearInterval(signin.timer);
      });
    }, 2000);
  }

  // --- drawing ----------------------------------------------------------------------
  function setStatus(kind, detail) {
    state.status = kind;
    state.detail = detail || '';
    drawStatus();
  }

  function drawStatus() {
    var box = $('q-status');
    box.textContent = '';
    box.className = 'q-status';
    var saved = state.today ? ' Showing what this phone saved.' : '';
    var text = {
      '': state.updatedAt ? 'Up to date · ' + C.timeOf(state.updatedAt) : '',
      loading: 'Checking for news…',
      waking: 'Server waking up…',
      offline: 'Offline.' + saved,
      signin: 'Your sign-in has expired.' + saved,
      error: 'Could not load (' + state.detail + ').' + saved
    }[state.status];
    if (state.status && state.status !== 'loading' && state.status !== 'waking') {
      box.className = 'q-status note';
    }
    box.appendChild(el('span', '', text));
    if (state.status === 'signin') {
      var again = el('button', '', 'Sign in again');
      again.type = 'button';
      again.addEventListener('click', signInAgain);
      box.appendChild(again);
    } else if (state.status === 'offline' || state.status === 'error') {
      var retry = el('button', '', 'Try again');
      retry.type = 'button';
      retry.addEventListener('click', refresh);
      box.appendChild(retry);
    }
  }

  function niceDay(iso) {
    var d = new Date(iso + 'T12:00:00');
    return WEEKDAYS[d.getDay()] + ' ' + d.getDate() + ' ' + MONTHS[d.getMonth()];
  }

  function drawToday() {
    var day = currentDay();
    var today = state.today && state.today.day === day ? state.today : null;
    $('q-day').textContent = 'Today · ' + niceDay(day);
    var kcal = today ? today.kcal : null;
    $('q-kcal').textContent = kcal == null ? '–' : C.fmt(kcal, 'kcal');
    var goal = today && today.goal_kcal;
    $('q-goal').textContent = goal ? 'of ' + C.fmt(goal, 'kcal') : '';
    var bar = document.querySelector('.q-bar');
    bar.classList.toggle('over', !!(goal && kcal > goal));
    $('q-bar-fill').style.width = goal && kcal ? Math.min(100, kcal / goal * 100) + '%' : '0';
    $('q-macros').textContent = today
      ? 'Protein ' + C.fmt(today.protein_g) + ' g · carbs ' + C.fmt(today.carbs_g) +
        ' g · fat ' + C.fmt(today.fat_g) + ' g'
      : 'Nothing loaded for today yet.';
    var list = $('q-entries');
    list.textContent = '';
    (today ? today.entries : []).forEach(function (e) {
      var row = el('li', 'saved');
      row.appendChild(el('span', 'q-entry-time q-num', e.eaten_at || ''));
      row.appendChild(el('span', 'q-entry-name', e.name));
      row.appendChild(el('span', 'q-entry-amount q-num', C.fmt(e.grams) + ' g'));
      row.appendChild(el('span', 'q-entry-kcal q-num', C.fmt(e.kcal, 'kcal') + ' kcal'));
      list.appendChild(row);
    });
  }

  function placeholder(name) {
    var text = (name || '?').trim() || '?';
    var sum = 0;
    for (var i = 0; i < text.length; i++) sum += text.charCodeAt(i);
    var box = el('div', 'q-letter', text.charAt(0).toUpperCase());
    box.style.background = COLORS[sum % COLORS.length];
    box.setAttribute('aria-hidden', 'true');
    return box;
  }

  function picture(food) {
    if (!food.photo) return placeholder(food.name);
    var img = el('img', 'q-photo');
    img.alt = '';
    img.loading = 'lazy';
    img.decoding = 'async';
    img.src = food.photo;
    img.addEventListener('error', function () {      // offline, and not kept
      img.replaceWith(placeholder(food.name));
    });
    return img;
  }

  function tile(food, sub) {
    var box = el('div', 'q-tile');
    box.appendChild(picture(food));
    box.appendChild(el('span', 'q-tile-name', food.name));
    box.appendChild(el('span', 'q-tile-sub', sub));
    return box;
  }

  function boost() {
    var out = {};
    var recent = (state.foods && state.foods.recent) || [];
    recent.forEach(function (r, i) { out[r.id] = recent.length - i; });
    return out;
  }

  function drawTiles() {
    var box = $('q-tiles');
    var hint = $('q-hint');
    box.textContent = '';
    hint.textContent = '';
    var foods = (state.foods && state.foods.foods) || [];
    if (!foods.length) {
      hint.textContent = state.foods ? 'No foods yet: add them in the full app.'
                                     : 'Your foods appear here once the server has answered.';
      return;
    }
    var term = state.term.trim();
    if (term) {
      var found = C.rank(foods, term, SEARCH_RESULTS, boost());
      if (!found[0].length) hint.textContent = 'Nothing called “' + term + '” in your foods.';
      else if (found[1] > found[0].length) {
        hint.textContent = 'Showing ' + found[0].length + ' of ' + found[1] +
                           '. Type more to narrow it down.';
      }
      found[0].forEach(function (f) {
        box.appendChild(tile(f, 'per ' + C.fmt(f.serving) + ' g'));
      });
      return;
    }
    var recent = (state.foods.recent || []).filter(function (r) { return state.byId[r.id]; });
    hint.textContent = recent.length ? 'Recent' : 'Search for a food to log.';
    recent.forEach(function (r) {
      box.appendChild(tile(state.byId[r.id], C.fmt(r.grams) + ' g last time'));
    });
  }

  function applyTheme() {
    var theme = state.foods && state.foods.theme;
    if (theme !== 'light' && theme !== 'dark') theme = 'auto';
    document.documentElement.setAttribute('data-theme', theme);
    try { localStorage.setItem(KEY.theme, theme); } catch (e) { /* blocked */ }
  }

  function render() {
    applyTheme();
    drawToday();
    drawTiles();
    drawStatus();
  }

  // --- start ------------------------------------------------------------------------
  index();
  render();
  $('q-search').addEventListener('input', function (e) {
    state.term = e.target.value || '';
    drawTiles();
  });
  window.addEventListener('online', refresh);
  var hiddenAt = 0;
  document.addEventListener('visibilitychange', function () {
    if (document.hidden) { hiddenAt = Date.now(); return; }
    if (hiddenAt && Date.now() - hiddenAt > 30000) refresh();   // back after a while
    else drawToday();
  });
  if ('serviceWorker' in navigator) {
    navigator.serviceWorker.register('/quick/sw.js', { scope: '/quick/' })
      .catch(function () { /* the page still works, it just isn't kept */ });
  }
  refresh();
})();
