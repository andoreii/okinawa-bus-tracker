import { el, mark, age, clock, day, routeName, STATES } from './util.js';

// The API repeats the Japanese name where a stop has no English one.
const both = (en, ja) => (en && ja && en !== ja
  ? [en, ' ', el('span', { class: 'ja', lang: 'ja' }, ja)]
  : [el('span', { lang: ja ? 'ja' : null }, ja || en)]);

const MEANING = {
  live: (v) => `Real GPS position from ${age(v.age_s)} ago.`,
  stale: (v) => `Real GPS position, but ${age(v.age_s)} old. The bus has probably moved.`,
  scheduled: () => 'This bus sends no GPS. The timetable says it should be here; nobody has measured it.',
};

function delay(v) {
  if (v.state === 'scheduled') return 'Not known without GPS';
  if (v.delay_s === null) return 'Not known';
  const minutes = Math.round(Math.abs(v.delay_s) / 60);
  if (!minutes) return 'On time';
  return `${minutes} min ${v.delay_s > 0 ? 'late' : 'early'}`;
}

// The panel is drawn again every few seconds, so the scroll position and the focus are put back.
function paint(box, ...children) {
  const scroller = box.parentElement;
  const scroll = scroller.scrollTop;
  const focused = box.contains(document.activeElement) ? document.activeElement.dataset.key : null;
  box.replaceChildren(...children);
  scroller.scrollTop = scroll;
  if (focused) [...box.querySelectorAll('[data-key]')].find((node) => node.dataset.key === focused)?.focus({ preventScroll: true });
}

const backButton = (close) => el('button', { type: 'button', class: 'back', 'data-key': 'back', onclick: close }, 'All buses', el('kbd', {}, 'Esc'));
const retryButton = (retry) => el('button', { type: 'button', class: 'retry', 'data-key': 'retry', onclick: retry }, 'Try again');

// Returns the position of the next stop in the trip, -1 when it is not known.
export function renderDetail(box, v, { trip, operator, close, retry, openStop }) {
  const stops = trip?.stops ?? [];
  const next = v?.next_stop
    ? stops.findIndex((s) => s.name_ja === v.next_stop.name_ja && s.scheduled === v.next_stop.scheduled)
    : -1;
  const back = backButton(close);

  if (!v) {
    paint(box, back,
      el('h2', { id: 'detail-title' }, 'This bus has left the map'),
      el('p', {}, 'It finished its trip or stopped sending data.'));
    return -1;
  }

  const name = routeName(v.route);
  const long = v.route?.long_name;
  paint(box,
    back,
    el('h2', { id: 'detail-title' }, name ?? 'Route not given'),
    long && long !== name ? el('p', { class: 'long' }, long) : '',
    v.headsign ? el('p', { class: 'headsign' }, 'to ', el('strong', { lang: 'ja' }, v.headsign)) : '',
    el('p', { class: `state ${v.state}` }, mark(v.state), el('span', {}, el('strong', {}, STATES[v.state]), ' ', MEANING[v.state](v))),
    el('dl', {},
      el('dt', {}, 'Next stop'),
      el('dd', {}, ...(v.next_stop ? [...both(v.next_stop.name_en, v.next_stop.name_ja), el('small', {}, `Timetable ${v.next_stop.scheduled}`)] : ['Not known'])),
      el('dt', {}, 'Delay'), el('dd', {}, delay(v)),
      el('dt', {}, 'Operator'), el('dd', {}, ...(operator ? both(operator.name_en, operator.name_ja) : [v.operator]))),
    trip?.failed
      ? el('p', { class: 'note' }, 'The route line did not load. ', retryButton(retry))
      : !v.trip_id
        ? el('p', { class: 'note' }, 'The operator sent this position without a trip, so there is no route line or stop list.')
        : !trip
          ? el('p', { class: 'note' }, 'Loading the route')
          : el('section', { class: 'stops' },
            el('h3', {}, `${stops.length} stops`),
            el('ol', {}, ...stops.map((s, i) => el('li', { class: i < next ? 'passed' : i === next ? 'next' : null, 'aria-current': i === next ? 'step' : null },
              el('button', { type: 'button', 'data-key': `${i} ${s.key}`, onclick: () => openStop(s) },
                el('time', {}, s.scheduled), el('span', {}, ...both(s.name_en, s.name_ja))))))),
  );
  return next;
}

