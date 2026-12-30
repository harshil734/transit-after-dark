const $ = id => document.getElementById(id);

function el(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
}

function bars(target, rows, max) {
  for (const [name, value, range] of rows) {
    const row = el('div', 'bar'), track = el('div', 'track');
    const fill = el('div', 'fill'), label = el('div', 'value', `${Math.round(value)}%`);
    fill.style.width = label.style.left = `${value / max * 100}%`;
    track.append(fill, label);
    row.title = `${value}%` + (range ? `, 95% interval ${range[0]} to ${range[1]}%` : '');
    row.append(el('div', '', name), track);
    target.append(row);
  }
}

function alertRule({ alerts, violent }) {
  const form = $('rule');
  const dots = Array.from({ length: 100 }, () => $('rides').appendChild(el('i')));
  // Lit dots are spread out because alerts aren't concentrated in one block of rides
  const order = dots.map((_, i) => dots[i * 37 % 100]);
  function draw() {
    const { calls, radius, window: minutes } = Object.fromEntries(new FormData(form));
    const [share, low, high] = alerts[calls][`${radius} m, ${minutes} min`].map(v => v * 100);
    order.forEach((dot, i) => dot.classList.toggle('on', i < Math.round(share)));
    const wireframe = radius === '120' && minutes === '30';
    $('rate').textContent = `${share.toFixed(1)}% of rides, or about 1 in ${Math.round(100 / share)} (95% interval ${low.toFixed(1)} to ${high.toFixed(1)}%).`
      + (wireframe ? ` Police closed ${Math.round(violent[calls] * 100)}% of these calls as violence or a weapon.` : '');
    $('rides').setAttribute('aria-label', `${Math.round(share)} of 100 rides get an alert`);
  }
  form.addEventListener('change', draw);
  draw();
}

function lateChart(rows) {
  const box = $('late'), W = 560, H = 300, left = 34, right = 122, top = 14, bottom = 46, max = 16;
  const x = m => left + m / 10 * (W - left - right), y = v => top + (1 - v / max) * (H - top - bottom);
  const path = k => rows.map((r, i) => `${i ? 'L' : 'M'}${x(r[0])} ${y(r[k])}`).join('');
  const dots = (k, color) => rows.map(r => `<circle cx="${x(r[0])}" cy="${y(r[k])}" r="4.5" fill="${color}" stroke="#fff" stroke-width="2"/>`).join('');
  const last = rows.at(-1);
  box.innerHTML = `<svg viewBox="0 0 ${W} ${H}" role="img" aria-label="${rows.map(r => `First bus ${r[0]} minutes late: fastest route waits ${r[1]}, less-waiting route waits ${r[2]} minutes.`).join(' ')}">
    ${[0, 5, 10, 15].map(v => `<path d="M${left} ${y(v)}H${W - right}" stroke="#d5d9e0"/><text x="${left - 9}" y="${y(v) + 5}" text-anchor="end">${v}</text>`).join('')}
    ${rows.map(r => `<text x="${x(r[0])}" y="${H - 23}" text-anchor="middle">${r[0] || 'On time'}</text>`).join('')}
    <text x="${x(5)}" y="${H - 2}" text-anchor="middle">Minutes the first bus is late</text>
    <path d="${path(1)}" fill="none" stroke="#2456c7" stroke-width="2.5"/><path d="${path(2)}" fill="none" stroke="#c96a00" stroke-width="2.5"/>
    ${dots(1, '#2456c7')}${dots(2, '#c96a00')}
    <text class="label" x="${x(10) + 13}" y="${y(last[1]) + 5}">Fastest</text><text class="label" x="${x(10) + 13}" y="${y(last[2]) + 5}">Less waiting</text>
    <path class="cross" stroke="#12161f" stroke-dasharray="3 3" hidden/></svg>`;
  const svg = box.firstChild, cross = svg.querySelector('.cross'), tip = box.appendChild(el('div', 'tip'));
  const hide = () => { tip.hidden = true; cross.setAttribute('visibility', 'hidden'); };
  svg.addEventListener('pointermove', event => {
    const area = svg.getBoundingClientRect(), scale = area.width / W, at = (event.clientX - area.left) / scale;
    const row = rows.reduce((a, b) => Math.abs(x(b[0]) - at) < Math.abs(x(a[0]) - at) ? b : a);
    cross.setAttribute('d', `M${x(row[0])} ${top}V${H - bottom}`);
    cross.setAttribute('visibility', 'visible');
    tip.replaceChildren(`Fastest: ${row[1]} min`, el('br'), `Less waiting: ${row[2]} min`);
    tip.hidden = false;
    tip.style.left = `${Math.max(80, x(row[0]) * scale)}px`;
    tip.style.top = `${(Math.min(y(row[1]), y(row[2])) - 12) * scale}px`;
  });
  svg.addEventListener('pointerleave', hide);
  hide();
}

