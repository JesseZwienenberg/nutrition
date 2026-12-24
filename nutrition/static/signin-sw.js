/* One more try when Google's sign-in trips (nutrition/core/signin.py).

   This service worker's scope is /_gcp_gatekeeper/, the address where Google
   hands you back to the app after renewing the sign-in. No page of the app
   goes through it. Normally that address answers with a redirect to the app,
   which is passed on untouched. Now and then it shows an error page instead
   ("There was a problem with your request ... Error code 11"); then the app
   is opened again, once. A second error within RETRY_MS is shown as it is, so
   this can never go round in circles. */
'use strict';
var RETRY_MS = 60000;
var STORE = 'signin-retry';
var KEY = '/_gcp_gatekeeper/last-retry';   // a name in the cache, never fetched
var HOME = '/today';

// Whether to try again now; remembers that it did. Without a working store
// there is no way to know, so then: no.
function mayRetry() {
  return caches.open(STORE).then(function (cache) {
    return cache.match(KEY).then(function (kept) {
      return kept ? kept.text() : '0';
    }).then(function (at) {
      var ago = Date.now() - Number(at);
      if (ago >= 0 && ago < RETRY_MS) return false;
      return cache.put(KEY, new Response(String(Date.now()))).then(function () { return true; });
    });
  }).catch(function () { return false; });
}

function handBack(request) {
  return fetch(request).then(function (response) {
    if (response.type === 'opaqueredirect') return response;   // all is well
    return response.clone().text().then(function (text) {
      // the help page that Google's error names
      if (text.indexOf('iap/docs/faq') < 0) return response;
      return mayRetry().then(function (yes) {
        return yes ? Response.redirect(HOME, 302) : response;
      });
    }, function () { return response; });
  });
}

self.addEventListener('install', function () { self.skipWaiting(); });

self.addEventListener('fetch', function (event) {
  var request = event.request;
  if (request.mode !== 'navigate' || request.method !== 'GET') return;
  event.respondWith(handBack(request));
});