const DAY_MS = 86_400_000;

function dayName(at) {
  if (day(at) === day(Date.now())) return 'Today';
  return day(at) === day(Date.now() + DAY_MS) ? 'Tomorrow' : day(at);
}

// Pairs each departure with its bus on the map and drops the ones that have left.
function upcoming(departures, vehicles) {
  return departures.map((d) => {
    const at = new Date(d.at);
    // The same trip runs again tomorrow under the same id.
    const soon = Math.abs(at - Date.now()) < DAY_MS / 4;
    const bus = soon ? vehicles.find((v) => v.operator === d.operator && v.trip_id === d.trip_id) : undefined;
    const late = bus?.state === 'live' && bus.delay_s !== null ? Math.round(bus.delay_s / 60) : null;
    return { ...d, at, bus, late, due: +at + (late ?? 0) * 60_000 };
  }).filter((d) => d.due > Date.now() - 60_000).sort((a, b) => a.due - b.due).slice(0, 10);
}

function departure(d, openBus) {
  const minutes = Math.max(0, Math.round((d.due - Date.now()) / 60_000));
  const notes = [
    minutes < 60 && (minutes ? `in ${minutes} min` : 'now'),
    d.late !== null && (d.late ? `GPS, ${Math.abs(d.late)} min ${d.late > 0 ? 'late' : 'early'}` : 'GPS, on time'),
  ].filter(Boolean).join(' · ');
  const body = [
    el('time', { datetime: d.at.toISOString() }, clock(d.at)),
    el('span', {}, el('strong', {}, routeName(d.route) ?? 'Route not given'), ' to ', ...both(d.to_en, d.to_ja), notes ? el('small', {}, notes) : ''),
  ];
  return el('li', {}, d.bus
    ? el('button', { type: 'button', 'data-key': `${d.trip_id} ${+d.at}`, onclick: () => openBus(d.bus.key) }, ...body, mark(d.bus.state), el('span', { class: 'sr' }, 'Show this bus'))
    : el('div', {}, ...body));
}

export function renderStop(box, stop, { vehicles, operators, close, retry, openBus }) {
  const back = backButton(close);
  const title = el('h2', { id: 'detail-title' }, stop.name_en || stop.name_ja || stop.name || 'Stop with no name');
  if (!stop.departures) {
    paint(box, back, title, stop.failed
      ? el('p', { class: 'note' }, 'The stop did not load. ', retryButton(retry))
      : el('p', { class: 'note' }, 'Loading the next buses'));
    return;
  }
  const next = upcoming(stop.departures, vehicles);
  const days = [...new Set(next.map((d) => dayName(d.at)))];
  const routes = stop.unlisted_routes;
  const listed = routes.length ? `${routes.length > 1 ? 'Routes' : 'Route'} ${routes.join(', ')}` : '';
  const names = operators.filter((o) => stop.operators.includes(o.id)).map((o) => o.name_en);
  const timetable = stop.operators.length > 0;
  paint(box,
    back, title,
    stop.name_en && stop.name_ja && stop.name_en !== stop.name_ja ? el('p', { class: 'long', lang: 'ja' }, stop.name_ja) : '',
    names.length ? el('p', { class: 'long' }, names.join(', ')) : '',
    ...days.map((name) => el('section', { class: 'stops departures' },
      el('h3', {}, name),
      el('ol', {}, ...next.filter((d) => dayName(d.at) === name).map((d) => departure(d, openBus))))),
    timetable && !next.length ? el('p', { class: 'note' }, 'No bus to board here in the next 7 days.') : '',
    timetable && !listed ? '' : el('section', { class: 'unlisted-routes' },
      el('h3', {}, timetable ? 'Also stops here' : 'No open timetable'),
      listed ? el('p', { class: 'routes-list' }, listed) : '',
      el('p', { class: 'note' }, listed
        ? 'Route numbers come from OpenStreetMap and may be out of date. No open timetable shows them at this stop, so there are no times.'
        : 'OpenStreetMap has this stop, but not which routes use it.'),
      el('p', { class: 'note' }, 'Look up times on ', el('a', { href: 'https://www.busnavi-okinawa.com/', target: '_blank', rel: 'noopener' }, 'Norimono NAVI Okinawa'), '.')),
  );
}
