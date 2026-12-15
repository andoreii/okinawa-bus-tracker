import * as maplibregl from 'maplibre-gl';
import { el, mark, age, routeName, STATES } from './util.js';

const INK = '#1a2228';
const MAGENTA = '#a3125b';
// Quoted inside the string because the name ends up in a CSS font value and "1p" is not a valid bare word.
const FONT = ['"M PLUS 1p"', 'Hiragino Sans', 'Noto Sans JP'];

const PLACES = {
  main: [[127.6, 26.06], [128.34, 26.89]],
  iriomote: [[123.64, 24.22], [123.96, 24.46]],
};

const stillness = matchMedia('(prefers-reduced-motion: reduce)');

const label = (minor) => ['format',
  ['coalesce', ['get', 'name:en'], ['get', 'name:latin'], ['get', 'name']], {},
  ['case', ['has', 'name:en'], ['concat', '\n', ['get', 'name']], ''], { 'font-scale': minor }];

const fade = (from, to) => ['interpolate', ['linear'], ['zoom'], from, 0, to, 1];

const road = (id, classes, color, widths, minzoom = 0) => ({
  id, type: 'line', source: 'base', 'source-layer': 'transportation', minzoom,
  filter: ['in', ['get', 'class'], ['literal', classes]],
  layout: { 'line-join': 'round', 'line-cap': 'round' },
  paint: { 'line-color': color, 'line-width': ['interpolate', ['exponential', 1.5], ['zoom'], ...widths] },
});

const place = (id, classes, size, minzoom, maxzoom = 24) => ({
  id, type: 'symbol', source: 'base', 'source-layer': 'place', minzoom, maxzoom,
  filter: ['in', ['get', 'class'], ['literal', classes]],
  layout: { 'text-field': label(0.86), 'text-font': FONT, 'text-size': size, 'text-max-width': 9, 'text-padding': 8, 'symbol-sort-key': ['get', 'rank'] },
  paint: { 'text-color': '#4c4322', 'text-halo-color': '#f3e2ab', 'text-halo-width': 1.4 },
});

