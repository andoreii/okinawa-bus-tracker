import { el, day, getJson } from './util.js';

// Under this many arrivals a figure says little, so it is shown in grey and never tinted.
const FEW = 20;
// Minutes late at which the tint gets one step deeper.
const STEPS = [1, 3, 5, 10];

const minutes = (seconds, digits = 1) => {
  if (seconds === null) return '–';
  const value = (seconds / 60).toFixed(digits);
  return Number(value) === 0 ? '0' : `${value > 0 ? '+' : '−'}${value.replace('-', '')}`;
};
const number = new Intl.NumberFormat('en');

const COLUMNS = [
  ['Route', (r) => r.route_name ?? r.route_id],
  ['Median delay', (r) => r.median_delay_s, 'min'],
  ['Worst 10%', (r) => r.p90_delay_s, 'at least, min'],
  ['On time', (r) => r.on_time_pct, '−1 to +5 min'],
  ['Trips seen', (r) => r.trips_observed],
  ['Arrivals measured', (r) => r.stop_arrivals],
];

let names = {};
let data = null;
let sort = { column: 1, down: true };
let view = null;

export async function openReliability(box) {
  view = box;
  if (!data) view.replaceChildren(el('h2', {}, 'Reliability'), el('p', {}, 'Loading'));
  try {
    const [figures, live] = await Promise.all([
      getJson('/api/reliability'),
      getJson('/api/live').catch(() => ({ operators: [] })),
    ]);
    data = figures;
    names = Object.fromEntries(live.operators.map((o) => [o.id, o.name_en]));
    render();
  } catch {
    if (data) return;
    view.replaceChildren(
      el('h2', {}, 'Reliability'),
      el('p', {}, 'Cannot reach the figures.'),
      el('button', { type: 'button', class: 'retry', onclick: () => openReliability(view) }, 'Try again'));
  }
}

function render() {
  const since = data.since && new Date(data.since);
  if (!data.routes.length) {
    view.replaceChildren(
      el('h2', {}, 'Reliability'),
      el('p', { class: 'lead' }, since
        ? `No figures yet. Recording started on ${day(since)}.`
        : 'No figures yet. Recording has not started.'),
      el('p', {}, 'Every live GPS position is being saved and compared with the timetable, and the figures are worked out again every hour. Once buses have been seen arriving at their stops, this page will show for every route:'),
      el('dl', { class: 'promise' },
        el('dt', {}, 'Median delay'), el('dd', {}, 'half of the arrivals were later than this, half were earlier'),
        el('dt', {}, 'Worst 10%'), el('dd', {}, 'one arrival in ten was at least this late'),
        el('dt', {}, 'On time'), el('dd', {}, 'the share of arrivals from 1 minute early to 5 minutes late'),
        el('dt', {}, 'Delay by hour'), el('dd', {}, 'when in the day the route runs late'),
        el('dt', {}, 'Sample size'), el('dd', {}, 'how many arrivals each figure rests on')),
      el('p', {}, 'For the first weeks the samples will be small, so read them with care. Only buses that send GPS can be measured.'));
    return;
  }
  const arrivals = data.routes.reduce((sum, r) => sum + r.stop_arrivals, 0);
  view.replaceChildren(
    el('h2', {}, 'Reliability'),
    el('p', { class: 'lead' }, `${number.format(arrivals)} arrivals measured since ${day(since)}.`),
    el('p', {}, 'Each one is a bus seen by GPS at a stop, compared with the timetable. Operators that send no GPS cannot be measured, so they are not listed.'),
    data.routes.some((r) => r.stop_arrivals < FEW)
      ? el('p', {}, `Routes in grey have fewer than ${FEW} arrivals so far. That is too few to judge them by.`) : '',
    routesTable(),
    ...hourly());
}

function routesTable() {
  const value = COLUMNS[sort.column][1];
  const rows = [...data.routes].sort((a, b) => {
    // A route with one late bus is not the worst route, so thin samples stay at the bottom.
    const thin = (a.stop_arrivals < FEW) - (b.stop_arrivals < FEW);
    if (thin) return thin;
    const [x, y] = [value(a), value(b)];
    const order = typeof x === 'string' ? x.localeCompare(y, 'ja') : (x ?? -Infinity) - (y ?? -Infinity);
    return sort.down ? -order : order;
  });
  const head = COLUMNS.map(([title, , unit], i) => el('th', { scope: 'col', 'aria-sort': i === sort.column ? (sort.down ? 'descending' : 'ascending') : null },
    el('button', {
      type: 'button', onclick: () => {
        sort = { column: i, down: i === sort.column ? !sort.down : i > 0 };
        const table = view.querySelector('.routes');
        table.replaceWith(routesTable());
        view.querySelectorAll('.routes th button')[i].focus();
      },
    }, title, unit ? el('small', {}, unit) : '')));
  return el('div', { class: 'scroll routes', tabindex: 0, role: 'region', 'aria-label': 'Delay by route' },
    el('table', {},
      el('thead', {}, el('tr', {}, ...head)),
      el('tbody', {}, ...rows.map((r) => el('tr', { class: r.stop_arrivals < FEW ? 'few' : null },
        routeHead(r),
        el('td', {}, minutes(r.median_delay_s)),
        el('td', {}, minutes(r.p90_delay_s)),
        el('td', {}, r.on_time_pct === null ? '–' : `${Math.round(r.on_time_pct)}%`),
        el('td', {}, number.format(r.trips_observed)),
        el('td', {}, number.format(r.stop_arrivals)))))));
}

const routeHead = (r) => el('th', { scope: 'row' }, r.route_name ?? r.route_id, el('small', {}, names[r.operator] ?? r.operator));

function hourly() {
  const hours = [...new Set(data.hourly.map((h) => h.hour))].sort((a, b) => a - b);
  if (!hours.length) return [];
  const at = new Map(data.hourly.map((h) => [`${h.operator} ${h.route_id} ${h.hour}`, h]));
  const depth = (late) => STEPS.filter((step) => late >= step).length;
  return [
    el('h3', {}, 'Median delay by hour of day'),
    el('p', {}, 'Minutes late, with the number of arrivals under each figure. Deeper blue is later. ',
      `Figures in grey rest on fewer than ${FEW} arrivals.`),
    el('div', { class: 'scroll', tabindex: 0, role: 'region', 'aria-label': 'Median delay by hour of day' },
      el('table', { class: 'hours' },
        el('thead', {}, el('tr', {}, el('th', { scope: 'col' }, 'Route'), ...hours.map((h) => el('th', { scope: 'col' }, `${h}:00`)))),
        el('tbody', {}, ...data.routes.map((r) => el('tr', {}, routeHead(r), ...hours.map((hour) => {
          const cell = at.get(`${r.operator} ${r.route_id} ${hour}`);
          if (!cell || cell.median_delay_s === null) return el('td', {}, el('span', { class: 'sr' }, 'no data'));
          const few = cell.stop_arrivals < FEW;
          return el('td', { class: few ? 'few' : `d${depth(Math.round(cell.median_delay_s / 60))}` },
            minutes(cell.median_delay_s, 0), el('small', {}, number.format(cell.stop_arrivals)));
        })))))),
  ];
}
