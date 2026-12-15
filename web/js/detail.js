import { el, mark, age, routeName, STATES } from './util.js';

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

// Returns the position of the next stop in the trip, -1 when it is not known.
export function renderDetail(box, v, { trip, operator, close, retry }) {
  const scroller = box.parentElement;
  const scroll = scroller.scrollTop;
  const focused = box.contains(document.activeElement) && document.activeElement !== box ? document.activeElement.className : null;
  const stops = trip?.stops ?? [];
  const next = v?.next_stop
    ? stops.findIndex((s) => s.name_ja === v.next_stop.name_ja && s.scheduled === v.next_stop.scheduled)
    : -1;
  const back = el('button', { type: 'button', class: 'back', onclick: close }, 'All buses', el('kbd', {}, 'Esc'));

  if (!v) {
    box.replaceChildren(back,
      el('h2', { id: 'detail-title' }, 'This bus has left the map'),
      el('p', {}, 'It finished its trip or stopped sending data.'));
    return -1;
  }

  const name = routeName(v.route);
  const long = v.route?.long_name;
  box.replaceChildren(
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
      ? el('p', { class: 'note' }, 'The route line did not load. ', el('button', { type: 'button', class: 'retry', onclick: retry }, 'Try again'))
      : !v.trip_id
        ? el('p', { class: 'note' }, 'The operator sent this position without a trip, so there is no route line or stop list.')
        : !trip
          ? el('p', { class: 'note' }, 'Loading the route')
          : el('section', { class: 'stops' },
            el('h3', {}, `${stops.length} stops`),
            el('ol', {}, ...stops.map((s, i) => el('li', { class: i < next ? 'passed' : i === next ? 'next' : null, 'aria-current': i === next ? 'step' : null },
              el('time', {}, s.scheduled), el('span', {}, ...both(s.name_en, s.name_ja)))))),
  );
  scroller.scrollTop = scroll;
  if (focused) box.querySelector(`.${focused}`)?.focus({ preventScroll: true });
  return next;
}