const style = {
  version: 8,
  sources: {
    base: { type: 'vector', url: 'https://tiles.openfreemap.org/planet' },
    depth: {
      type: 'raster-dem', encoding: 'terrarium', tileSize: 256, maxzoom: 9,
      tiles: ['https://s3.amazonaws.com/elevation-tiles-prod/terrarium/{z}/{x}/{y}.png'],
    },
    stops: { type: 'geojson', data: '/api/stops' },
    trip: { type: 'geojson', data: { type: 'FeatureCollection', features: [] } },
  },
  layers: [
    // Open water until the map tiles arrive, or the whole frame would look like land.
    { id: 'land', type: 'background', paint: { 'background-color': '#fafdfd', 'background-color-transition': { duration: 0 } } },
    { id: 'water', type: 'fill', source: 'base', 'source-layer': 'water', paint: { 'fill-color': '#b9dde9' } },
    // Shallow blue is the water's own colour and the depths are painted over it,
    // so the sea still looks right when the depth tiles do not load.
    {
      id: 'depths', type: 'color-relief', source: 'depth',
      paint: {
        // The depth grid is about 2 km wide, so it fades out before it would pretend to be exact.
        'color-relief-opacity': ['interpolate', ['linear'], ['zoom'], 11, 1, 12.5, 0],
        'color-relief-color': ['interpolate', ['linear'], ['elevation'],
          -201, '#fafdfd', -199, '#d9edf3', -51, '#d9edf3', -49, 'rgba(217,237,243,0)'],
      },
    },
    { id: 'coast', type: 'line', source: 'base', 'source-layer': 'water', filter: ['==', ['get', 'class'], 'ocean'], paint: { 'line-color': '#7b6a35', 'line-width': 0.8 } },
    road('road-minor', ['minor', 'service', 'tertiary'], '#dcc27a', [12, 0.6, 16, 5], 12),
    road('road-mid', ['secondary', 'primary'], '#d3b565', [8, 0.4, 12, 1.6, 16, 8], 9),
    road('road-main', ['trunk', 'motorway'], '#bf9c45', [8, 0.8, 12, 2.2, 16, 10]),
    {
      id: 'monorail', type: 'line', source: 'base', 'source-layer': 'transportation', minzoom: 11,
      filter: ['in', ['get', 'class'], ['literal', ['rail', 'transit']]],
      paint: { 'line-color': '#6d6033', 'line-width': 1.6, 'line-dasharray': [4, 2] },
    },
    {
      id: 'sea-name', type: 'symbol', source: 'base', 'source-layer': 'water_name',
      layout: { 'text-field': label(0.86), 'text-font': FONT, 'text-size': 12, 'text-letter-spacing': 0.12, 'text-max-width': 8 },
      paint: { 'text-color': '#2f6a80', 'text-halo-color': '#fafdfd', 'text-halo-width': 1 },
    },
    place('villages', ['village', 'suburb', 'quarter', 'island'], 11.5, 11),
    place('towns', ['city', 'town'], 13, 7, 15),
    {
      id: 'stops', type: 'circle', source: 'stops', minzoom: 12,
      layout: { 'circle-sort-key': ['case', ['get', 'timetable'], 1, 0] },
      paint: {
        'circle-color': ['case', ['get', 'timetable'], '#fff', INK],
        'circle-stroke-color': ['case', ['get', 'timetable'], INK, '#fff'],
        'circle-stroke-width': 1,
        'circle-radius': ['interpolate', ['linear'], ['zoom'], 12, 1.5, 14, 3.5, 16, 5],
        'circle-opacity': fade(12, 13),
        'circle-stroke-opacity': fade(12, 13),
      },
    },
    {
      id: 'stop-selected', type: 'circle', source: 'stops', filter: ['==', ['get', 'key'], ''],
      paint: { 'circle-color': '#fff', 'circle-stroke-color': INK, 'circle-stroke-width': 4, 'circle-radius': 6 },
    },
    {
      id: 'stop-names', type: 'symbol', source: 'stops', minzoom: 14,
      layout: {
        'text-field': ['get', 'name'], 'text-font': FONT, 'text-size': 12, 'text-anchor': 'left', 'text-offset': [0.8, 0], 'text-max-width': 9,
        'symbol-sort-key': ['case', ['get', 'timetable'], 0, 1],
      },
      paint: { 'text-color': INK, 'text-halo-color': '#f3e2ab', 'text-halo-width': 1.4, 'text-opacity': fade(14, 14.7) },
    },
    {
      id: 'trip-casing', type: 'line', source: 'trip', filter: ['==', ['geometry-type'], 'LineString'],
      layout: { 'line-join': 'round', 'line-cap': 'round' }, paint: { 'line-color': '#fff', 'line-width': 7 },
    },
    {
      id: 'trip-line', type: 'line', source: 'trip', filter: ['==', ['geometry-type'], 'LineString'],
      layout: { 'line-join': 'round', 'line-cap': 'round' }, paint: { 'line-color': MAGENTA, 'line-width': 3 },
    },
    {
      id: 'trip-stops', type: 'circle', source: 'trip', filter: ['==', ['geometry-type'], 'Point'],
      paint: {
        'circle-color': ['case', ['get', 'next'], INK, '#fff'], 'circle-stroke-color': INK, 'circle-stroke-width': ['interpolate', ['linear'], ['zoom'], 9, 0, 11, 1, 14, 1.5],
        'circle-radius': ['interpolate', ['linear'], ['zoom'], 9, 0.8, 11, 2, 14, 4.5],
      },
    },
    {
      id: 'trip-names', type: 'symbol', source: 'trip', minzoom: 12, filter: ['==', ['geometry-type'], 'Point'],
      layout: { 'text-field': ['get', 'name'], 'text-font': FONT, 'text-size': 12, 'text-anchor': 'left', 'text-offset': [0.8, 0], 'text-optional': true },
      paint: { 'text-color': INK, 'text-halo-color': '#fff', 'text-halo-width': 1.6 },
    },
  ],
};

// Glyphs are drawn from the page font, so it has to be there before the first label is.
await Promise.race([
  document.fonts.load('400 24px "M PLUS 1p"'),
  new Promise((resolve) => setTimeout(resolve, 1500)),
]).catch(() => {});

