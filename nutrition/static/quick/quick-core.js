/* The quick-log page's pure functions: no page, no network. The page loads
   this file as window.QuickCore; the tests load it with node
   (tests/test_quick_js.py). Each one follows the Python function it names,
   so the phone and the server agree. */
(function (root, make) {
  'use strict';
  var core = make();
  if (typeof module !== 'undefined' && module.exports) module.exports = core;
  else root.QuickCore = core;
})(this, function () {
  'use strict';

  var QUARTERS = 4;            // portions.QUARTERS
  var SHARES = 24;             // portions.SHARES
  var EARLY_UNTIL = 20;        // ui.EARLY_UNTIL

  function pad(n) { return (n < 10 ? '0' : '') + n; }

  // Python's round(value, digits), as text: from the exact value of the
  // double (as toFixed), and a value exactly halfway goes to the even
  // neighbour (round(2.5) is 2, 12.25 -> "12.2"). Exactly halfway are the
  // doubles where value * 2 ** (digits + 1) is an odd whole number.
  function fixed(value, digits) {
    var tie = value * Math.pow(2, digits + 1);
    if (Number.isInteger(tie) && Math.abs(tie % 2) === 1) {
      var scale = Math.pow(10, digits);
      var down = Math.floor(value * scale);              // exact: ends in .5
      var even = down % 2 === 0 ? down : down + 1;
      return (even / scale).toFixed(digits);
    }
    return value.toFixed(digits);
  }
  function round(x, digits) { return Number(fixed(x, digits || 0)); }
  function round1(x) { return round(x, 1); }
  function round2(x) { return round(x, 2); }

  // --- portions.py ------------------------------------------------------------
  function gramsOf(portions, serving) {
    return round1(Math.max(0, portions) * serving);
  }

  function portionsOf(grams, serving) {
    if (!serving || serving <= 0) return 0;
    var exact = grams / serving;
    var quarter = round(exact * QUARTERS) / QUARTERS;
    if (Math.abs(gramsOf(quarter, serving) - round1(grams)) < 0.05) return quarter;
    return round2(exact);
  }

  // One portion more (by = 1) or less (-1): [portions, grams].
  function step(grams, serving, by) {
    var portions = Math.max(0, round2(portionsOf(grams, serving) + by));
    return [portions, gramsOf(portions, serving)];
  }

  // The amount multiplied by factor (×⅓, ×½, ×2, ×3): [portions, grams]. A whole
  // number of 24ths of a portion is multiplied as that count, so ×⅓ and then ×3
  // comes back to where it was.
  function times(grams, serving, factor) {
    grams = Math.max(0, grams);
    if (serving && serving > 0) {
      var share = round(grams / serving * SHARES) / SHARES;
      if (Math.abs(gramsOf(share, serving) - round1(grams)) < 0.05) {
        var portions = share * factor;
        return [round2(portions), gramsOf(portions, serving)];
      }
    }
    var next = round1(grams * factor);
    return [portionsOf(next, serving), next];
  }

  // --- clock.py ---------------------------------------------------------------
  function dayEndHours(dayEnd) {
    return /^0[0-6]:00$/.test(dayEnd || '') ? parseInt(dayEnd.slice(0, 2), 10) : 0;
  }

  function isoDate(d) {
    return d.getFullYear() + '-' + pad(d.getMonth() + 1) + '-' + pad(d.getDate());
  }

  // clock.today: the date of the day it is at `now` (local time). Before the
  // day's end ("04:00") it is still the day before.
  function dayOf(now, dayEnd) {
    if (now.getHours() >= dayEndHours(dayEnd)) return isoDate(now);
    return isoDate(new Date(now.getFullYear(), now.getMonth(), now.getDate() - 1));
  }

  // clock.day_hours: a clock time as hours within the day, 00:30 is 24.5 when
  // the day ends later.
  function dayHours(time, dayEnd) {
    var hours = Number(time.slice(0, 2)) + Number(time.slice(3, 5)) / 60;
    return hours < dayEndHours(dayEnd) ? hours + 24 : hours;
  }

  // ui.day_is_early for today: a good part of it may still be to come.
  function isEarly(now, dayEnd) { return dayHours(timeOf(now), dayEnd) < EARLY_UNTIL; }

  // mealtimes.in_order: by the time eaten, the ones without a time last.
  function inOrder(entries, dayEnd) {
    var timed = entries.filter(function (e) { return e.eaten_at; });
    return timed.map(function (e, i) { return [dayHours(e.eaten_at, dayEnd), i, e]; })
      .sort(function (a, b) { return a[0] - b[0] || a[1] - b[1]; })
      .map(function (t) { return t[2]; })
      .concat(entries.filter(function (e) { return !e.eaten_at; }));
  }

  // db._clock: "HH:MM".
  function timeOf(now) {
    return pad(now.getHours()) + ':' + pad(now.getMinutes());
  }

  // --- foodsearch.py ----------------------------------------------------------
  function normalize(text) {
    return String(text || '').normalize('NFKD').replace(/[\u0300-\u036f]/g, '')
      .toLowerCase().replace(/\u00df/g, 'ss');
  }

  // foodsearch.rank: [best matches, number of matches]. Every word typed must
  // be in the name; names that start with it first, then names with a word
  // that starts with it, then the rest; within each, a higher boost first.
  function rank(foods, term, limit, boost) {
    var words = normalize(term).split(/\s+/).filter(Boolean);
    if (!words.length) return [limit == null ? foods : foods.slice(0, limit), foods.length];
    var text = words.join(' ');
    boost = boost || {};
    var scored = [];
    foods.forEach(function (food, position) {
      var name = normalize(food.name);
      for (var i = 0; i < words.length; i++) if (name.indexOf(words[i]) < 0) return;
      var group = 2;
      if (name.indexOf(text) === 0) group = 0;
      else if (name.replace(/\(/g, ' ').split(/\s+/).some(function (part) {
        return part.indexOf(words[0]) === 0;
      })) group = 1;
      scored.push([group, -(boost[food.id] || 0), position, food]);
    });
    scored.sort(function (a, b) { return a[0] - b[0] || a[1] - b[1] || a[2] - b[2]; });
    var matches = scored.map(function (s) { return s[3]; });
    return [limit == null ? matches : matches.slice(0, limit), matches.length];
  }

  // --- formatting (ui.fmt) ----------------------------------------------------
  function fmt(value, unit) {
    value = Number(value) || 0;
    if (unit === 'kcal' || value >= 100) {
      return fixed(value, 0).replace(/\B(?=(\d{3})+(?!\d))/g, ',');
    }
    return fixed(value, 1).replace(/0+$/, '').replace(/\.$/, '');
  }

  return {
    gramsOf: gramsOf, portionsOf: portionsOf, step: step, times: times,
    dayEndHours: dayEndHours, dayOf: dayOf, timeOf: timeOf, isoDate: isoDate,
    dayHours: dayHours, isEarly: isEarly, inOrder: inOrder,
    normalize: normalize, rank: rank, fmt: fmt, round: round
  };
});
