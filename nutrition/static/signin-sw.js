/* Tries again when Google's sign-in trips (nutrition/core/signin.py).

   Every page of the app is loaded through this service worker, and handed on
   untouched, except Google's error page ("There was a problem with your
   request ... Error code 11"). Then the app is opened again: at once, and if
   that fails too after 2 and after 5 seconds. After that a page says what
   went wrong, with what is needed to find out why.

   The first version (24 December 2026) watched only /_gcp_gatekeeper/ and
   only GET, and tried once; Jesse still got the bare error that evening. So:
   any address, POST too. If he ever sees the bare error again, this worker
   did not run at all.

   It also opens Log food when the app is opened on a phone while the server
   is asleep (30 December 2026): see opened().

   The quick page has a worker of its own (/quick/sw.js). */
'use strict';
var WAITS = [0, 2000, 5000];        // before each new try
var RUN_MS = 60000;                 // errors this close together are one run
var STORE = 'signin-retry';
var KEY = '/signin-retry';          // a name in the cache, never fetched
var HOME = '/';
var ERROR = 'There was a problem with your request';
// Not pages: files, some of which take minutes (the backup)
var LEAVE = /^\/(quick|api|static|food-images|backup|_nicegui)(\/|$)/;

var QUICK = '/quick/';
var ANSWER_MS = 2000;               // as in core/idle.py: a server that is on answers within this

self.addEventListener('install', function (event) {
  self.skipWaiting();
  // Pictures, scripts and the like need not wake this worker (Chrome 123+)
  try {
    if (event.addRoutes) {
      event.waitUntil(event.addRoutes({condition: {not: {requestMode: 'navigate'}},
                                       source: 'network'}).catch(function () {}));
    }
  } catch (e) { /* then they pass through the check below */ }
});

// Whether this is Google's error. Reads only the start of a page, so a page
// of the app still shows while the rest of it comes in.
function isError(response) {
  var type = response.headers.get('content-type') || 'text/html';
  if (response.type === 'opaqueredirect' || !response.body || type.indexOf('text/') !== 0) {
    return Promise.resolve(false);
  }
  var reader = response.clone().body.getReader(), decoder = new TextDecoder(), text = '';
  function more() {
    return reader.read().then(function (part) {
      if (part.value) text += decoder.decode(part.value, {stream: true});
      if (!part.done && text.length < 1000) return more();
      reader.cancel().catch(function () {});
      text = text.slice(0, 1000);
      return text.indexOf(ERROR) >= 0 && text.indexOf('iap/docs/faq') >= 0;
    });
  }
  return more().catch(function () { return false; });
}

// How many tries this run has had, this one counted. Without a working store
// there is no way to know, so then: all of them.
function countTry() {
  return caches.open(STORE).then(function (cache) {
    return cache.match(KEY).then(function (kept) {
      return kept ? kept.json() : null;
    }).then(function (run) {
      var ago = run ? Date.now() - run.at : -1;
      if (!(ago >= 0 && ago < RUN_MS)) run = {at: Date.now(), tries: 0};
      run.tries += 1;
      return cache.put(KEY, new Response(JSON.stringify(run))).then(function () {
        return run.tries;
      });
    });
  }).catch(function () { return WAITS.length + 1; });
}