export const map = new maplibregl.Map({
  container: 'map', style, bounds: PLACES.main, minZoom: 6, maxZoom: 17,
  dragRotate: false, pitchWithRotate: false, attributionControl: false,
});
map.on('sourcedata', function landfall(e) {
  if (e.sourceId !== 'base' || !e.tile || !map.isSourceLoaded('base')) return;
  map.off('sourcedata', landfall);
  map.setPaintProperty('land', 'background-color', '#f3e2ab');
});
map.touchZoomRotate.disableRotation();
map.keyboard.disableRotation();
map.addControl(new maplibregl.NavigationControl({ showCompass: false }), 'bottom-right');
map.addControl(new maplibregl.AttributionControl({ compact: innerWidth < 800, customAttribution: 'Depth: ETOPO1' }), 'bottom-right');

// Height of the map that the phone sheet covers.
let cover = 0;
export const setCover = (pixels) => { cover = pixels; };

const fit = (box, padding, maxZoom = 14) => map.fitBounds(box, { padding: { ...padding, bottom: padding.bottom + cover }, maxZoom });

export const goTo = (name) => fit(PLACES[name], { top: 24, right: 24, bottom: 24, left: 24 });

/* Buses */

const buses = new Map();
let selected = null;

const describe = (v) => [
  routeName(v.route) ?? 'Bus with no route given',
  v.headsign && `to ${v.headsign}`,
  STATES[v.state],
  v.state === 'stale' && `${age(v.age_s)} old`,
].filter(Boolean).join(', ');

function create(onSelect, key) {
  const nose = el('i', { class: 'nose' });
  const text = el('span', { class: 'tag' });
  const button = el('button', { type: 'button', class: 'bus', onclick: () => onSelect(key) });
  return { button, nose, text, marker: new maplibregl.Marker({ element: button }) };
}

