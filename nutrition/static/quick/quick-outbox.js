/* What the quick-log page still has to send, kept where its service worker
   can reach it too, so that food logged just before the app is closed is sent
   all the same (Background Sync: the browser wakes sw.js when there is a
   connection). Used by quick.js and by sw.js; tests/test_quick_outbox.py runs
   it with node.

   The page's own queue (localStorage) stays the truth. Here are two notes:
   "waiting", what the page wants sent, written only by the page; and "sent",
   what the worker sent and what the server said, written by the worker and
   cleared by the page once it has taken it in. Sending, taking in and taking
   something out of the queue happen under one lock, so page and worker never
   do so at the same time: an add that was sent, and then deleted in the full
   app, must not be sent once more. */
(function (root, make) {
  'use strict';
  if (typeof module !== 'undefined' && module.exports) module.exports = make;
  else root.QuickOutbox = make(root.caches, root.navigator && root.navigator.locks);
})(typeof self !== 'undefined' ? self : this, function (caches, locks) {
  'use strict';
  var STORE = 'quick-outbox';
  var LOCK = 'quick-send';
  var BATCH = 50;                       // quick.MAX_ITEMS

  function read(name) {
    if (!caches) return Promise.resolve(null);
    return caches.open(STORE).then(function (c) { return c.match('/quick/' + name); })
      .then(function (kept) { return kept ? kept.json() : null; })
      .catch(function () { return null; });
  }

  function write(name, value) {
    return caches.open(STORE).then(function (c) {
      return c.put('/quick/' + name, new Response(JSON.stringify(value)));
    });
  }

  // One at a time, page and worker together.
  function exclusive(work) {
    return locks ? locks.request(LOCK, work) : Promise.resolve().then(work);
  }

  // The same, but not when something is being sent right now: then false.
  function unlessBusy(work) {
    if (!locks) return Promise.resolve().then(work).then(function () { return true; });
    return locks.request(LOCK, { ifAvailable: true }, function (lock) {
      if (!lock) return false;
      return Promise.resolve(work()).then(function () { return true; });
    });
  }

  // The page's side: what waits now (written in the order it was asked).
  var last = Promise.resolve();
  function keep(day, entries) {
    if (!caches) return Promise.resolve();
    last = last.then(function () { return write('waiting', { day: day, entries: entries }); })
      .catch(function () { /* storage full: then only the page sends */ });
    return last;
  }

  // What the worker sent since the page last looked: {results, today}.
  function sent() { return read('sent'); }
  function clearSent() {
    if (!caches) return Promise.resolve();
    return caches.open(STORE).then(function (c) { return c.delete('/quick/sent'); });
  }

  // The worker's side: send all that waits. post(body) resolves to the
  // server's answer, or rejects; then the browser tries again later.
  function sendWaiting(post) {
    function next() {
      return Promise.all([read('waiting'), sent()]).then(function (both) {
        var waiting = both[0], done = both[1] || { results: [] };
        var ids = {};
        done.results.forEach(function (r) { ids[r.client_id] = true; });
        var batch = ((waiting && waiting.entries) || []).filter(function (e) {
          return !ids[e.client_id];
        }).slice(0, BATCH);
        if (!batch.length) return undefined;
        return post({ day: waiting.day, entries: batch }).then(function (answer) {
          if (!answer.results.length) return undefined;       // not to go round for ever
          return write('sent', { results: done.results.concat(answer.results),
                                 today: answer.today }).then(next);
        });
      });
    }
    return exclusive(next);
  }

  return { exclusive: exclusive, unlessBusy: unlessBusy, keep: keep, sent: sent,
           clearSent: clearSent, sendWaiting: sendWaiting, BATCH: BATCH };
});