const seconds = clock => clock.split(':').reduce((total, part) => total * 60 + +part, 0);
const between = (a, b) => (seconds(b) - seconds(a) + 86400) % 86400;
function time(clock) {
  const [h, m] = clock.split(':').map(Number);
  return `${h % 12 || 12}:${String(m).padStart(2, '0')} ${h < 12 ? 'AM' : 'PM'}`;
}
const place = name => name.replace(/ - Bay \d+$/, '');
const vehicle = route => route.endsWith('Line') && /^\d/.test(route) ? 'train' : 'bus';

function strip(plan) {
  const node = el('div', 'strip'), [first, second] = plan.legs;
  const parts = [['walk', between(plan.leave, first.board.time)], ['ride', between(first.board.time, first.alight.time), first.route]];
  if (second) parts.push(['walk', plan.transfer_walk_min * 60], ['wait', plan.transfer_wait_min * 60, `${Math.round(plan.transfer_wait_min)} min`],
    ['ride', between(second.board.time, second.alight.time), second.route]);
  parts.push(['walk', between(plan.legs.at(-1).alight.time, plan.arrive)]);
  for (const [kind, length, text = ''] of parts) {
    if (!length) continue;
    const part = el('span', kind, length > 100 ? text : '');
    part.style.flex = `${length} 0 0`;
    node.append(part);
  }
  node.setAttribute('aria-hidden', 'true');
  return node;
}

function steps(plan) {
  const list = el('ol', 'steps');
  const add = (clock, text) => {
    const item = el('li');
    item.append(el('time', '', time(clock)), el('span', '', text));
    list.append(item);
  };
  for (const { route, board, alight } of plan.legs) {
    add(board.time, `Board the ${route} at ${place(board.name)}`);
    add(alight.time, `Get off at ${place(alight.name)}`);
  }
  add(plan.arrive, 'Arrive');
  return list;
}

const minutes = (a, b) => Math.round(between(a, b) / 60);

function missed({ legs, if_missed: next }) {
  const route = legs[1].route;
  return next ? `If you miss the ${route}, the next one is ${Math.round(next.wait_min)} min later.`
    : `If you miss the ${route}, no later bus tonight gets you there from that stop.`;
}

function notice(trip, show) {
  const { fastest, leave_later: later, least_wait: other } = trip, second = fastest.legs[1], box = el('div', 'warning');
  const swap = (text, plan) => {
    const button = el('button', 'swap', text);
    button.type = 'button';
    button.addEventListener('click', () => show(plan));
    box.append(button);
  };
  const cut = plan => Math.round(plan.transfer_wait_min);
  box.append(el('p', 'big', `${cut(fastest)} min wait at ${place(second.board.name)}`));
  if (later) {
    box.append(el('p', '', `Leave at ${time(later.leave)} instead and the wait drops to ${cut(later)} min. You still arrive at ${time(later.arrive)}.`), el('p', '', missed(later)));
    swap(`Leave at ${time(later.leave)}`, later);
  } else if (other.legs.length === 1) {
    const [ride] = other.legs, walk = minutes(ride.alight.time, other.arrive);
    box.append(el('p', '', `The ${ride.route} goes there without a transfer. It leaves at ${time(ride.board.time)} and gets you there ${minutes(fastest.arrive, other.arrive)} min later, including a ${walk} min walk at the end.`));
    swap(`Take the ${ride.route} instead`, other);
  } else if (fastest.transfer_wait_min - other.transfer_wait_min >= 5) {
    box.append(el('p', '', `The ${other.legs[1].route} would cut that to ${cut(other)} min, but it’s easy to miss, and then you’d wait ${Math.round(other.if_missed.wait_min)} min.`), el('p', '', missed(fastest)));
  } else {
    box.append(el('p', '', 'No better route found around this time.'), el('p', '', missed(fastest)));
  }
  return box;
}

function show(trip, plan) {
  const times = el('div', 'times');
  times.append(`${time(plan.leave)} to ${time(plan.arrive)}`, el('small', '', `${Math.round(between(plan.leave, plan.arrive) / 60)} min`));
  $('trip').replaceChildren(el('p', 'route', `${place(trip.origin.name)} to ${place(trip.destination.name)}`), times, strip(plan));
  if (plan === trip.fastest) $('trip').append(notice(trip, other => show(trip, other)));
  else {
    const back = el('button', 'swap', 'Back to the fastest route');
    back.addEventListener('click', () => show(trip, trip.fastest));
    $('trip').append(back);
  }
  $('trip').append(steps(plan));
}

function prototype(trips) {
  const buttons = trips.map(trip => {
    const button = el('button', '', trip.note);
    button.type = 'button';
    button.addEventListener('click', () => choose(trip));
    $('pick').append(button);
    return button;
  });
  function choose(trip) {
    buttons.forEach((button, i) => button.setAttribute('aria-pressed', trips[i] === trip));
    show(trip, trip.fastest);
  }
  choose(trips[0]);
}

fetch('data.json').then(response => response.json()).then(data => {
  bars($('hidden'), data.hidden, 100);
  bars($('flagged'), data.flagged, 50);
  bars($('fixes'), data.fixes, 100);
  alertRule(data);
  lateChart(data.late);
  prototype(data.trips);
});