export function showBuses(vehicles, hidden, onSelect) {
  const seen = new Set();
  for (const v of vehicles) {
    if (hidden.has(v.operator)) continue;
    seen.add(v.key);
    let bus = buses.get(v.key);
    const target = [v.lon, v.lat];
    if (bus) {
      bus.from = bus.at;
      // A jump across the island is a new trip or a GPS fix coming back, not a drive.
      const far = Math.hypot(target[0] - bus.at[0], target[1] - bus.at[1]) > 0.03;
      bus.start = far || stillness.matches ? 0 : performance.now();
    } else {
      bus = { ...create(onSelect, v.key), at: target, from: target, start: 0 };
      bus.marker.setLngLat(target).addTo(map);
      buses.set(v.key, bus);
    }
    bus.to = target;
    bus.state = v.state;
    bus.button.classList.remove('live', 'stale', 'scheduled');
    bus.button.classList.add(v.state);
    bus.button.setAttribute('aria-label', describe(v));
    bus.nose.hidden = v.bearing === null;
    bus.nose.style.rotate = `${v.bearing ?? 0}deg`;
    // Long names carry their whole itinerary in brackets; the map only has room for the name.
    const name = routeName(v.route)?.split(/[（(]/)[0] || 'No route';
    bus.text.replaceChildren(el('b', {}, name), v.state === 'stale' ? age(v.age_s) : '');
    bus.button.replaceChildren(bus.nose, mark(v.state), bus.text);
  }
  for (const [key, bus] of buses) {
    if (seen.has(key)) continue;
    bus.marker.remove();
    buses.delete(key);
  }
  requestAnimationFrame(drive);
  declutter();
}

const DRIVE_MS = 1200;

function drive(now) {
  let moving = false;
  for (const bus of buses.values()) {
    if (bus.at === bus.to) continue;
    const t = Math.min(1, (now - bus.start) / DRIVE_MS);
    const eased = t < 0.5 ? 2 * t * t : 1 - (2 - 2 * t) ** 2 / 2;
    bus.at = t === 1 ? bus.to : bus.from.map((from, i) => from + (bus.to[i] - from) * eased);
    bus.marker.setLngLat(bus.at);
    moving ||= t < 1;
  }
  if (moving) requestAnimationFrame(drive);
}

const ORDER = { live: 0, stale: 1, scheduled: 2 };

// Marks always show. Names show where they fit, live buses first.
function declutter() {
  const placed = [];
  const room = map.getContainer().clientWidth;
  const list = [...buses].map(([key, bus]) => ({ bus, key, p: map.project(bus.to), width: bus.text.offsetWidth }));
  const marks = list.map(({ p }) => [p.x - 8, p.y - 8, p.x + 8, p.y + 8]);
  list.sort((a, b) => (b.key === selected) - (a.key === selected) || ORDER[a.bus.state] - ORDER[b.bus.state]);
  for (const { bus, key, p, width } of list) {
    const boxes = { right: [p.x + 11, p.y - 11, p.x + 15 + width, p.y + 11], left: [p.x - 15 - width, p.y - 11, p.x - 11, p.y + 11] };
    const free = (box) => box[0] > 8 && box[2] < room - 8 && ![...placed, ...marks].some((o) => box[0] < o[2] && box[2] > o[0] && box[1] < o[3] && box[3] > o[1]);
    const side = Object.keys(boxes).find((name) => free(boxes[name])) ?? (key === selected && 'right');
    if (side) placed.push(boxes[side]);
    bus.button.dataset.side = side || 'none';
  }
}
map.on('moveend', declutter);

// Focusing a marker outside the view makes the browser scroll the map box itself. Move the map instead.
map.getContainer().addEventListener('focusin', ({ target }) => {
  const bus = [...buses.values()].find((b) => b.button === target);
  if (!bus || !target.matches(':focus-visible')) return;
  for (let node = target.parentElement; node && node.id !== 'map-view'; node = node.parentElement) node.scrollTo(0, 0);
  if (!map.getBounds().contains(bus.at)) map.jumpTo({ center: bus.at });
});

export function select(key) {
  buses.get(selected)?.button.removeAttribute('aria-current');
  selected = key;
  buses.get(key)?.button.setAttribute('aria-current', 'true');
  map.getContainer().classList.toggle('has-selection', key !== null);
  declutter();
  const bus = buses.get(key);
  if (bus && map.project(bus.at).y > map.getContainer().clientHeight - cover) map.panTo(bus.at, { offset: [0, -cover / 2] });
}

export const focusBus = (key) => buses.get(key)?.button.focus({ preventScroll: true });

/* Stops */

const STOP_LAYERS = ['stops', 'stop-names'];
const REACH = matchMedia('(pointer: coarse)').matches ? 18 : 8; // pixels around the tap

export function onStopClick(open) {
  map.on('click', ({ point, originalEvent }) => {
    // A click on a bus reaches the map too.
    if (originalEvent.target !== map.getCanvas() || !map.getLayer('stops')) return;
    const box = [[point.x - REACH, point.y - REACH], [point.x + REACH, point.y + REACH]];
    const away = ({ geometry }) => map.project(geometry.coordinates).dist(point);
    const [stop] = map.queryRenderedFeatures(box, { layers: STOP_LAYERS }).sort((a, b) => away(a) - away(b));
    if (!stop) return;
    const [lon, lat] = stop.geometry.coordinates;
    open({ key: stop.properties.key, name: stop.properties.name, lon, lat });
  });
  map.on('mouseenter', STOP_LAYERS, () => { map.getCanvas().style.cursor = 'pointer'; });
  map.on('mouseleave', STOP_LAYERS, () => { map.getCanvas().style.cursor = ''; });
}

export function selectStop(stop) {
  if (map.getLayer('stop-selected')) map.setFilter('stop-selected', ['==', ['get', 'key'], stop?.key ?? '']);
  if (!stop) return;
  const at = [stop.lon, stop.lat];
  const { x, y } = map.project(at);
  const { clientWidth: w, clientHeight: h } = map.getContainer();
  if (x < 30 || x > w - 30 || y < 30 || y > h - cover - 30) map.easeTo({ center: at, zoom: Math.max(map.getZoom(), 14), offset: [0, -cover / 2] });
}

export async function showTrip(trip, nextIndex = -1, reframe = false) {
  if (!map.getSource('trip')) await map.once('load');
  const point = (geometry, properties = {}) => ({ type: 'Feature', properties, geometry });
  map.getSource('trip').setData({
    type: 'FeatureCollection',
    features: trip ? [
      point({ type: 'LineString', coordinates: trip.shape }),
      ...trip.stops.map((s, i) => point({ type: 'Point', coordinates: [s.lon, s.lat] }, { name: s.name_en || s.name_ja, next: i === nextIndex })),
    ] : [],
  });
  if (!trip || !reframe || !trip.shape.length) return;
  const box = trip.shape.reduce((b, c) => b.extend(c), new maplibregl.LngLatBounds(trip.shape[0], trip.shape[0]));
  // Leave the view alone when the whole route is already in it at a useful size.
  const sw = map.project(box.getSouthWest());
  const ne = map.project(box.getNorthEast());
  const { clientWidth: w, clientHeight } = map.getContainer();
  const h = clientHeight - cover;
  const inView = sw.x > 0 && ne.x < w && ne.y > 0 && sw.y < h;
  const useful = ne.x - sw.x > w * 0.35 || sw.y - ne.y > h * 0.35;
  if (!inView || !useful) fit(box, { top: 80, right: 48, bottom: 40, left: 48 });
}

/* Graduated border, as on a printed chart: each block is the same number of minutes. */

const canvas = document.getElementById('frame');
const pen = canvas.getContext('2d');

function drawFrame() {
  const { clientWidth: w, clientHeight: h } = canvas;
  const dpr = devicePixelRatio;
  if (canvas.width !== Math.round(w * dpr) || canvas.height !== Math.round(h * dpr)) {
    canvas.width = Math.round(w * dpr);
    canvas.height = Math.round(h * dpr);
  }
  pen.setTransform(dpr, 0, 0, dpr, 0, 0);
  pen.clearRect(0, 0, w, h);

  const wide = w > 700;
  const band = wide ? 20 : 7;
  const bar = wide ? 5 : 4;
  const lon = (x) => map.unproject([x, h / 2]).lng * 60;
  const lat = (y) => map.unproject([w / 2, y]).lat * 60;
  const perMinute = w / (lon(w) - lon(0));
  const step = [0.1, 0.2, 0.5, 1, 2, 5, 10, 30, 60].find((s) => s * perMinute > 34) ?? 60;

  pen.fillStyle = '#fff';
  pen.fillRect(0, 0, w, band);
  pen.fillRect(0, h - band, w, band);
  pen.fillRect(0, 0, band, h);
  pen.fillRect(w - band, 0, band, h);

  pen.fillStyle = INK;
  pen.font = '11px "M PLUS 1p", sans-serif';
  pen.textAlign = 'center';
  pen.textBaseline = 'middle';
  const name = (minutes) => {
    const rest = Math.round((minutes % 60) * 10) / 10;
    return `${Math.floor(minutes / 60 + 1e-9)}°${String(rest % 60).padStart(Number.isInteger(rest) ? 2 : 4, '0')}′`;
  };
  const clamp = (value, max) => Math.min(Math.max(value, band), max - band);

  for (let i = Math.floor(lon(0) / step); i * step < lon(w); i++) {
    const x = map.project([(i * step) / 60, map.getCenter().lat]).x;
    if (i % 2 === 0) {
      const a = clamp(x, w);
      const b = clamp(x + step * perMinute, w);
      pen.fillRect(a, band - bar, b - a, bar);
      pen.fillRect(a, h - band, b - a, bar);
    }
    if (wide && i % 5 === 0 && x > 60 && x < w - 60) {
      pen.fillText(name(i * step), x, (band - bar) / 2 + 0.5);
      pen.fillText(name(i * step), x, h - (band - bar) / 2 + 0.5);
    }
  }
  for (let i = Math.floor(lat(h) / step); i * step < lat(0); i++) {
    const at = (minutes) => map.project([map.getCenter().lng, minutes / 60]).y;
    const y = at(i * step);
    if (i % 2 === 0) {
      const a = clamp(at((i + 1) * step), h);
      const b = clamp(y, h);
      pen.fillRect(band - bar, a, bar, b - a);
      pen.fillRect(w - band, a, bar, b - a);
    }
    if (wide && i % 5 === 0 && y > 60 && y < h - 60) {
      for (const [x, turn] of [[(band - bar) / 2, -1], [w - (band - bar) / 2, 1]]) {
        pen.save();
        pen.translate(x, y);
        pen.rotate((turn * Math.PI) / 2);
        pen.fillText(name(i * step), 0, 0.5);
        pen.restore();
      }
    }
  }
  pen.strokeStyle = INK;
  pen.lineWidth = 1;
  pen.strokeRect(band - bar - 0.5, band - bar - 0.5, w - 2 * (band - bar) + 1, h - 2 * (band - bar) + 1);
  pen.strokeRect(band + 0.5, band + 0.5, w - 2 * band - 1, h - 2 * band - 1);
}
map.on('move', drawFrame);
map.on('resize', drawFrame);
drawFrame();
