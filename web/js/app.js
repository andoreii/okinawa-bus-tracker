import { el, mark, age, clock, getJson } from './util.js';
import { map, goTo, setCover, showBuses, select as selectOnMap, focusBus, showTrip, onStopClick, selectStop } from './map.js';
import { renderDetail, renderStop } from './detail.js';
import { openReliability } from './reliability.js';

const REFRESH_MS = 10_000;
// With no server to tell us, a position this old can no longer be called live.
const STALE_AFTER_S = 120;

const $ = (id) => document.getElementById(id);
const phone = matchMedia('(max-width: 799px)');

let feed = null;
let receivedAt = 0;
let failed = false;
let selected = null;
let trip = null;
let stop = null;
const hidden = new Set();
const trips = new Map();

/* Data */

function vehiclesNow() {
  const waited = Math.round((Date.now() - receivedAt) / 1000);
  return feed.vehicles.map((v) => {
    if (v.age_s === null) return v;
    const age_s = v.age_s + waited;
    return { ...v, age_s, state: v.state === 'live' && age_s > STALE_AFTER_S ? 'stale' : v.state };
  });
}

async function refresh() {
  try {
    feed = await getJson('/api/live');
    receivedAt = Date.now();
    failed = false;
  } catch {
    failed = true;
  }
  render();
  if (stop) loadStop();
  setTimeout(refresh, REFRESH_MS);
}

function render() {
  renderAlert();
  tick();
  if (!feed) {
    if (failed) $('total').textContent = 'No bus data';
    return;
  }
  const vehicles = vehiclesNow();
  const count = (state, list = vehicles) => list.filter((v) => v.state === state).length;

  $('total').textContent = vehicles.length === 1 ? '1 bus on the map' : `${vehicles.length || 'No'} buses on the map`;
  for (const state of ['live', 'stale', 'scheduled']) $(`n-${state}`).textContent = count(state);

  const row = (o) => {
    const own = vehicles.filter((v) => v.operator === o.id);
    const box = el('input', { type: 'checkbox', id: `op-${o.id}`, onchange: () => toggle(o.id, box.checked) });
    box.checked = !hidden.has(o.id);
    return el('li', {},
      box,
      el('label', { for: `op-${o.id}` },
        el('strong', {}, o.name_en), ' ', el('span', { lang: 'ja' }, o.name_ja),
        o.status === 'down' ? el('small', {}, 'No live data right now') : null),
      el('span', { class: 'counts' }, ...['live', 'stale', 'scheduled'].filter((s) => count(s, own)).map((s) =>
        el('span', {}, mark(s), String(count(s, own)), el('span', { class: 'sr' }, { live: ' live', stale: ' old position', scheduled: ' from the timetable' }[s])))));
  };
  const timetableOnly = (o) => o.status === 'schedule_only';
  $('operators-gps').replaceChildren(...feed.operators.filter((o) => !timetableOnly(o)).map(row));
  $('operators-timetable').replaceChildren(...feed.operators.filter(timetableOnly).map(row));

  showBuses(vehicles, hidden, (key) => select(key));
  if (selected) renderSelected(vehicles);
  if (stop) renderStopNow();
}

function toggle(id, visible) {
  visible ? hidden.delete(id) : hidden.add(id);
  showBuses(vehiclesNow(), hidden, (key) => select(key));
  selectOnMap(selected);
}

function renderAlert() {
  const box = $('alert');
  const night = feed && !feed.vehicles.length;
  const text = failed && feed ? `No connection to the server. These are the positions from ${clock(receivedAt)}. Trying again every 10 seconds.`
    : failed ? 'Cannot reach the bus data. Trying again every 10 seconds.'
      : night ? `No buses are running right now. It is ${clock(Date.now())} in Okinawa. They appear here when the first trips of the day start.`
        : '';
  box.hidden = !text;
  box.classList.toggle('problem', failed);
  if (box.textContent !== text) box.textContent = text;
}

function tick() {
  $('clock').textContent = `${clock(Date.now())} in Okinawa`;
  $('updated').textContent = feed ? `Updated ${age((Date.now() - receivedAt) / 1000)} ago` : failed ? 'No data yet' : 'Loading';
}

/* Selection */

// One thing is selected at a time: a bus, a stop or nothing.
function change(key, nextStop) {
  selected = key;
  stop = nextStop;
  trip = null;
  const any = key !== null || stop !== null;
  setSheet(any);
  selectOnMap(key);
  selectStop(stop);
  $('overview').hidden = any;
  $('detail').hidden = !any;
}

async function select(key) {
  change(key, null);
  if (key === null) {
    showTrip(null);
    return;
  }
  const vehicles = vehiclesNow();
  renderSelected(vehicles);
  $('panel-body').scrollTop = 0;
  $('detail').focus({ preventScroll: true });
  await loadTrip(vehicles.find((v) => v.key === key));
}

