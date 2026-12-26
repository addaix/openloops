/* The Pile app: the owner's captures, oldest first, and the taps that change them.
 *
 * What it reads, all on its own origin: the board's `board/pile.json` (the list as the Mac
 * last published it), and the board's store, `board-store/outbox` (every tap, this board's
 * and the phone board's) and `board-store/receipts` (what the Mac did with each), and
 * `board-store/meta` (when the Mac last checked). What it writes: one pile event per tap
 * into the outbox, built by the board's own script (`olPileKit`, openloops.board.pile_kit),
 * which the Mac's receiver plans as any other (ADR-023). Nothing here decides an item's
 * state: the kit does, so this page, the board's count and any other page agree.
 *
 * A tap is not on GitHub until the Mac has run it, a few minutes later: every change that
 * waits says so, on its card, with a mark that explains itself.
 */
(function () {
  'use strict';
  var PK = olPileKit;
  var CFG = JSON.parse(document.getElementById('pile-config').textContent);
  var BASE = new URL(CFG.api || '../', location.href);
  var POLL = (CFG.poll || 20) * 1000, STALE_MIN = CFG.receiver_stale_minutes || 15;
  var CHEVRON = '<svg class="i" viewBox="0 0 24 24" aria-hidden="true"><path d="m9 18 6-6-6-6"/></svg>';
  var ICON = { /* a small mark per state; the words are always beside it, in its name */
    waits: '<svg class="i" viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/></svg>',
    done: '<svg class="i" viewBox="0 0 24 24" aria-hidden="true"><path d="m5 12 5 5L20 7"/></svg>',
    failed: '<svg class="i" viewBox="0 0 24 24" aria-hidden="true"><path d="M12 3 2 21h20L12 3z"/><path d="M12 10v4M12 17.5v.5"/></svg>',
    back: '<svg class="i" viewBox="0 0 24 24" aria-hidden="true"><path d="m15 18-6-6 6-6"/></svg>',
    copy: '<svg class="i" viewBox="0 0 24 24" aria-hidden="true"><rect x="9" y="9" width="12" height="12" rx="2"/><path d="M5 15H4a1 1 0 0 1-1-1V4a1 1 0 0 1 1-1h10a1 1 0 0 1 1 1v1"/></svg>',
    out: '<svg class="i" viewBox="0 0 24 24" aria-hidden="true"><path d="M14 4h6v6M20 4l-9 9"/><path d="M18 14v5a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1V7a1 1 0 0 1 1-1h5"/></svg>'
  };

  function $(id) { return document.getElementById(id); }
  function el(tag, attrs, kids) {
    var e = document.createElement(tag);
    Object.keys(attrs || {}).forEach(function (k) {
      if (k === 'text') e.textContent = attrs[k];
      else if (k === 'html') e.innerHTML = attrs[k]; /* only this file's own icons, never data */
      else if (k === 'on') Object.keys(attrs.on).forEach(function (ev) { e.addEventListener(ev, attrs.on[ev]); });
      else if (attrs[k] !== null && attrs[k] !== undefined && attrs[k] !== false) e.setAttribute(k, attrs[k]);
    });
    (kids || []).forEach(function (kid) { if (kid) e.appendChild(typeof kid === 'string' ? document.createTextNode(kid) : kid); });
    return e;
  }
  function press(b) { b.setAttribute('data-pressed', ''); setTimeout(function () { b.removeAttribute('data-pressed'); }, 160); }
  function two(n) { return (n < 10 ? '0' : '') + n; }
  function clock(t) {
    var d = new Date(t);
    if (isNaN(d)) return '';
    var hm = two(d.getHours()) + ':' + two(d.getMinutes());
    return d.toDateString() === new Date().toDateString() ? hm : d.toLocaleDateString(undefined, { month: 'short', day: 'numeric' }) + ' ' + hm;
  }
  function since(t) {
    var d = new Date(t);
    if (isNaN(d)) return '';
    var m = Math.max(0, Math.round((Date.now() - d) / 60000));
    return m < 1 ? 'just now' : m < 60 ? m + ' min ago' : m < 1440 ? Math.round(m / 60) + ' h ago' : Math.round(m / 1440) + ' d ago';
  }
  function copyText(text) {
    function old() {
      var box = el('textarea', { readonly: '', 'aria-hidden': 'true', style: 'position:fixed;top:0;left:0;opacity:0' });
      box.value = text; document.body.appendChild(box); box.select();
      var ok = false;
      try { ok = document.execCommand('copy'); } catch (e) { ok = false; }
      box.remove();
      return ok;
    }
    if (navigator.clipboard && navigator.clipboard.writeText) return navigator.clipboard.writeText(text).then(function () { return true; }, old);
    return Promise.resolve(old());
  }
  function around() { /* the window around this frame when it is this site's own (the app's shell), else this one */
    try { if (window.top !== window && window.top.location.origin === location.origin) return window.top; } catch (e) { /* another origin */ }
    return window;
  }

  /* ---------- where the owner came from, and where they are ---------- */
  var Q = new URLSearchParams(location.search);
  function backTo() { /* `?back=<a path on this site>&from=<its name>`: a link back, never to another site */
    var b = Q.get('back') || '';
    if (!/^\/(?!\/)[^\\\s]*$/.test(b)) return null;
    var name = (Q.get('from') || '').replace(/[\u0000-\u001f]/g, '').slice(0, 40).trim();
    return { href: b, name: name || 'Back' };
  }
  function tellAround() { /* the shell keeps the address bar in step with what is shown */
    try { if (window.parent !== window) window.parent.postMessage({ type: 'place', hash: location.hash }, location.origin); } catch (e) { /* no parent of ours */ }
  }
  function setPlace() { /* the address says what is searched for, else which card is open */
    var q = ''; try { q = encodeURIComponent(PL.q.trim()); } catch (e) { /* half of an emoji: the search holds, the address does not say it */ }
    setHash(q ? 'q=' + q : Object.keys(PL.open)[0] || '');
  }
  function setHash(h) {
    var url = location.pathname + location.search + (h ? '#' + h : '');
    try { history.replaceState(history.state, '', url); } catch (e) { return; }
    tellAround();
  }

  /* ---------- the board: read ---------- */
  function store(key, dflt) { try { var v = JSON.parse(localStorage.getItem('openloops:pile:' + key)); return v === null ? dflt : v; } catch (e) { return dflt; } }
  function keep(key, v) { try { localStorage.setItem('openloops:pile:' + key, JSON.stringify(v)); } catch (e) { /* no storage: still sent while open */ } }
  function random() {
    try { return crypto.randomUUID().replace(/-/g, ''); } catch (e) { /* not a secure context */ }
    try { return Array.from(crypto.getRandomValues(new Uint8Array(16)), function (b) { return (b < 16 ? '0' : '') + b.toString(16); }).join(''); } catch (e) { /* no crypto */ }
    return Math.random().toString(36).slice(2) + Date.now().toString(36);
  }
  var DEVICE = store('device', null) || (function () { var d = random().slice(0, 8); keep('device', d); return d; })();
  var MINE = store('pending', {}); /* id -> {body, stuck}: taps the store has not yet confirmed */
  var PL = { state: 'loading', error: '', code: '', items: [], held: 0, on: false, repo: '', listAt: null, checked: null, heard: null,
    evs: {}, receipts: {}, etag: {}, open: {}, mode: {}, why: {}, drafts: { capture: store('capture', '') }, sel: new Set(), selecting: false, selDrop: false, removedOpen: false, landOn: 0, asked: 0, lost: 0, told: false, flash: '', q: '', fresh: {} };

  function fail(r) {
    var out = r.status === 401 || r.status === 403;
    var e = new Error(out ? 'you are signed out' : r.status ? 'the board said ' + r.status : 'no connection');
    e.code = out ? 'signed-out' : r.status ? 'refused' : 'offline';
    throw e;
  }
  function get(path, etag) {
    return fetch(new URL(path, BASE), { credentials: 'same-origin', cache: 'no-store', headers: etag ? { 'If-None-Match': etag } : {} }).then(function (r) {
      if (r.status === 304) return null;
      if (!r.ok) fail(r);
      return r.json().then(function (j) { return { json: j, etag: r.headers.get('ETag'), at: Date.parse(r.headers.get('Last-Modified') || '') || null }; });
    }, function () { fail({ status: 0 }); });
  }
  function listing(name) { /* a collection of the board's store, by id; unchanged since the last read: null */
    return get('board-store/' + name, PL.etag[name]).then(function (got) {
      if (!got) return null;
      PL.etag[name] = got.etag;
      var by = {};
      ((got.json && got.json.docs) || []).forEach(function (d) { if (d && d.id && d.data) by[d.id] = d.data; });
      return by;
    });
  }
  function read() {
    return Promise.all([get('board/pile.json'), listing('outbox'), listing('receipts'), listing('meta').catch(function () { return null; })]).then(function (got) {
      var p = PK.pileData(got[0] && got[0].json);
      PL.items = p.items; PL.held = p.held; PL.on = p.on; PL.listAt = got[0] && got[0].at;
      PL.repo = got[0] && got[0].json && typeof got[0].json.repo === 'string' && /^[\w.-]+\/[\w.-]+$/.test(got[0].json.repo) ? got[0].json.repo : '';
      if (got[1]) { PL.evs = {}; Object.keys(got[1]).forEach(function (id) { var e = got[1][id]; if (String(e.task_id || '').indexOf('pile:') === 0) PL.evs[id] = e; }); }
      if (got[2]) PL.receipts = got[2];
      if (got[3] && got[3].receiver && got[3].receiver.at) PL.heard = got[3].receiver.at;
      Object.keys(MINE).forEach(function (id) { if (PL.evs[id]) delete MINE[id]; });
      keep('pending', MINE);
      PL.state = 'ok'; PL.error = ''; PL.code = ''; PL.checked = new Date();
      flush();
    }, function (err) { PL.state = 'failed'; PL.error = err.message; PL.code = err.code || ''; }).then(paint);
  }
  function events() { /* every Pile event the board knows of, this device's unconfirmed taps marked as the kit expects */
    var all = Object.keys(PL.evs).map(function (id) { return PL.evs[id]; });
    Object.keys(MINE).forEach(function (id) {
      if (PL.evs[id]) return;
      var m = MINE[id], e = Object.assign({}, m.body);
      if (m.stuck) e._stuck = m.stuck; else e._local = true;
      all.push(e);
    });
    return all;
  }
  function rows() { return PK.pileRows(PL.items, Date.now(), events(), PL.receipts, { oldestFirst: true }); }
  function item(n) { return PL.items.filter(function (x) { return x.number === n; })[0] || {}; }
  function issueUrl(n) { return PL.repo ? 'https://github.com/' + PL.repo + '/issues/' + n : ''; }

  /* ---------- the board: write ---------- */
  var sending = {};
  function flush() { /* send what the store has not confirmed; an identical retry is accepted, never doubled */
    Object.keys(MINE).forEach(function (id) {
      var m = MINE[id];
      if (m.stuck || sending[id]) return;
      sending[id] = true;
      fetch(new URL('board-store/outbox/' + encodeURIComponent(id), BASE), { method: 'PUT', credentials: 'same-origin', cache: 'no-store', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(m.body) }).then(function (r) {
        if (r.ok) { PL.evs[id] = m.body; delete MINE[id]; return; }
        if (r.status === 401 || r.status === 403) { PL.state = 'failed'; PL.error = 'you are signed out'; PL.code = 'signed-out'; return; }
        if (r.status >= 400 && r.status < 500) m.stuck = 'the board refused it (' + r.status + ')';
      }, function () { /* offline: sent again at the next read */ }).then(function () { delete sending[id]; keep('pending', MINE); paint(); });
    });
  }
  function write(task, action, extra) {
    var at = new Date().toISOString(), id = PK.eventIdOf(at, DEVICE, random());
    var body = PK.pileEvent(task, action, extra || {}, { id: id, at: at, device: DEVICE, schema: CFG.schema });
    MINE[id] = { body: body };
    keep('pending', MINE);
    PL.flash = '';
    paint(); /* the tap shows at once, as "on this phone"; the store's answer follows */
    flush();
    return body;
  }

  /* ---------- where a tap stands: on this phone, waiting for the Mac, done on GitHub ---------- */
  function heardLine() { /* when the Mac last looked at the board, and whether that is too long ago */
    if (!PL.heard) return { down: true, text: 'The Mac has not checked the board yet' };
    var m = Math.round((Date.now() - new Date(PL.heard)) / 60000);
    return { down: m > STALE_MIN, text: 'The Mac last checked the board ' + since(PL.heard) };
  }
  function standing(ev) { /* one tap's state, from the kit, with what a person needs to read it */
    var s = PK.pileStatus(ev, PL.receipts), r = PL.receipts[ev.id] || {};
    var url = r.result && typeof r.result.url === 'string' && /^https:\/\/github\.com\//.test(r.result.url) ? r.result.url : '';
    var kind = s.st === 'done' || s.st === 'already' ? 'done' : s.st === 'failed' || s.st === 'cancelled' ? 'failed' : 'waits';
    return { st: s.st, kind: kind, why: s.why || '', at: ev.createdAt, doneAt: s.at || r.at || '', url: url };
  }
  var VERB = { pile_edit: ['Edit requested', 'Edited'], pile_drop: ['Drop requested', 'Dropped'], pile_delete: ['Delete requested', 'Deleted'], pile_capture: ['Capture requested', 'Captured'] };
  function markName(action, s) {
    var v = VERB[action] || ['Change requested', 'Done'];
    return s.kind === 'done' ? v[1] + ' on GitHub' : s.kind === 'failed' ? v[0] + ', not done' + (s.why ? ': ' + s.why : '') : v[0] + ': waiting for the Mac';
  }
  function explain(action, s, n) { /* the words behind a mark, opened by tapping it */
    var v = VERB[action] || ['Change requested', 'Done'], lines = [], link = '';
    if (s.kind === 'done') {
      lines.push(v[1] + ' on GitHub' + (s.doneAt ? ' at ' + clock(s.doneAt) : '') + '.');
      link = s.url || (n ? issueUrl(n) : '');
    } else if (s.kind === 'failed') {
      lines.push(v[0] + (s.at ? ' at ' + clock(s.at) : '') + ', but the Mac did not do it' + (s.why ? ': ' + s.why : '') + '.');
      lines.push('Nothing changed on GitHub. Try again, or ask a session to look at the pile.');
    } else {
      lines.push(v[0] + (s.at ? ' at ' + clock(s.at) : '') + '. ' + (s.st === 'local' ? 'It is still on this device, and is sent when the board answers.' : s.st === 'working' ? 'The Mac is carrying it out now.' : 'It is saved on the board.'));
      lines.push('The Mac picks up taps every few minutes and then changes the issue on GitHub; until then GitHub still shows it as it was.');
      if (action === 'pile_edit') lines.push('Edit it again once this one is on GitHub.');
      var h = heardLine();
      lines.push(h.text + (h.down ? ': it may be asleep, and taps wait until it is back.' : '.'));
      link = n ? issueUrl(n) : '';
    }
    return { lines: lines, link: link };
  }
  function mark(action, s, key, n) { /* a small icon that says where a tap stands; a tap on it says more */
    var name = markName(action, s), open = !!PL.why[key];
    return el('button', { type: 'button', class: 'pl-mark ' + s.kind, 'aria-label': name, title: name, 'aria-expanded': String(open), html: ICON[s.kind],
      on: { click: function (ev) { ev.stopPropagation(); PL.why[key] = !open; paint(); } } });
  }
  function why(action, s, key, n) { /* the explanation, under the card's first line, while its mark is open */
    if (!PL.why[key]) return null;
    var x = explain(action, s, n);
    return el('div', { class: 'pl-whynote ' + s.kind, role: 'note' }, x.lines.map(function (t) { return el('p', { text: t }); }).concat(
      x.link ? [el('a', { href: x.link, target: '_blank', rel: 'noopener', text: s.kind === 'done' && s.url ? 'See it on GitHub' : 'Open the issue on GitHub' })] : []));
  }
  function lastEdit(n) { /* the newest edit of item n that was not taken back, with where it stands */
    var evs = events(), undone = {};
    evs.forEach(function (e) { if (e.action === 'undo' && e.undoes) undone[e.undoes] = true; });
    var mine = evs.filter(function (e) { return e.action === 'pile_edit' && e.task_id === 'pile:' + n && !undone[e.id]; })
      .sort(function (a, b) { return String(a.createdAt).localeCompare(String(b.createdAt)); });
    return mine.length ? mine[mine.length - 1] : null;
  }

  /* ---------- the page ---------- */
  /* Words typed and not sent. A capture outlives the page; an edit does not, as the item can have other words by the time
     one is back, and a reason does not, as it would wait for other items. */
  function jot(key, words) { if (PL.lost) PL.landOn = 0; if (words === undefined) delete PL.drafts[key]; else PL.drafts[key] = words; if (key === 'capture') keep(key, words || ''); }
  function draft(key, initial) {
    var box = el('textarea', { id: 'pl-' + key, rows: '2', 'aria-label': key === 'capture' ? 'Add to your pile' : key.indexOf('edit') === 0 ? 'The words' : 'Why drop it', placeholder: key === 'capture' ? 'Add to your pile' : key.indexOf('drop') === 0 ? 'Or say why' : '' });
    box.value = PL.drafts[key] !== undefined ? PL.drafts[key] : (initial || '');
    box.addEventListener('input', function () { jot(key, box.value); });
    box.addEventListener('blur', function () { setTimeout(function () { if (!typing()) paint(); }, 0); });
    return box;
  }
  function typing() { var a = document.activeElement; return !!(a && a.tagName === 'TEXTAREA' && $('pile').contains(a)); }
  function say(text) { PL.flash = text; var s = $('pl-said'); if (s) s.textContent = text; } /* a prompt or a failure only */
  function undoAll(evs, what) { /* one Undo for one tap, whatever it took off the list */
    if (!window.UndoToast || !evs.length) return;
    window.UndoToast.offerUndo({ message: what, context: 'move-to-trash', undo: function () {
      evs.forEach(function (ev) { write(ev.task_id, 'undo', { undoes: ev.id, undoes_action: ev.action }); });
    } });
  }
  function remove(numbers, action, extra, rs) { /* a drop or a delete of one item or several: one event each, one batch, one Undo */
    var batch = numbers.length > 1 ? 'b-' + random().slice(0, 10) : '';
    var evs = numbers.map(function (n) {
      var r = rs.filter(function (x) { return x.number === n; })[0] || {};
      return write('pile:' + n, action, Object.assign({ words: r.words || '' }, extra || {}, batch ? { batch: batch } : {}));
    });
    var k = numbers.length === 1 ? '#' + numbers[0] : numbers.length + ' items';
    undoAll(evs, (action === 'pile_drop' ? 'Dropped ' : 'Deleted ') + k);
  }
  function reasons(onReason, key, label) { /* the drop's reason: three ready ones, or the owner's own words */
    var wrap = el('div', { class: 'pl-form' });
    var row = el('div', { class: 'pl-why', role: 'group', 'aria-label': label }, [el('span', { class: 'pl-lead', text: 'Drop because:' })]);
    PK.PILE_DROPS.forEach(function (reason) {
      row.appendChild(el('button', { type: 'button', class: 'btn', text: reason, on: { click: function () { press(this); onReason(reason); } } }));
    });
    wrap.appendChild(row);
    var box = draft(key);
    wrap.appendChild(el('div', { class: 'pl-line' }, [box, el('button', { type: 'button', class: 'btn', text: 'Drop', on: { click: function () {
      var reason = box.value.trim();
      if (!reason) { say('Say why, or pick a reason.'); box.focus(); return; }
      press(this); jot(key); onReason(reason);
    } } })]));
    return wrap;
  }
  function settled() { /* a tap elsewhere ends what the address asked for, and drops a number that is not here from it */
    if (PL.lost) delete PL.open[PL.lost];
    PL.asked = PL.lost = PL.landOn = 0;
  }
  function openCard(n, open) {
    settled();
    if (open) PL.open[n] = true; else { delete PL.open[n]; delete PL.mode[n]; }
    setPlace();
  }
  /* ---------- the search: words and numbers, in any order, accents and case folded ---------- */
  function found(rs, words) {
    var link = 'https://github.com/' + PL.repo + '/issues/'; /* an item's link, pasted, is its number */
    var tokens = PK.fold(PL.repo ? PL.q.split(link).join('#') : PL.q).split(/\s+/).filter(Boolean);
    return rs.filter(function (r) { var h = PK.fold(words(r)); return tokens.every(function (t) { return h.indexOf(t) >= 0; }); });
  }
  /* What was added or edited since the search began stays in sight with it: words that vanish when they are sent look lost. */
  function shown(rs, hits, id) { return rs.filter(function (r) { return hits.indexOf(r) >= 0 || PL.fresh[id(r)]; }); }
  function search(q) { settled(); PL.q = q; PL.fresh = {}; if (FIND.box.value !== q) FIND.box.value = q; setPlace(); paint(); }
  /* One field for the life of the page: a repaint draws the list around it, so the caret, the phone's keyboard and a word
     being composed stay. */
  var FIND = (function () {
    var box = el('input', { type: 'search', id: 'pl-q', 'aria-label': 'Search the pile', placeholder: 'Search the pile', enterkeyhint: 'search', maxlength: '200', autocomplete: 'off', autocapitalize: 'off', spellcheck: 'false', on: {
      input: function () { search(box.value); },
      keydown: function (e) { if (e.isComposing) return; if (e.key === 'Enter') { e.preventDefault(); box.blur(); } else if (e.key === 'Escape' && box.value) { e.preventDefault(); search(''); } }
    } });
    var said = el('span', { role: 'status' }), clear = el('button', { type: 'button', class: 'pl-clear', text: 'Clear', on: { click: function (e) { search(''); if (!e.detail) box.focus(); /* from the keyboard: the button is gone */ } } });
    var all = el('button', { type: 'button', class: 'btn', title: 'Copies every item shown, to paste into one session' });
    var line = el('div', { class: 'pl-found' }, [said, clear]);
    return { box: box, said: said, line: line, all: all, row: el('div', { class: 'pl-find' }, [el('div', { class: 'pl-findrow' }, [box, all]), line]) };
  })();
  function drawFind(every, rs, hits) { /* the field, "Copy all (4)" for what is shown, and what the search found: *hits*, new captures with the rest */
    var on = !!PL.q.trim(), n = rs.length, all = every.length + (every.captures || []).length;
    FIND.line.hidden = !on;
    var said = !on || !PL.checked ? '' : hits ? hits + ' of ' + all + ' match' : 'Nothing on the pile matches \u201c' + PL.q.trim() + '\u201d'; /* before the first read, nothing is known */
    if (FIND.said.textContent !== said) FIND.said.textContent = said; /* a status line speaks when it changes */
    FIND.all.hidden = PL.selecting || n < 2;
    FIND.all.label = 'Copy all (' + n + ')';
    if (!FIND.all.dataset.was) FIND.all.textContent = FIND.all.label;
    FIND.all.onclick = function () { copyFor(FIND.all, rs); };
  }
  function card(r, rs) {
    var n = r.number, task = 'pile:' + n, open = !!PL.open[n] && !PL.selecting, mode = PL.mode[n] || '', x = item(n), picked = PL.sel.has(n);
    var meta = ['#' + n].concat(r.meta.filter(function (m) { return !/^edit(ed| )/.test(m); }), x.hint ? ['hint: ' + x.hint] : [])
      .map(function (m) { return String(m).replace(/ /g, '\u00a0'); }); /* a line breaks only between the parts */
    var text = el('span', { class: 'pl-text' }, [el('span', { class: 'pl-first', text: r.first || '(no words)' }), open && r.rest ? el('span', { class: 'pl-rest', text: r.rest }) : null, el('span', { class: 'row-meta', text: meta.join(' · ') })]);
    var head = PL.selecting
      ? el('button', { type: 'button', class: 'pl-head', role: 'checkbox', 'aria-checked': String(picked), on: { click: function () { if (picked) PL.sel.delete(n); else PL.sel.add(n); paint(); } } }, [el('span', { class: 'pl-tick', 'aria-hidden': 'true' }), text])
      : el('button', { type: 'button', class: 'pl-head', 'aria-expanded': String(open), on: { click: function () { openCard(n, !open); paint(); } } }, [el('span', { class: 'turn', html: CHEVRON }), text]);
    var ed = lastEdit(n), es = ed ? standing(ed) : null, key = 'edit:' + (ed ? ed.id : '');
    var showMark = es && (es.kind !== 'done' || Date.now() - new Date(es.doneAt || 0) < 36e5); /* a done edit is marked for an hour, then it is just the words */
    var top = el('div', { class: 'pl-top' }, [head, showMark ? mark('pile_edit', es, key, n) : null, open || PL.selecting ? null : copyIcon(r)]);
    var c = el('article', { class: 'pl-card' + (open ? ' open' : '') + (picked ? ' picked' : ''), id: 'pile-' + n }, [top, showMark ? why('pile_edit', es, key, n) : null]);
    if (!open) return c;
    var acts = el('div', { class: 'pl-acts' });
    var close = function () { openCard(n, false); };
    if (mode === 'edit') {
      var box = draft('edit-' + n, r.words);
      c.appendChild(el('div', { class: 'pl-form' }, [box]));
      if (r.retry) acts.appendChild(el('button', { type: 'button', class: 'btn', text: 'Copy my unsaved words', on: { click: function () { press(this); copyText(r.retry); } } }));
      acts.appendChild(el('button', { type: 'button', class: 'btn solid', text: 'Save', on: { click: function () {
        var words = box.value.trim();
        if (!words) { say('The words cannot be empty: delete it instead.'); return; }
        press(this); jot('edit-' + n); delete PL.mode[n];
        var e = write(task, 'pile_edit', Object.assign({ text: words }, r.base ? { base_key: r.base } : {}));
        PL.fresh[n] = true; PL.why['edit:' + e.id] = true; /* say at once what happens next, on the card */
        paint();
      } } }));
      acts.appendChild(el('button', { type: 'button', class: 'btn', text: 'Cancel', on: { click: function () { jot('edit-' + n); delete PL.mode[n]; paint(); } } }));
    } else if (mode === 'drop') {
      c.appendChild(reasons(function (reason) { close(); remove([n], 'pile_drop', { reason: reason }, rs); }, 'drop-' + n, 'Why drop #' + n));
      acts.appendChild(el('button', { type: 'button', class: 'btn', text: 'Cancel', on: { click: function () { delete PL.mode[n]; paint(); } } }));
    } else {
      acts.appendChild(el('button', { type: 'button', class: 'btn', text: 'Edit', 'aria-describedby': r.editing ? 'pl-said' : null, on: { click: function () {
        if (r.editing) { PL.why[key] = true; say('Your last edit waits for the Mac: edit again once it is on GitHub.'); paint(); return; } /* one edit at a time, so none is made over words GitHub has not seen */
        PL.mode[n] = 'edit'; paint(); var b = $('pl-edit-' + n); if (b) b.focus(); } } }));
      acts.appendChild(el('button', { type: 'button', class: 'btn', text: 'Drop…', title: 'It needs no action: say why', on: { click: function () { PL.mode[n] = 'drop'; paint(); } } }));
      acts.appendChild(el('button', { type: 'button', class: 'btn', text: 'Copy for a session', title: 'To route it (a reminder, an idea, an issue): paste it into a session', on: { click: function () { copyFor(this, [r]); } } }));
      if (issueUrl(n)) acts.appendChild(el('a', { class: 'btn', href: issueUrl(n), target: '_blank', rel: 'noopener', title: 'Where this item is kept: its issue on GitHub' }, ['On GitHub', el('span', { html: ICON.out })]));
      acts.appendChild(el('button', { type: 'button', class: 'btn pl-del', text: 'Delete', on: { click: function () { press(this); close(); remove([n], 'pile_delete', {}, rs); } } }));
    }
    c.appendChild(acts);
    return c;
  }
  function copyFor(btn, picked) {
    var was = btn.dataset.was || btn.textContent; /* a second tap in these two seconds finds "Copied" there */
    btn.dataset.was = was;
    btn.style.minWidth = btn.offsetWidth + 'px'; /* "Copied" is shorter: what stands beside it stays put */
    press(btn);
    copyText(textOf(picked)).then(function (ok) { btn.textContent = ok ? 'Copied' : 'Could not copy'; clearTimeout(btn.back); btn.back = setTimeout(function () { btn.textContent = btn.label || was; btn.style.minWidth = ''; delete btn.dataset.was; if (btn === FIND.all) paint(); }, 2000); });
  }
  function copyOf(r) { /* pile.json's text for a session, with the words the card shows when an edit is newer */
    var was = item(r.number).words;
    if (!r.copy || !was || r.words === was) return r.copy || r.words;
    return r.copy.indexOf(was) < 0 ? r.words : r.copy.replace(was, function () { return r.words; });
  }
  function textOf(picked) { return picked.map(copyOf).join('\n—\n\n'); }
  function copyIcon(r) { /* a closed card's Copy, in one tap: what "Copy for a session" copies once it is open */
    var name = 'Copy #' + r.number + ' for a session', b = el('button', { type: 'button', class: 'pl-mark pl-copy', 'aria-label': name, title: name, html: ICON.copy, on: { click: function () {
      press(b);
      copyText(textOf([r])).then(function (ok) {
        if (ok) say(''); else say('Could not copy #' + r.number + ': open it and select the words.');
        b.innerHTML = ok ? ICON.done : ICON.failed; b.classList.toggle('done', ok); b.classList.toggle('failed', !ok); /* said where the finger is, too */
        b.setAttribute('aria-label', (ok ? 'Copied #' : 'Could not copy #') + r.number);
        clearTimeout(b.back); b.back = setTimeout(function () { b.innerHTML = ICON.copy; b.classList.remove('done', 'failed'); b.setAttribute('aria-label', name); }, ok ? 2000 : 5000);
      });
    } } });
    return b;
  }
  var NAMED = 6; /* hidden picks named one by one: more would push the list off a small screen */
  function selBar(every, rs) { /* while selecting: the selection's own bar, in place of the capture field */
    var k = PL.sel.size, picked = every.filter(function (r) { return PL.sel.has(r.number); });
    /* What the search hides stays picked, and is acted on: it is named, and the actions carry the whole count (#339). */
    var hidden = picked.filter(function (r) { return rs.indexOf(r) < 0; });
    var count = hidden.length ? ' ' + k : '';
    var aside = hidden.length ? el('p', { class: 'pl-hidden', role: 'status', text: 'Hidden by the search: ' + hidden.slice(0, NAMED).map(function (r) { return '#' + r.number; }).join(', ') + (hidden.length > NAMED ? ' and ' + (hidden.length - NAMED) + ' more' : '') }) : null;
    var allShown = rs.length > 0 && rs.every(function (r) { return PL.sel.has(r.number); }); /* All and None act on what is shown */
    var end = function () { PL.selecting = false; PL.selDrop = false; PL.sel.clear(); jot('drop-sel'); paint(); };
    var bar = el('div', { class: 'pl-selbar', role: 'toolbar', 'aria-label': 'What is selected' });
    if (PL.selDrop) {
      bar.appendChild(el('div', { class: 'pl-selrow' }, [el('strong', { class: 'pl-k', text: 'Drop ' + k + (k === 1 ? ' item' : ' items') }), el('button', { type: 'button', class: 'btn', text: 'Back', on: { click: function () { PL.selDrop = false; paint(); } } })]));
      if (aside) bar.appendChild(aside);
      bar.appendChild(reasons(function (reason) { var ns = picked.map(function (r) { return r.number; }); end(); remove(ns, 'pile_drop', { reason: reason }, every); }, 'drop-sel', 'Why drop them'));
      return bar;
    }
    var need = function (fn) { return function () { if (!PL.sel.size) { say('Tick items first.'); return; } fn.call(this); }; };
    bar.appendChild(el('div', { class: 'pl-selrow' }, [
      el('strong', { class: 'pl-k', text: k + ' selected' }),
      el('button', { type: 'button', class: 'btn', text: allShown ? 'None' : 'All', on: { click: function () { rs.forEach(function (r) { if (allShown) PL.sel.delete(r.number); else PL.sel.add(r.number); }); paint(); } } }),
      el('button', { type: 'button', class: 'btn', text: 'Cancel', on: { click: end } })]));
    if (aside) bar.appendChild(aside);
    bar.appendChild(el('div', { class: 'pl-selrow' }, [
      el('button', { type: 'button', class: 'btn', text: 'Drop' + count + '…', on: { click: need(function () { PL.selDrop = true; paint(); }) } }),
      el('button', { type: 'button', class: 'btn', text: 'Copy' + count, on: { click: need(function () { copyFor(this, picked); }) } }),
      el('button', { type: 'button', class: 'btn pl-del', text: 'Delete' + count, on: { click: need(function () { var ns = picked.map(function (r) { return r.number; }); end(); remove(ns, 'pile_delete', {}, every); }) } })]));
    return bar;
  }
  function waiting() { /* how many taps the Mac has not done yet, for the line under the field */
    return events().filter(function (e) { return e.action !== 'undo' && standing(e).kind === 'waits'; }).length;
  }
  function draw() {
    var into = document.createDocumentFragment();
    var t = $('top'); if (t) document.body.style.setProperty('--top-h', t.offsetHeight + 'px');
    var every = rows(), hits = found(every, function (r) { return '#' + r.number + ' ' + (r.words || r.first || ''); }), rs = shown(every, hits, function (r) { return r.number; });
    var newHits = found(every.captures || [], function (c) { return c.first; }), oldest = every.length ? item(every[0].number).created : '';
    var open = {}; every.forEach(function (r) { open[r.number] = true; });
    PL.sel.forEach(function (n) { if (!open[n]) PL.sel.delete(n); });
    if (PL.selecting && !every.length) { PL.selecting = false; PL.selDrop = false; }
    document.title = PL.state === 'ok' ? 'Pile (' + every.length + ')' : 'Pile';
    var pick = every.length > 1 && !PL.selecting ? el('button', { type: 'button', class: 'pl-select', text: 'Select', on: { click: function () { press(this); settled(); PL.selecting = true; PL.open = {}; PL.mode = {}; setPlace(); paint(); } } }) : null;
    var barEnd = $('top-end'); barEnd.textContent = '';
    if (back && pick) { barEnd.appendChild(pick); pick = null; } /* with a bar, Select sits at its end: one row of controls fewer above the list */
    into.appendChild(el('div', { class: 'ap-head' }, [
      el('h1', { text: 'Pile' }),
      el('span', { class: 'count', text: PL.state === 'ok' || every.length ? every.length + ' open' + (oldest ? ' · oldest ' + since(oldest).replace(' ago', '') : '') : '' }),
      pick ? el('span', { class: 'head-end' }, [pick]) : null]));
    if (PL.state === 'failed') {
      into.appendChild(el('div', { class: 'ap-warn', role: 'alert' }, [
        el('p', { text: 'Could not read the pile: ' + PL.error + '.' + (PL.checked ? ' Last read ' + clock(PL.checked) + '.' : '') }),
        PL.code === 'signed-out'
          ? el('button', { type: 'button', class: 'btn', text: 'Sign in', on: { click: function () { press(this); around().location.reload(); } } })
          : el('button', { type: 'button', class: 'btn', text: 'Try again', on: { click: function () { press(this); this.textContent = 'Reading…'; read(); } } })]));
    } else if (PL.state === 'loading') into.appendChild(el('p', { class: 'calm', 'aria-busy': 'true', text: 'Reading the pile…' }));
    if (PL.selecting) into.appendChild(selBar(every, rs));
    else {
      var cap = draft('capture');
      cap.setAttribute('rows', '1');
      into.appendChild(el('div', { class: 'pl-capture' }, [cap, el('button', { type: 'button', class: 'btn solid', text: 'Add', on: { click: function () {
        var words = cap.value.trim();
        if (!words) { say('Type what to add first.'); cap.focus(); return; }
        press(this); jot('capture'); cap.value = '';
        PL.fresh[write('pile:new', 'pile_capture', { text: words }).id] = true;
        paint();
      } } })]));
    }
    into.appendChild(el('p', { class: 'pl-said', id: 'pl-said', role: 'status', text: PL.flash || '' }));
    var k = PL.state === 'ok' ? waiting() : 0;
    if (k) { var h = heardLine(); into.appendChild(el('p', { class: 'pl-pending' + (h.down ? ' down' : ''), id: 'pl-pending' }, [el('span', { html: ICON.waits }), k + (k === 1 ? ' change waits' : ' changes wait') + ' for the Mac · ' + h.text.replace('The Mac last checked the board', 'last check').replace('The Mac has not checked the board yet', 'no check yet')])); }
    var searchable = every.length > 1 || !!PL.q;
    if (searchable) { drawFind(every, rs, hits.length + newHits.length); into.appendChild(el('i', { id: 'pl-here' })); }
    if (!PL.selecting) shown(every.captures || [], newHits, function (c) { return c.id; }).forEach(function (cp) {
      var ev = PL.evs[cp.id] || (MINE[cp.id] && MINE[cp.id].body), s = ev ? standing(ev) : null, key = 'cap:' + cp.id;
      into.appendChild(el('article', { class: 'pl-card new' }, [
        el('div', { class: 'pl-top' }, [el('p', { class: 'pl-first', text: cp.first }), s ? mark('pile_capture', s, key, 0) : null]),
        s ? why('pile_capture', s, key, 0) : null,
        el('p', { class: 'row-meta' + (cp.failed ? ' bad' : ''), text: 'new capture · ' + cp.status }),
        cp.canTakeBack ? el('div', { class: 'pl-acts' }, [el('button', { type: 'button', class: 'btn', text: 'Take back', on: { click: function () { press(this); write('pile:new', 'undo', { undoes: cp.id, undoes_action: 'pile_capture' }); } } })]) : null]));
    });
    rs.forEach(function (r) { into.appendChild(card(r, rs)); });
    if (PL.state === 'ok' && !every.length && !(every.captures || []).length) into.appendChild(el('p', { class: 'calm', text: PL.on ? 'Nothing on the pile.' : 'The board does not list the pile: run `ol board-refresh WORK --pile on` on the Mac.' }));
    if (PL.held) into.appendChild(el('p', { class: 'reg-note', text: PL.held + (PL.held === 1 ? ' item is' : ' items are') + ' not shown here because it looks like it holds a secret: see `ol pile` on the Mac.' }));
    var groups = PK.pileGroups(every.removed || []);
    if (groups.length && !PL.selecting) {
      var fold = el('details', { class: 'more pl-removed', open: PL.removedOpen ? '' : null }, [el('summary', {}, [el('span', { class: 'turn', html: CHEVRON }), 'Removed today (' + (every.removed || []).length + ')'])]);
      fold.addEventListener('toggle', function () { PL.removedOpen = fold.open; });
      groups.forEach(function (g) {
        var first = g.items[0], n = g.items.length, s = standing(first.ev), key = 'rm:' + first.ev.id;
        fold.appendChild(el('div', { class: 'pl-was' }, [
          el('span', { class: 'pl-was-text' }, [el('b', { text: n === 1 ? '#' + first.number + ' ' : n + ' items ' }), n === 1 ? first.first : g.items.map(function (x) { return '#' + x.number; }).join(', '),
            el('span', { class: 'row-meta', text: markName(first.action, s) })]),
          mark(first.action, s, key, n === 1 ? first.number : 0),
          el('button', { type: 'button', class: 'btn', text: 'Undo', on: { click: function () { press(this); g.items.forEach(function (x) { write('pile:' + x.number, 'undo', { undoes: x.ev.id, undoes_action: x.ev.action }); }); } } })]));
        var w = why(first.action, s, key, n === 1 ? first.number : 0);
        if (w) fold.appendChild(w);
      });
      into.appendChild(fold);
    }
    into.appendChild(el('p', { class: 'reg-note pl-route' }, [PL.listAt ? 'The list was written at ' + clock(PL.listAt) + '; a new capture by voice shows once the Mac writes it again. ' : '', 'What you said to “Add to My Pile”, oldest first. Each tap is carried out by the Mac within minutes; a mark on a card says what still waits. To route an item (a reminder, an idea, an issue in its repository): Copy for a session, and paste it there.',
      PL.repo ? el('span', {}, [' Kept as issues in ', el('a', { href: 'https://github.com/' + PL.repo + '/issues', target: '_blank', rel: 'noopener', text: PL.repo }), '.']) : null]));
    /* The address names an item that is not here. Only what the page knows is said: the list is as old as its file, and leaves out what looks like a secret. */
    var lost = PL.asked && PL.on && PL.checked && !open[PL.asked] ? PL.asked : 0, news = lost && !PL.told, note = null;
    if (lost) {
      var was = (every.removed || []).filter(function (x) { return x.number === lost; })[0];
      var said = was ? ' is no longer in this list: see \u201cRemoved today\u201d below.' : ' is not in this list' + (PL.listAt ? ', written at ' + clock(PL.listAt) : '') + '.' + (PL.held ? ' It may be held back, see below.' : '');
      note = el('p', { class: 'pl-lost', role: news ? 'status' : null }, ['#' + lost + said, issueUrl(lost) ? el('a', { href: issueUrl(lost), target: '_blank', rel: 'noopener', text: 'See it on GitHub' }) : null]);
      into.insertBefore(note, into.childNodes[1] || null);
    }
    put(into, searchable);
    PL.lost = lost;
    if (news) { PL.told = true; if (PL.landOn && note.scrollIntoView) note.scrollIntoView({ block: 'center' }); } /* once, and never for an item that was here and went */
    if (PL.landOn) { var t2 = $('pile-' + PL.landOn); if (t2 || (PL.checked && !lost)) PL.landOn = 0; /* not before the first read, nor while it is missing */ if (t2 && t2.scrollIntoView) t2.scrollIntoView({ block: 'center' }); }
  }
  function put(drawn, searchable) { /* what was drawn, around the search field: taken out of the page, it would lose the focus */
    var at = $('pile'), kids = Array.from(drawn.childNodes), i = kids.findIndex(function (k) { return k.id === 'pl-here'; });
    if (!searchable || FIND.row.parentNode !== at) { at.textContent = ''; at.appendChild(drawn); if (searchable) at.replaceChild(FIND.row, kids[i]); return; }
    Array.from(at.childNodes).forEach(function (k) { if (k !== FIND.row) k.remove(); });
    kids.forEach(function (k, j) { if (j < i) at.insertBefore(k, FIND.row); else if (j > i) at.appendChild(k); });
  }
  /* No repaint lands inside a press: the button under it would be another one, and the click lost. The board has the same
     rule for a mouse, and says why these events (#359, #372). Here a finger or a pen holds too (#536): its mouse events come
     only after it is lifted, so a list that moves meanwhile would give the tap to the item now there. Lifted, it waits for
     those events, or a moment when none come (a long press); a scroll takes the pointer away and ends it at once. */
  var pressed = false, owed = false;
  function paint() { if (pressed) owed = true; else if (!typing()) draw(); }
  function pressEnded() { pressed = false; if (owed) { owed = false; setTimeout(paint, 0); } }
  window.addEventListener('mousedown', function () { pressed = true; }, true);
  var lifted = 0, down = new Set(); /* the fingers on the page */
  function lateMouse(e) { return e.pointerType === 'touch' || e.pointerType === 'pen'; }
  window.addEventListener('pointerdown', function (e) { if (lateMouse(e)) { if (e.isPrimary) down.clear(); down.add(e.pointerId); clearTimeout(lifted); pressed = true; } }, true); /* a first finger means no other is down */
  window.addEventListener('pointerup', function (e) { if (!lateMouse(e)) pressEnded(); else { down.delete(e.pointerId); if (!down.size) { clearTimeout(lifted); lifted = setTimeout(pressEnded, 400); } } }, true);
  ['wheel', 'touchmove'].forEach(function (type) { window.addEventListener(type, function () { if (PL.lost) PL.landOn = 0; }, { passive: true }); }); /* reading elsewhere: an item that arrives does not pull the page to it */
  ['mouseup', 'pointercancel', 'contextmenu', 'dragend'].forEach(function (type) { window.addEventListener(type, pressEnded, true); });
  window.addEventListener('blur', function (e) { if (e.target === window) pressEnded(); }, true);

  /* ---------- start ---------- */
  var back = backTo();
  if (back) {
    var a = $('back'); a.href = back.href; a.hidden = false; a.innerHTML = ICON.back; a.appendChild(document.createTextNode(back.name));
    a.addEventListener('click', function (e) { /* came from there: go back, so the phone's Back does not return here */
      var w = around();
      try { if (!e.metaKey && !e.ctrlKey && w.history.length > 1 && w.document.referrer && new URL(w.document.referrer).pathname === new URL(back.href, location.href).pathname) { e.preventDefault(); w.history.back(); } } catch (err) { /* follow the link */ }
    });
    document.body.classList.add('has-back');
  }
  function fromHash() { /* `#12` opens item 12 and brings it into view; `#q=lamp` searches */
    var m = /^#(\d{1,9})$/.exec(location.hash), s = /^#q=(.*)$/.exec(location.hash), q = '';
    settled(); PL.told = false; PL.asked = m ? +m[1] : 0;
    if (m) { PL.open = {}; PL.open[+m[1]] = true; PL.landOn = +m[1]; }
    if (s) { try { q = Array.from(decodeURIComponent(s[1])).slice(0, 200).join(''); } catch (e) { /* a broken address searches nothing */ } }
    if (m || s || !location.hash) { PL.q = q; PL.fresh = {}; FIND.box.value = q; } /* a search would hide the item the address names */
  }
  if (window.UndoToast) window.UndoToast.mountUndoToast(); /* the toast's host, once */
  fromHash();
  window.addEventListener('hashchange', function () { fromHash(); tellAround(); paint(); });
  draw();
  read();
  tellAround();
  setInterval(function () { if (!document.hidden) read(); }, POLL);
  document.addEventListener('visibilitychange', function () { if (!document.hidden) read(); });
})();
