/* The quick-log page's service worker: it keeps the page on the phone, so
   it opens at once, offline too. Its scope is /quick/; nothing else in the
   app goes through it. Data (/api/quick/...) is never taken from here: the
   page asks the server each time and keeps the last answer itself.

   VERSION changes with every change to the page's files (main.py fills it
   in), which installs this worker anew with a fresh cache. */
'use strict';
var VERSION = '{{VERSION}}';
var SHELL = 'quick-shell-' + VERSION;
var PHOTOS = 'quick-photos';
var MAX_PHOTOS = 300;
var PAGE = '/quick/';
var FILES = [PAGE,
  '/static/quick/quick.css?v=' + VERSION,
  '/static/quick/quick-core.js?v=' + VERSION,
  '/static/quick/quick.js?v=' + VERSION,
  '/static/favicon.png'];

self.addEventListener('install', function (event) {
  event.waitUntil(caches.open(SHELL)
    .then(function (cache) { return cache.addAll(FILES); })
    .then(function () { return self.skipWaiting(); }));
});

self.addEventListener('activate', function (event) {
  event.waitUntil(caches.keys().then(function (keys) {
    return Promise.all(keys.filter(function (k) {
      return k.indexOf('quick-shell-') === 0 && k !== SHELL;
    }).map(function (k) { return caches.delete(k); }));
  }).then(function () { return self.clients.claim(); }));
});

// Only a real answer is kept: not an error, and not the sign-in page (a
// redirect) when the sign-in has expired.
function keepable(response) {
  return response && response.ok && response.type === 'basic' && !response.redirected;
}

// The page: from the phone at once; the server's copy replaces it for the
// next time, in the background.
function page(event) {
  return caches.open(SHELL).then(function (cache) {
    return cache.match(PAGE).then(function (kept) {
      var fresh = fetch(event.request).then(function (response) {
        if (keepable(response)) cache.put(PAGE, response.clone());
        return response;
      });
      if (kept) {
        event.waitUntil(fresh.catch(function () { /* offline: keep the copy */ }));
        return kept;
      }
      return fresh;
    });
  });
}

// The page's own files carry the version in their name: never changed.
function file(request) {
  return caches.open(SHELL).then(function (cache) {
    return cache.match(request).then(function (kept) {
      return kept || fetch(request).then(function (response) {
        if (keepable(response)) cache.put(request, response.clone());
        return response;
      });
    });
  });
}

// A food's photo never changes under its name (storage.py): keep the ones
// the page shows, up to MAX_PHOTOS.
function photo(request) {
  return caches.open(PHOTOS).then(function (cache) {
    return cache.match(request).then(function (kept) {
      return kept || fetch(request).then(function (response) {
        if (keepable(response)) {
          cache.put(request, response.clone()).then(function () {
            return cache.keys();
          }).then(function (keys) {
            return Promise.all(keys.slice(0, Math.max(0, keys.length - MAX_PHOTOS))
              .map(function (k) { return cache.delete(k); }));
          }).catch(function () { /* storage full: not kept */ });
        }
        return response;
      });
    });
  });
}

self.addEventListener('fetch', function (event) {
  var request = event.request;
  if (request.method !== 'GET') return;
  var url = new URL(request.url);
  if (url.origin !== self.location.origin) return;
  if (request.mode === 'navigate') {
    // ?gcp-iap-mode=... is for the sign-in in front of the app: let it through
    if (url.pathname === PAGE && !url.search) event.respondWith(page(event));
    return;
  }
  if (url.pathname.indexOf('/static/') === 0) event.respondWith(file(request));
  else if (url.pathname.indexOf('/food-images/') === 0) event.respondWith(photo(request));
});
