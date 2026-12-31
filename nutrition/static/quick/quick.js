/* The quick-log page (/quick/). It opens from the copy the phone keeps (see
   sw.js), shows what this phone last heard from the server at once, and then
   asks the server for fresh data.

   What you log waits in a queue on the phone (localStorage) and is sent
   when the server answers. Each add carries an id made here, so sending it
   twice (an answer lost during a cold start) logs it once; the time it was
   added goes with it, so it keeps the time you ate it. What still waits
   when the page closes is sent by the service worker (quick-outbox.js).

   The app opens here (main.MANIFEST start_url): asking the server for news
   also starts it, and the bar at the bottom goes on to the other pages as
   soon as it answers.

   Online the app sits behind Google's sign-in: requests say they come from a
   script, so an expired sign-in answers 401 instead of sending the page to
   the sign-in screen, and the queue waits. */
(function () {
  'use strict';
  var C = window.QuickCore;
  var outbox = window.QuickOutbox;
  var KEY = { foods: 'quick.foods', today: 'quick.today', theme: 'quick.theme',
              queue: 'quick.queue', renewed: 'quick.renewed' };
  var TIMEOUT_MS = 30000;          // a cold start plus a sleeping database
  var WAKING_AFTER_MS = 1500;      // no answer by then: say the server is starting
  var RETRY_MS = 30000;            // adds waiting and no server: try again this often
  var STAYS_UP_MS = 600000;        // the server is off within 15 minutes after its last answer
  var SEARCH_RESULTS = 24;         // as the add sheet (today.SHEET_RESULTS)
  var RENEW_EVERY_MS = 300000;     // renewing the sign-in by itself: not again and again
  var MAX_GRAMS = 10000;           // quick.MAX_GRAMS
  var COLORS = ['#1f6f5c', '#e08a3c', '#2d7dd2', '#7768ae', '#c9603f',
                '#4c9f70', '#5a7d7c', '#d64550'];      // ui._PLACEHOLDER_COLORS
  var WEEKDAYS = ['Sun', 'Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat'];
  var MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct',
                'Nov', 'Dec'];
  var ICONS = {
    waiting: '<svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="9" ' +
      'fill="none" stroke="currentColor" stroke-width="2"/><path d="M12 7v5l3 2" fill="none" ' +
      'stroke="currentColor" stroke-width="2" stroke-linecap="round"/></svg>',
    saved: '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M5 12.5l4.5 4.5L19 7.5" ' +
      'fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" ' +
      'stroke-linejoin="round"/></svg>',
    refused: '<svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="9" ' +
      'fill="none" stroke="currentColor" stroke-width="2"/><path d="M12 7.5v5.5M12 16.2v.3" ' +
      'stroke="currentColor" stroke-width="2.2" stroke-linecap="round"/></svg>'
  };

  var state = {
    foods: load(KEY.foods),        // GET /api/quick/foods, as last received
    today: load(KEY.today),        // GET /api/quick/today
    queue: load(KEY.queue) || [],  // adds not yet taken by the server
    byId: {},
    justSaved: {},                 // entry ids sent from here in this visit: a ✓
    term: '',
    status: '',                    // '', 'loading', 'waking', 'offline', 'signin', 'error'
    detail: '',
    updatedAt: null,
    busy: false,
    again: null,                   // a sync asked for while one was running
    ready: false,                  // the server has answered: the other pages open at once
    goTo: ''                       // the page tapped in the bar while it was still starting
  };

  function $(id) { return document.getElementById(id); }

  function load(key) {
    try { return JSON.parse(localStorage.getItem(key) || 'null'); } catch (e) { return null; }
  }

  function save(key, value) {
    try { localStorage.setItem(key, JSON.stringify(value)); } catch (e) { /* full or blocked */ }
  }

  function saveQueue() {
    save(KEY.queue, state.queue.map(function (q) {
      var copy = {};
      for (var k in q) if (k !== 'sending') copy[k] = q[k];
      return copy;
    }));
    return keepForWorker();
  }

  // What the server gets of an add.
  function toSend(q) {
    var out = { client_id: q.client_id, food_id: q.food_id, grams: q.grams, day: q.day,
                eaten_at: q.eaten_at, added_at: q.added_at };
    if (q.planned_id) out.planned_id = q.planned_id;
    return out;
  }

  // A copy of what waits for the service worker, which sends it when this page
  // is closed first. Where the browser can't do that, this page sends it the
  // next time it is open, as it did before.
  var canSendClosed = 'serviceWorker' in navigator && 'SyncManager' in window;
  function keepForWorker() {
    var entries = waiting().map(toSend);
    return outbox.keep(currentDay(), entries).then(function () {
      if (!entries.length || !canSendClosed) return;
      navigator.serviceWorker.ready.then(function (worker) {
        return worker.sync.register('quick-send');
      }).catch(function () { /* not allowed: this page sends it */ });
    });
  }

  function el(tag, cls, text) {
    var node = document.createElement(tag);
    if (cls) node.className = cls;
    if (text != null) node.textContent = text;
    return node;
  }

  function button(cls, text, label, onClick) {
    var b = el('button', cls, text);
    b.type = 'button';
    if (label) b.setAttribute('aria-label', label);
    b.addEventListener('click', onClick);
    return b;
  }

  function plural(n, word) { return n + ' ' + word + (n === 1 ? '' : 's'); }

  function dayEnd() { return state.foods ? state.foods.day_end : '00:00'; }
  function currentDay() { return C.dayOf(new Date(), dayEnd()); }

  function index() {
    state.byId = {};
    ((state.foods && state.foods.foods) || []).forEach(function (f) { state.byId[f.id] = f; });
  }

  function waiting() {
    return state.queue.filter(function (q) { return q.state === 'waiting'; });
  }

  function newId() {
    if (window.crypto && crypto.randomUUID) return crypto.randomUUID();
    var out = 'q';
    for (var i = 0; i < 24; i++) out += Math.floor(Math.random() * 16).toString(16);
    return out + '-' + Date.now().toString(36);
  }

  // --- the server ---------------------------------------------------------------
  function Problem(kind, detail) { this.kind = kind; this.detail = detail || ''; }

  function api(path, body) {
    var ctrl = window.AbortController ? new AbortController() : null;
    var timer = setTimeout(function () { if (ctrl) ctrl.abort(); }, TIMEOUT_MS);
    var headers = { 'X-Requested-With': 'XMLHttpRequest', 'Accept': 'application/json' };
    if (body) headers['Content-Type'] = 'application/json';
    return fetch(path, {
      method: body ? 'POST' : 'GET', body: body ? JSON.stringify(body) : undefined,
      credentials: 'same-origin', cache: 'no-store', redirect: 'manual', headers: headers,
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

  function fetchData() {
    var day = currentDay();
    return Promise.all([api('/api/quick/foods'), api('/api/quick/today?day=' + day)])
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
      });
  }

  // What the server said of each add: logged ones leave the queue, a refused
  // one stays with the reason.
  function settle(results) {
    var byClient = {};
    results.forEach(function (r) { byClient[r.client_id] = r; });
    state.queue = state.queue.filter(function (q) {
      var r = byClient[q.client_id];
      if (!r) return true;
      if (r.saved) {
        state.justSaved[r.entry_id] = true;
        if (q.planned_id) offThePlan(q.planned_id);
        return false;
      }
      q.state = 'refused';
      q.reason = r.reason;
      return true;
    });
    return saveQueue();
  }

  // Eaten: not offered again, also when the day as saved here is an older one.
  function offThePlan(id) {
    if (!state.today || !state.today.planned) return;
    state.today.planned = state.today.planned.filter(function (p) { return p.id !== id; });
    save(KEY.today, state.today);
  }

  function newToday(today) {
    if (!today || today.day !== currentDay()) return;
    state.today = today;
    save(KEY.today, today);
  }

  // Take in what the service worker sent. Only within the outbox's lock.
  function takeIn() {
    return outbox.sent().then(function (sent) {
      if (!sent) return undefined;
      newToday(sent.today);
      return settle(sent.results).then(outbox.clearSent);
    });
  }

  // Send what waits, up to 50 at a time; the server answers per add and
  // with today as it is now. Never while the service worker is sending.
  function flush() {
    return outbox.exclusive(function () { return takeIn().then(sendAll); });
  }

  function sendAll() {
    var batch = waiting().slice(0, outbox.BATCH);
    if (!batch.length) return undefined;
    batch.forEach(function (q) { q.sending = true; });
    var done = function () { batch.forEach(function (q) { delete q.sending; }); };
    return api('/api/quick/entries', { day: currentDay(), entries: batch.map(toSend) })
      .then(function (answer) {
        done();
        newToday(answer.today);
        // no word on any of them: not to go round for ever
        return settle(answer.results).then(answer.results.length ? sendAll : undefined);
      }, function (problem) { done(); throw problem; });
  }

  // full: fetch the foods and today first; otherwise only send what waits.
  function sync(full) {
    if (state.busy) {
      state.again = state.again === 'full' || full ? 'full' : 'flush';
      return;
    }
    state.busy = true;
    if (state.updatedAt && Date.now() - state.updatedAt > STAYS_UP_MS) state.ready = false;
    setStatus('loading');
    var waking = setTimeout(function () {
      if (state.status === 'loading') setStatus('waking');
    }, WAKING_AFTER_MS);
    outbox.unlessBusy(takeIn).then(function () { return full ? fetchData() : undefined; })
      .then(function () {
        if (full) { state.ready = true; render(); keepPhotos(); }   // answered: it no longer has to start
        return flush();
      })
      .then(function () {
        state.updatedAt = new Date();
        state.ready = true;
        setStatus('');
      })
      .catch(function (problem) {
        state.ready = false;
        setStatus(problem instanceof Problem ? problem.kind : 'error',
                  problem instanceof Problem ? problem.detail : String(problem));
      })
      .then(function () {
        clearTimeout(waking);
        state.busy = false;
        render();
        if (isNew && !state.again) newPage();
        var next = state.again;
        state.again = null;
        if (next) sync(next === 'full');
        else if (state.goTo) go(state.goTo);
        else renew();
      });
  }

  // --- signing in again -----------------------------------------------------------
  var signin = { window: null, timer: null, tries: 0, going: false };

  // An expired sign-in renews itself when a page is loaded, unseen, but not when
  // a script asks, and since the app opens here no other page did it: the foods
  // and the plan stayed as old as the last visit from another page (31 December).
  // So this page loads itself once more, past Google (sw.js, renewing). It stays
  // on the screen meanwhile, and what waits is kept on the phone. Not while an
  // amount or a search is being typed: then after that.
  function inUse() { return !!(sheet || $('q-search').value); }

  function renew() {
    var at = load(KEY.renewed) || 0;
    var ago = Date.now() - at;
    if (state.status !== 'signin' || inUse() || document.hidden || signin.going ||
        (ago >= 0 && ago < RENEW_EVERY_MS) || !navigator.serviceWorker ||
        !navigator.serviceWorker.controller) return;
    save(KEY.renewed, Date.now());
    if (load(KEY.renewed) == null) return;     // nothing is kept here: it would go round
    signin.going = true;
    location.replace('/quick/?renew=' + Date.now());
  }

  // Tapped just as that is under way: it can wait, the food can't.
  function holdRenewal() {
    if (!signin.going) return;
    signin.going = false;
    try { localStorage.removeItem(KEY.renewed); } catch (e) { /* blocked */ }
    window.stop();
  }

  function afterUse() { setTimeout(function () { renew(); newPage(); }, 1000); }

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
        sync(true);
      }, function () {
        if (signin.tries > 60) clearInterval(signin.timer);
      });
    }, 2000);
  }

  // --- the rest of the app --------------------------------------------------------
  // A page of the full app comes from the server, so while that starts (or what
  // was just logged is on its way) a tap here waits for it, on a page that works.
  function go(url) {
    if (state.busy && !(state.ready && !waiting().length)) {
      state.goTo = state.goTo === url ? '' : url;          // a second tap: never mind
      drawBar();
      return;
    }
    state.goTo = '';
    if (state.status === 'offline') {
      drawBar();
      toast('That page needs a connection');
      return;
    }
    location.href = url;
  }

  function drawBar() {
    var starting = state.busy && !state.ready;
    var picked = '';
    document.querySelectorAll('.q-tab').forEach(function (tab) {
      var on = tab.getAttribute('href') === state.goTo;
      tab.classList.toggle('on', on);
      if (on) picked = tab.textContent.trim();
    });
    $('q-tabs').className = 'q-tabs' + (state.ready ? ' ready' : '');
    var line = $('q-ready');
    line.className = 'q-ready' + (state.goTo || starting ? ' starting' : '');
    line.textContent = picked ? picked + ' opens as soon as the app has started…'
      : starting ? 'The other pages are starting…'
      : state.ready ? 'The other pages are ready'
      : state.status === 'offline' ? 'The other pages need a connection'
      : state.status === 'signin' ? 'The other pages ask you to sign in first'
      : 'The other pages are not answering yet';
  }

  // --- drawing ----------------------------------------------------------------------
  function setStatus(kind, detail) {
    state.status = kind;
    state.detail = detail || '';
    drawStatus();
    drawBar();
  }

  function drawStatus() {
    var box = $('q-status');
    box.textContent = '';
    box.className = 'q-status';
    var n = waiting().length;
    var adds = n ? ' ' + plural(n, 'add') + ' waiting' : '';
    var saved = state.today ? ' Showing what this phone saved.' : '';
    var text = {
      '': n ? plural(n, 'add') + ' waiting.'
            : state.updatedAt ? 'Up to date · ' + C.timeOf(state.updatedAt) : '',
      loading: n ? 'Sending ' + plural(n, 'add') + '…' : 'Checking for news…',
      waking: 'Server waking up…' + (n ? ' Then it gets your ' + plural(n, 'add') + '.' : ''),
      offline: 'Offline.' + (n ? adds + ': sent when you are back online' +
                                 (canSendClosed ? '.' : ' with this page open.') : saved),
      signin: 'Your sign-in has expired.' + (n ? adds + '.' : saved),
      error: 'Could not reach the server (' + state.detail + ').' + (n ? adds + '.' : saved)
    }[state.status];
    if (state.status && state.status !== 'loading' && state.status !== 'waking') {
      box.className = 'q-status note';
    }
    box.appendChild(el('span', '', text));
    if (state.status === 'signin') {
      box.appendChild(button('', 'Sign in again', null, signInAgain));
    } else if (state.status === 'offline' || state.status === 'error') {
      box.appendChild(button('', 'Try again', null, function () { sync(true); }));
    }
  }

  function niceDay(iso) {
    var d = new Date(iso + 'T12:00:00');
    return WEEKDAYS[d.getDay()] + ' ' + d.getDate() + ' ' + MONTHS[d.getMonth()];
  }

  // A logged or planned food the way Today draws it (today.entry_row and
  // entry_tile): one line of a list, or a card, as Today is set.
  function asCards() { return !!(state.today && state.today.view === 'cards'); }

  // What the row needs, also from an answer or an add kept from before it had
  // the photo and the portion: then the food's own.
  function shown(e) {
    var food = state.byId[e.food_id] || {};
    return {
      name: e.name, own: e.own || food.own || e.name, eaten_at: e.eaten_at,
      photo: e.photo != null ? e.photo : food.photo, tweaked: e.tweaked,
      kcal: C.fmt(e.kcal, 'kcal') + ' kcal',
      amount: C.fmt(e.grams) + ' g · ' +
              C.fmt(e.grams / (e.serving || food.serving || 100), 'x') + 'x'
    };
  }

  // mark: '', 'waiting', 'saved' or 'refused'; onTap: the whole of it is a button.
  function entryRow(entry, mark, onTap) {
    var e = shown(entry);
    var cards = asCards();
    var item = el('li', mark);
    var box = onTap ? button('', null, 'Log ' + e.name + ' as eaten', onTap) : el('div');
    box.className = cards ? 'q-entry-card' : 'q-entry';
    item.appendChild(box);
    var amount = el('span', 'q-entry-amount q-num', e.amount);
    var name = el('span', 'q-entry-name', e.name);
    var pic = picture({ name: e.own, photo: e.photo }, cards ? 'q-entry-square' : 'q-entry-thumb');
    var badge = el('span', 'q-entry-state');
    if (ICONS[mark]) badge.innerHTML = ICONS[mark];
    var under = el('span', 'q-entry-under');
    under.appendChild(amount);
    if (e.tweaked) under.appendChild(el('span', 'q-tweaked q-num', 'TWEAKED'));
    if (cards) {
      box.appendChild(pic);
      box.appendChild(name);
      box.appendChild(under);
      var last = el('span', 'q-entry-under');
      last.appendChild(el('span', 'q-entry-kcal q-num',
                          e.kcal + (e.eaten_at && !onTap ? ' · ' + e.eaten_at : '')));
      last.appendChild(badge);
      box.appendChild(last);
    } else {
      box.appendChild(el('span', 'q-entry-time q-num', onTap ? '' : e.eaten_at || ''));
      box.appendChild(pic);
      var words = el('span', 'q-entry-words');
      words.appendChild(name);
      under.appendChild(badge);
      words.appendChild(under);
      box.appendChild(words);
      box.appendChild(el('span', 'q-entry-kcal q-num', e.kcal));
    }
    return item;
  }

  // Protein, carbs and fat, each with a bar towards its goal (today._strip_macro).
  function drawMacros(sum, known) {
    var box = $('q-macros');
    var goals = (state.today && state.today.goals) || {};
    box.textContent = '';
    [['protein_g', 'Protein', 'protein'], ['carbs_g', 'Carbs', 'carbs'],
     ['fat_g', 'Fat', 'fat']].forEach(function (m) {
      var grams = known ? sum(m[0]) : 0;
      var goal = goals[m[0]];
      var one = el('div', 'q-macro');
      one.appendChild(el('div', 'q-muted', m[1]));
      var line = el('div', 'q-num q-macro-line', known ? C.fmt(grams) : '–');
      line.appendChild(el('span', 'q-muted', goal ? '/' + C.fmt(goal) + ' g' : ' g'));
      one.appendChild(line);
      var bar = el('div', 'q-bar');
      bar.setAttribute('aria-hidden', 'true');
      var fill = el('div');
      fill.style.width = (goal ? Math.min(100, grams / goal * 100) : 0) + '%';
      fill.style.background = 'var(--ph-' + m[2] + ')';
      bar.appendChild(fill);
      one.appendChild(bar);
      box.appendChild(one);
    });
  }

  function drawToday() {
    var day = currentDay();
    var today = state.today && state.today.day === day ? state.today : null;
    var mine = state.queue.filter(function (q) { return q.day === day; });
    var open = mine.filter(function (q) { return q.state === 'waiting'; });
    var sum = function (key) {
      return (today ? today[key] : 0) + open.reduce(function (s, q) { return s + q[key]; }, 0);
    };
    $('q-day').textContent = niceDay(day);
    $('q-eaten-word').textContent = C.isEarly(new Date(), dayEnd()) ? 'Eaten so far' : 'Eaten';
    var known = today || open.length;
    var kcal = known ? sum('kcal') : null;
    $('q-kcal').textContent = kcal == null ? '–' : C.fmt(kcal, 'kcal');
    var goal = state.today && state.today.goal_kcal;
    $('q-goal').textContent = goal ? '/ ' + C.fmt(goal, 'kcal') + ' kcal' : 'kcal';
    var left = $('q-left');
    left.textContent = '';
    left.classList.toggle('over', !!(goal && kcal > goal));
    if (goal && kcal != null) {
      left.appendChild(el('span', '', C.fmt(Math.abs(goal - kcal), 'kcal')));
      left.appendChild(el('span', 'q-left-word', kcal > goal ? ' kcal over' : ' kcal left'));
    }
    drawMacros(sum, known);
    $('q-note').textContent = !today
      ? (open.length ? 'Only what you added here: the rest of today has not loaded yet.'
                     : 'Nothing loaded for today yet.')
      : open.length ? 'Includes ' + plural(open.length, 'add') + ' that ' +
        (open.length === 1 ? 'has' : 'have') + ' not reached the server yet.' : '';

    var list = $('q-entries');
    list.textContent = '';
    list.className = 'q-entries' + (asCards() ? ' cards' : '');
    var all = C.inOrder((today ? today.entries : []).concat(mine), dayEnd());
    $('q-count').textContent = all.length ? plural(all.length, 'food') : '';
    if (today && !all.length) list.appendChild(el('li', 'q-empty q-muted', 'Nothing logged yet'));
    all.forEach(function (e) {
      if (!e.client_id) {
        list.appendChild(entryRow(e, state.justSaved[e.id] ? 'saved' : ''));
        return;
      }
      var row = entryRow(e, e.state);
      var title = row.querySelector('.q-entry-name');
      if (e.state === 'refused') {
        title.parentNode.insertBefore(el('span', 'q-entry-reason', 'Not logged: ' + e.reason),
                                      title.nextSibling);
      } else {
        title.appendChild(el('span', 'q-hidden', ' (waiting to be sent)'));
      }
      if (!e.sending) {
        row.firstChild.appendChild(button('q-entry-remove', '×',
          'Remove ' + e.name + ' from the queue', function () { takeOut(e); }));
      }
      list.appendChild(row);
    });
    drawPlan(day);
  }

  // What is planned for today and not eaten yet, as last heard: also from
  // yesterday's answer, which has the days after it (quick.PLAN_DAYS). A tap
  // logs it, as on Today: it is in the list above then, waiting; taken out
  // there, it is back.
  function drawPlan(day) {
    var tapped = {};
    state.queue.forEach(function (q) { if (q.planned_id) tapped[q.planned_id] = true; });
    var plan = ((state.today && state.today.planned) || []).filter(function (p) {
      return p.day === day && !tapped[p.id];
    });
    $('q-plan-title').hidden = !plan.length;
    var list = $('q-plan');
    list.textContent = '';
    list.className = 'q-entries q-plan' + (asCards() ? ' cards' : '');
    plan.forEach(function (p) {
      list.appendChild(entryRow(p, '', function () { eat(p); }));
    });
  }

  // The photos of the days ahead, so that sw.js has them when there is no server.
  function keepPhotos() {
    ((state.today && state.today.planned) || []).forEach(function (p) {
      if (p.photo) new Image().src = p.photo;
    });
  }

  // Out of the queue, unless it is being sent, or was while this page was away.
  function takeOut(q) {
    outbox.unlessBusy(function () {
      return takeIn().then(function () {
        if (state.queue.indexOf(q) < 0) {
          toast(q.name + ' was logged already');
          return undefined;
        }
        state.queue = state.queue.filter(function (o) { return o !== q; });
        return saveQueue();
      });
    }).then(function (free) {
      if (free === false) toast('It is being sent right now');
      render();
    });
  }

  function placeholder(name, extra, icon) {
    var text = (name || '?').trim() || '?';
    var sum = 0;
    for (var i = 0; i < text.length; i++) sum += text.charCodeAt(i);
    // the food's emoji when it has one, else its initial
    var box = el('div', 'q-letter' + (icon ? ' q-emoji' : '') + (extra ? ' ' + extra : ''),
                 icon || text.charAt(0).toUpperCase());
    // a quiet tile with the letter in the colour, as ui.food_thumb draws it
    box.style.background = COLORS[sum % COLORS.length] + '22';
    box.style.color = COLORS[sum % COLORS.length];
    box.setAttribute('aria-hidden', 'true');
    return box;
  }

  function picture(food, extra) {
    if (!food.photo) return placeholder(food.name, extra, food.icon);
    var img = el('img', 'q-photo' + (extra ? ' ' + extra : ''));
    img.alt = '';
    img.loading = 'lazy';
    img.decoding = 'async';
    img.src = food.photo;
    img.addEventListener('error', function () {      // offline, and not kept
      img.replaceWith(placeholder(food.name, extra, food.icon));
    });
    return img;
  }

  function tile(food, sub, grams) {
    var box = button('q-tile', null, null, function () { openSheet(food, grams); });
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
        box.appendChild(tile(f, 'per ' + C.fmt(f.serving) + ' g', null));
      });
      return;
    }
    var recent = (state.foods.recent || []).filter(function (r) { return state.byId[r.id]; });
    hint.textContent = recent.length ? 'Recent' : 'Search for a food to log.';
    recent.forEach(function (r) {
      box.appendChild(tile(state.byId[r.id], C.fmt(r.grams) + ' g last time', r.grams));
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
    drawBar();
  }

  // --- how much? ----------------------------------------------------------------------
  var sheet = null;

  function portionPhrase(label) { return /^\d/.test(label) ? label : '1 ' + label; }

  function amountProblem(grams) {             // today._amount_problem
    if (!(grams > 0)) return 'Enter an amount above 0 g';
    if (grams > MAX_GRAMS) {
      return C.fmt(grams, 'kcal') + ' g looks like a typing slip (the limit is 10 kg)';
    }
    return '';
  }

  function openSheet(food, grams) {
    closeSheet();
    holdRenewal();
    var serving = food.serving || 100;
    var s = { grams: C.round(grams || food.last || serving, 1) };
    var back = el('div', 'q-sheet-back');
    var box = el('div', 'q-sheet');
    box.setAttribute('role', 'dialog');
    box.setAttribute('aria-modal', 'true');
    box.setAttribute('aria-labelledby', 'q-sheet-title');
    back.appendChild(box);

    var head = el('div', 'q-sheet-head');
    var title = el('h2', 'q-sheet-title', 'How much?');
    title.id = 'q-sheet-title';
    head.appendChild(title);
    head.appendChild(button('q-icon-btn', '×', 'Close', closeSheet));
    box.appendChild(head);

    var about = el('div', 'q-sheet-food');
    about.appendChild(picture(food, 'q-thumb'));
    var words = el('div', 'q-sheet-words');
    words.appendChild(el('div', 'q-sheet-name', food.name));
    words.appendChild(el('div', 'q-muted q-small', food.portion
      ? (food.meal ? 'One portion: ' + food.portion + ' (≈ ' + C.fmt(serving) + ' g)'
                   : portionPhrase(food.portion) + ' ≈ ' + C.fmt(serving) + ' g')
      : '1 portion = ' + C.fmt(serving) + ' g'));
    about.appendChild(words);
    box.appendChild(about);

    var fields = el('div', 'q-amounts');
    function field(label, step) {
      var wrap = el('label', 'q-field');
      wrap.appendChild(el('span', 'q-muted q-small', label));
      var input = el('input', 'q-num');
      input.type = 'number';
      input.inputMode = 'decimal';
      input.min = '0';
      input.step = step;
      wrap.appendChild(input);
      fields.appendChild(wrap);
      return input;
    }
    var gramsIn = field('Grams', 'any');
    var portionsIn = field('Portions', '0.25');
    box.appendChild(fields);
    var line = el('div', 'q-amount-line q-num');
    line.setAttribute('aria-live', 'polite');
    box.appendChild(line);
    var problem = el('div', 'q-problem');
    problem.setAttribute('role', 'alert');

    // what this amount comes to (the food's standard values)
    function show(syncGrams, syncPortions) {
      if (syncGrams) gramsIn.value = s.grams;
      if (syncPortions) portionsIn.value = C.portionsOf(s.grams, serving);
      var g = s.grams / 100;
      line.textContent = C.fmt(food.kcal * g, 'kcal') + ' kcal · protein ' +
                         C.fmt(food.protein_g * g) + ' g';
      problem.textContent = '';
    }
    // typed: the other field follows, the one being typed in is left alone
    gramsIn.addEventListener('input', function () {
      s.grams = Math.max(0, C.round(Number(gramsIn.value) || 0, 1));
      show(false, true);
    });
    portionsIn.addEventListener('input', function () {
      s.grams = Math.max(0, C.round((Number(portionsIn.value) || 0) * serving, 1));
      show(true, false);
    });
    // + and − count portions, and the grams follow (portions.step)
    function step(by) {
      var next = C.step(s.grams, serving, by);
      s.grams = next[1];
      show(true, false);
      portionsIn.value = next[0];
    }
    var steps = el('div', 'q-steps');
    steps.appendChild(button('q-round', '−', 'One portion less', function () { step(-1); }));
    steps.appendChild(button('q-round', '+', 'One portion more', function () { step(1); }));
    box.appendChild(steps);

    // 1× sets one portion; the others multiply what is there (ui.AMOUNT_BUTTONS)
    var chips = el('div', 'q-chips');
    [[1 / 3, '×⅓', 'A third of the amount'], [0.5, '×½', 'Half the amount'],
     [null, '1×', 'One portion'], [2, '×2', 'Twice the amount'],
     [3, '×3', 'Three times the amount']].forEach(function (m) {
      chips.appendChild(button('q-chip', m[1], m[2], function () {
        s.grams = m[0] === null ? C.gramsOf(1, serving) : C.times(s.grams, serving, m[0])[1];
        show(true, true);
      }));
    });
    box.appendChild(chips);
    box.appendChild(problem);
    box.appendChild(button('q-add', 'Add', null, function () {
      var why = amountProblem(s.grams);
      if (why) { problem.textContent = why; return; }
      add(food, s.grams);
    }));

    back.addEventListener('click', function (e) { if (e.target === back) closeSheet(); });
    document.body.appendChild(back);
    document.body.classList.add('q-locked');
    sheet = { back: back, opener: document.activeElement };
    show(true, true);
  }

  function closeSheet() {
    if (!sheet) return;
    sheet.back.remove();
    document.body.classList.remove('q-locked');
    var opener = sheet.opener;
    sheet = null;
    if (opener && opener.focus && document.contains(opener)) opener.focus({ preventScroll: true });
    afterUse();
  }

  document.addEventListener('keydown', function (e) { if (e.key === 'Escape') closeSheet(); });

  // --- adding ---------------------------------------------------------------------------
  var toastTimer = null;

  function toast(text) {
    var box = $('q-toast');
    box.textContent = text;
    box.classList.add('show');
    clearTimeout(toastTimer);
    toastTimer = setTimeout(function () { box.classList.remove('show'); }, 2500);
  }

  // Into the queue, as eaten now.
  function enqueue(q) {
    var now = new Date();
    q.client_id = newId();
    q.day = q.day || C.dayOf(now, dayEnd());
    q.eaten_at = C.timeOf(now);
    q.added_at = now.toISOString();
    q.state = 'waiting';
    state.queue.push(q);
    saveQueue();
  }

  // A planned food, eaten: the server turns that entry into a real one, with
  // its own amount and ingredients.
  function eat(p) {
    enqueue({ planned_id: p.id, food_id: p.food_id, name: p.name, grams: p.grams, kcal: p.kcal,
              protein_g: p.protein_g, carbs_g: p.carbs_g, fat_g: p.fat_g, day: p.day,
              own: p.own, photo: p.photo, serving: p.serving, tweaked: p.tweaked });
    render();
    toast('Logged ' + p.name + ', ' + C.fmt(p.grams) + ' g');
    sync(false);
  }

  function add(food, grams) {
    var g = grams / 100;
    enqueue({ food_id: food.id, name: food.name, grams: grams, kcal: food.kcal * g,
              protein_g: food.protein_g * g, carbs_g: food.carbs_g * g, fat_g: food.fat_g * g,
              own: food.own, photo: food.photo, serving: food.serving });
    // the amount offered next time, until the server says it anew
    food.last = grams;
    (state.foods.recent || []).forEach(function (r) { if (r.id === food.id) r.grams = grams; });
    save(KEY.foods, state.foods);
    closeSheet();
    var search = $('q-search');
    if (search.value) { search.value = ''; state.term = ''; }
    render();
    window.scrollTo(0, 0);        // to what was just added, from anywhere in the search
    toast('Added ' + food.name + ', ' + C.fmt(grams) + ' g');
    sync(false);
  }

  // --- a new version of this page ---------------------------------------------------
  // Its worker has fetched it while the old one is on the screen: show it now,
  // not the next time the app is opened, unless something is being typed.
  var isNew = false;
  function newPage() {
    if (!isNew || inUse() || state.busy || signin.going) return;
    isNew = false;
    location.reload();
  }

  // --- start ------------------------------------------------------------------------
  if (location.search.indexOf('?renew=') === 0) history.replaceState(null, '', '/quick/');
  index();
  render();
  $('q-search').addEventListener('input', function (e) {
    state.term = e.target.value || '';
    if (state.term) holdRenewal();
    else afterUse();
    drawTiles();
  });
  // To the search and the foods you had lately, as Add food on Today
  $('q-to-find').addEventListener('click', function () {
    var still = window.matchMedia && matchMedia('(prefers-reduced-motion: reduce)').matches;
    $('q-search').scrollIntoView({ block: 'start', behavior: still ? 'auto' : 'smooth' });
  });
  // Tapped, the search comes to the top of the screen, with the foods under it
  // (above the keyboard); again while the keyboard comes up, which makes the
  // browser scroll by itself. The app's own pages do the same
  // (ui._TO_TOP_ON_FOCUS).
  $('q-search').addEventListener('focus', function toTop(e) {
    var box = e.target;
    var still = window.matchMedia && matchMedia('(prefers-reduced-motion: reduce)').matches;
    var up = function () { box.scrollIntoView({block: 'start', behavior: still ? 'auto' : 'smooth'}); };
    up();
    var vv = window.visualViewport;
    if (!vv) return;
    var wait = null;
    var again = function () { clearTimeout(wait); wait = setTimeout(up, 100); };
    vv.addEventListener('resize', again);
    setTimeout(function () { vv.removeEventListener('resize', again); }, 1500);
  });
  document.querySelectorAll('.q-tab').forEach(function (tab) {
    tab.addEventListener('click', function (e) {
      if (e.ctrlKey || e.metaKey || e.shiftKey) return;    // in a new tab: the browser's
      e.preventDefault();
      go(tab.getAttribute('href'));
    });
  });
  // Back from another page with this one kept as it was left
  window.addEventListener('pageshow', function (e) { if (e.persisted) sync(true); });
  window.addEventListener('online', function () { sync(true); });
  var hiddenAt = 0;
  document.addEventListener('visibilitychange', function () {
    if (document.hidden) { hiddenAt = Date.now(); return; }
    if (hiddenAt && Date.now() - hiddenAt > 30000) sync(true);   // back after a while
    else if (waiting().length) sync(false);
    else drawToday();
  });
  setInterval(function () {
    if (waiting().length && !state.busy && state.status !== 'signin') sync(false);
  }, RETRY_MS);
  if ('serviceWorker' in navigator) {
    if (navigator.serviceWorker.controller) {          // not at the very first visit
      navigator.serviceWorker.addEventListener('controllerchange', function () {
        isNew = true;
        newPage();
      });
    }
    navigator.serviceWorker.register('/quick/sw.js', { scope: '/quick/' })
      .catch(function () { /* the page still works, it just isn't kept */ });
  }
  if (waiting().length) keepForWorker();
  sync(true);
})();