function escaped(text) {
  return text.replace(/[&<>"]/g, function (c) { return '&#' + c.charCodeAt(0) + ';'; });
}

function page(title, text, script) {
  return new Response('<!doctype html><html lang="en"><head><meta charset="utf-8">'
    + '<meta name="viewport" content="width=device-width, initial-scale=1">'
    + '<title>' + title + '</title><style>'
    + 'body{margin:0;min-height:100vh;display:flex;align-items:center;justify-content:center;'
    + 'text-align:center;font-family:system-ui,sans-serif;background:#f4f4f5;color:#18181b}'
    + 'main{padding:24px;max-width:420px}h1{font-size:20px;margin:0 0 8px}'
    + 'p{margin:0 0 20px;opacity:.7;overflow-wrap:anywhere}'
    + 'button{font:inherit;font-weight:600;padding:12px 28px;border:0;border-radius:999px;'
    + 'background:#18181b;color:#fff}'
    + '@media(prefers-color-scheme:dark){body{background:#18181b;color:#f4f4f5}'
    + 'button{background:#f4f4f5;color:#18181b}}</style></head><body><main><h1>' + title
    + '</h1><p>' + text + '</p><button onclick="go()">Try again</button></main><script>'
    + script + '</script></body></html>',
    {headers: {'Content-Type': 'text/html; charset=utf-8', 'Cache-Control': 'no-store'}});
}
var GO_HOME = 'function go(){location.replace("' + HOME + '")}';

function tryAgain(request, response) {
  return countTry().then(function (tries) {
    if (tries === 1) return Response.redirect(HOME, 302);
    if (tries <= WAITS.length) {
      return page('Signing in again…', 'Google\'s sign-in tripped. One moment.',
        GO_HOME + 'setTimeout(go,' + WAITS[tries - 1] + ')');
    }
    // the address without what follows "?": that can hold sign-in codes
    return page('Google\'s sign-in keeps failing', 'Error code 11, after ' + WAITS.length
      + ' new tries. For finding out why: ' + escaped(request.method + ' '
      + new URL(request.url).pathname + ', status ' + response.status) + '.', GO_HOME);
  });
}

// 401 is Google's answer to a script with an expired sign-in; a page gets the
// sign-in itself. A request from here says Sec-Fetch-Dest "empty", not
// "document", so should Google ever take it for a script's: out of the way,
// and the page loads as if there were no worker. The next time the app is
// opened it registers again.
function stepAside(request) {
  return self.registration.unregister().then(function () {
    return page('Signing in…', 'One moment.', (request.method === 'GET'
      ? 'function go(){location.reload()}' : GO_HOME) + 'go()');
  });
}

// Is this the app being opened, and not a page he goes to inside it? An app
// installed before 30 December opens on Home until the phone takes over the
// new opening page, and Android, having stopped the app, brings it back on the
// page it was left on. Both would wait for a server that has to start. Inside
// the app there is a page of it open already, and this one has a referrer.
// Answers 'now' (Log food at once), 'late' (only when the server doesn't
// answer in time) or '' (load the page, whatever it takes).
function opened(request) {
  var url = new URL(request.url);
  if (request.method !== 'GET' || !/Android|Mobile/.test(navigator.userAgent)
      || url.pathname.indexOf('/_gcp_') === 0           // signing in
      || /[?&](ask|gcp-iap-mode)=/.test(url.search)     // a shortcut to the chat; signing in
      || (url.pathname === '/weight' && !request.referrer)) {   // the shortcut Weigh in
    return Promise.resolve('');
  }
  return Promise.all([
    caches.match(QUICK),                                // has this phone kept it?
    self.clients.matchAll({type: 'window', includeUncontrolled: true})
  ]).then(function (found) {
    var first = !found[1].length;
    if (!found[0] || (!first && request.referrer)) return '';
    return first && url.pathname === HOME ? 'now' : 'late';
  }).catch(function () { return ''; });
}

function logFood() { return Response.redirect(QUICK, 302); }

function load(request, noConnection) {
  return fetch(request).then(function (response) {
    if (response.status === 401) return stepAside(request);
    return isError(response).then(function (yes) {
      return yes ? tryAgain(request, response) : response;
    });
  }, noConnection);
}

// Chrome's own "you're offline" page does not show for a page that comes
// through a worker, so this takes its place, and goes on by itself too
function offline(request) {
  return page('No connection', 'Healthbar can\'t be reached right now.',
    (request.method === 'GET' ? 'function go(){location.reload()}' : GO_HOME)
    // "online" can come just before the network works, so also after 5 s;
    // each only once, not to throw away a load under way (core/idle.py)
    + 'var busy=0;function once(){if(!busy&&navigator.onLine){busy=1;go()}}'
    + 'addEventListener("online",once);setTimeout(once,5000)');
}

self.addEventListener('fetch', function (event) {
  var request = event.request;
  if (request.mode !== 'navigate' || LEAVE.test(new URL(request.url).pathname)) return;
  event.respondWith(opened(request).then(function (how) {
    if (how === 'now') return logFood();                // which wakes the server itself
    if (!how) return load(request, function () { return offline(request); });
    return Promise.race([load(request, logFood), new Promise(function (done) {
      setTimeout(function () { done(logFood()); }, ANSWER_MS);
    })]);
  }));
});
