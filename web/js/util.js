// Every string from the API goes through here, so it can only ever become text.
export function el(tag, props = {}, ...children) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(props)) {
    if (value === undefined || value === null || value === false) continue;
    if (key === 'class') node.className = value;
    else if (key.startsWith('on')) node.addEventListener(key.slice(2), value);
    else node.setAttribute(key, value === true ? '' : value);
  }
  node.append(...children.filter((child) => child !== null && child !== undefined));
  return node;
}

const SVG = 'http://www.w3.org/2000/svg';

export function mark(state) {
  const svg = document.createElementNS(SVG, 'svg');
  svg.setAttribute('class', `mark ${state}`);
  svg.setAttribute('aria-hidden', 'true');
  const use = document.createElementNS(SVG, 'use');
  use.setAttribute('href', `#${state}`);
  svg.append(use);
  return svg;
}

export const STATES = {
  live: 'Live',
  stale: 'Old position',
  scheduled: 'Timetable',
};

export function age(seconds) {
  if (seconds < 60) return `${Math.max(0, Math.round(seconds))} s`;
  if (seconds < 3600) return `${Math.floor(seconds / 60)} min`;
  const hours = Math.floor(seconds / 3600);
  return hours < 48 ? `${hours} h ${Math.floor((seconds % 3600) / 60)} min` : `${Math.floor(hours / 24)} days`;
}

const format = (options) => new Intl.DateTimeFormat('en-GB', { timeZone: 'Asia/Tokyo', ...options });
const CLOCK = format({ hour: '2-digit', minute: '2-digit' });
const DATE = format({ day: 'numeric', month: 'long', year: 'numeric' });
export const clock = (date) => CLOCK.format(date);
export const day = (date) => DATE.format(date);

export const routeName = (route) => route?.short_name || route?.long_name || null;

export async function getJson(url) {
  const response = await fetch(url, { signal: AbortSignal.timeout(9000) });
  if (!response.ok) throw new Error(`${url}: ${response.status}`);
  return response.json();
}