async function loadTrip(v) {
  if (!v?.trip_id) return showTrip(null);
  const url = `/api/trip/${encodeURIComponent(v.operator)}/${encodeURIComponent(v.trip_id)}`;
  try {
    if (!trips.has(url)) trips.set(url, await getJson(url));
    if (selected !== v.key) return;
    trip = { ...trips.get(url), id: v.trip_id };
  } catch {
    if (selected !== v.key) return;
    trip = { id: v.trip_id, failed: true };
  }
  renderSelected(vehiclesNow(), true);
}

function renderSelected(vehicles, fit = false) {
  const v = vehicles.find((one) => one.key === selected);
  // The same bus starts its next trip: the old line would be wrong.
  if (v && trip && v.trip_id !== trip.id) {
    trip = null;
    loadTrip(v);
  }
  const next = renderDetail($('detail'), v, {
    trip,
    operator: feed.operators.find((o) => o.id === v?.operator),
    close,
    retry: () => loadTrip(v),
    openStop,
  });
  showTrip(v && trip && !trip.failed ? trip : null, next, fit);
}

function openStop(next) {
  change(null, { key: next.key, name: next.name ?? (next.name_en || next.name_ja), lon: next.lon, lat: next.lat });
  showTrip(null);
  renderStopNow();
  $('panel-body').scrollTop = 0;
  $('detail').focus({ preventScroll: true });
  loadStop();
}
onStopClick(openStop);

async function loadStop() {
  const { key } = stop;
  let news;
  try {
    news = await getJson(`/api/stop/${key.split('/').map(encodeURIComponent).join('/')}`);
  } catch {
    news = { failed: true };
  }
  if (stop?.key !== key) return;
  stop = { ...stop, failed: false, ...news };
  renderStopNow();
}

function renderStopNow() {
  renderStop($('detail'), stop, {
    vehicles: feed ? vehiclesNow().filter((v) => !hidden.has(v.operator)) : [],
    operators: feed?.operators ?? [],
    close,
    retry: loadStop,
    openBus: select,
  });
}

function close() {
  const key = selected;
  select(null);
  if (key) focusBus(key);
  else map.getCanvas().focus({ preventScroll: true });
}

addEventListener('keydown', (event) => {
  if (event.key === 'Escape' && (selected !== null || stop)) close();
});

/* Bottom sheet, phone only */

const panel = $('panel');
const grip = $('grip');
let open = false;

function setSheet(value) {
  open = value;
  panel.classList.toggle('open', open);
  grip.setAttribute('aria-expanded', open);
  if (!open) $('panel-body').scrollTop = 0;
  setCover(phone.matches && open ? travel() : 0);
}

const travel = () => panel.offsetHeight - parseFloat(getComputedStyle(panel).getPropertyValue('--peek'));

let drag = null;
let dragged = -Infinity;
grip.addEventListener('pointerdown', (event) => {
  if (!phone.matches || drag) return;
  grip.setPointerCapture(event.pointerId);
  drag = { y: event.clientY, time: event.timeStamp, base: open ? 0 : travel(), moved: 0 };
});
grip.addEventListener('pointermove', (event) => {
  if (!drag) return;
  drag.moved = event.clientY - drag.y;
  if (Math.abs(drag.moved) < 4) return;
  const y = Math.min(travel(), drag.base + drag.moved);
  panel.style.transition = 'none';
  panel.style.transform = `translateY(${y < 0 ? y / 6 : y}px)`;
});
function drop(event) {
  if (!drag) return;
  const { moved, time, base } = drag;
  drag = null;
  panel.style.transition = panel.style.transform = '';
  if (Math.abs(moved) < 4) return;
  const speed = moved / (event.timeStamp - time);
  const flick = Math.abs(speed) > 0.3;
  setSheet(flick ? speed < 0 : base + moved < travel() / 2);
  dragged = event.timeStamp;
}
grip.addEventListener('pointerup', drop);
grip.addEventListener('pointercancel', drop);
grip.addEventListener('click', (event) => {
  // The click that follows a drag must not toggle the sheet back.
  if (event.timeStamp - dragged > 50) setSheet(!open);
});
phone.addEventListener('change', () => setSheet(open));
// Tabbing into a closed sheet would move focus off screen.
$('panel-body').addEventListener('focusin', () => { if (phone.matches && !open) setSheet(true); });

/* Views */

for (const button of document.querySelectorAll('[data-place]')) {
  button.addEventListener('click', () => goTo(button.dataset.place));
}

function showView() {
  const reliability = location.hash === '#reliability';
  $('map-view').hidden = reliability;
  $('reliability-view').hidden = !reliability;
  for (const link of document.querySelectorAll('.bar nav a')) {
    if (link.hash === (reliability ? '#reliability' : '#map')) link.setAttribute('aria-current', 'page');
    else link.removeAttribute('aria-current');
  }
  if (reliability) openReliability($('reliability-view'));
  else map.resize();
}
addEventListener('hashchange', showView);

showView();
setInterval(tick, 1000);
refresh();
