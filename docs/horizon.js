// <kingsmint-horizon question="reserve"> and <kingsmint-horizon question="independence">: how long one's savings last without
// an income, and from which year they are enough. The language is that of the page; nothing is sent or kept.
// The phone app has the same two charts: a change of the count there belongs here too.
const assumed = { return: 6, inflation: 2.5, draw: 3.5, reserve: 6 }, last = 720, longest = 360;

/** The money by months in today's prices: with savings until the income stops at [stop] (null: when it is enough), then down. */
export function horizon({ have, spend, save = 0 }, stop = null) {
  const inflation = 1 + assumed.inflation / 100, real = (1 + assumed.return / 100) / inflation;
  const reserve = assumed.reserve * spend, goal = (spend * 12) / (assumed.draw / 100);
  const run = (growth, prices) => {
    const up = growth ** (1 / 12), down = (1 / prices) ** (1 / 12), months = [];
    let cash = Math.min(have, reserve), invested = have - cash, free = null;
    for (let m = 0; m <= last; m++) {
      months.push([cash, invested]);
      if (free === null && invested + Math.max(0, cash - reserve) >= goal) free = m;
      cash *= down;
      invested *= up;
      const kept = Math.min(save, Math.max(0, reserve - cash));
      cash += kept;
      invested += save - kept;
    }
    return { months, free, up, down };
  };
  const grown = run(real, inflation), plain = run(1, 1), at = stop ?? grown.free ?? last;
  const line = ({ months, up, down }) => {
    const path = months.slice(0, at + 1).map(([c, i]) => c + i);
    let [cash, invested] = months[at];
    for (let m = 0; m < longest; m++) {
      const all = cash + invested;
      if (all < spend) return [path, m + Math.max(0, all) / spend];
      const kept = Math.min(Math.max(0, cash), spend);
      cash = (cash - kept) * down;
      invested = (invested - spend + kept) * up;
      path.push(cash + invested);
    }
    return [path, longest];
  };
  const [path, lasts] = line(grown), [flat, flatLasts] = line(plain);
  return { free: grown.free, stop: at, lasts, path, plain: flat, plainLasts: flatLasts };
}

const texts = {
  en: {
    have: 'I have put aside', spend: 'I spend a month', save: 'I save a month',
    lasts: 'Without an income you last about', exact: 'Without an income you last',
    example: 'An example. Move a slider.', grows: 'In this estimate the money still grows',
    holds: 'In this estimate it does not run out by then', nothing: 'No reserve yet', gone: y => `The money runs out in ${y}`,
    enough: 'Your own savings will be enough', enoughNow: 'Your own savings are enough', enoughFrom: 'Your own savings will be enough from',
    never: 'Not yet', neverNote: 'With these numbers not even in 60 years', now: 'Already', nowNote: 'What you have is enough',
    in: n => `in about ${n} ${n === 1 ? 'year' : 'years'}`, today: 'today', adds: 'what investing adds', chart: 'Chart of your money over time',
    short: 'less than a month', months: n => `${n} ${n === 1 ? 'month' : 'months'}`, years: n => `${number('en', n)} ${n === 1 ? 'year' : 'years'}`,
    most: '30+ years', mo: 'mo.',
    note: (r, i) => `An estimate in today’s prices, not a promise. Of the money, 6 months of spending are in the bank, the rest is invested: ${r} a year at an inflation of ${i}. It does not count a pension.`,
  },
  sk: {
    have: 'Mám odložené', spend: 'Mesačne míňam', save: 'Mesačne odložím',
    lasts: 'Vydržíš bez príjmu asi', exact: 'Vydržíš bez príjmu',
    example: 'Príklad. Potiahni posuvník.', grows: 'V tomto odhade ešte pribúdajú',
    holds: 'V tomto odhade sa dovtedy neminú', nothing: 'Zatiaľ bez rezervy', gone: y => `Peniaze sa minú v roku ${y}`,
    enough: 'Vlastné úspory ti budú stačiť', enoughNow: 'Vlastné úspory ti stačia', enoughFrom: 'Vlastné úspory ti budú stačiť od roku',
    never: 'Zatiaľ nie', neverNote: 'S týmito číslami ani o 60 rokov', now: 'Už teraz', nowNote: 'Stačí to, čo máš',
    in: n => `asi o ${n} ${n === 1 ? 'rok' : n < 5 ? 'roky' : 'rokov'}`, today: 'dnes', adds: 'čo pridá investovanie', chart: 'Graf tvojich peňazí v čase',
    short: 'menej ako mesiac', months: n => `${n} ${n === 1 ? 'mesiac' : n > 1 && n < 5 ? 'mesiace' : 'mesiacov'}`,
    years: n => `${number('sk', n)} ${n === 1 ? 'rok' : n % 1 ? 'roka' : n < 5 ? 'roky' : 'rokov'}`,
    most: '30+ rokov', mo: 'mes.',
    note: (r, i) => `Odhad v dnešných cenách, nie sľub. Výdavky na 6 mes. sú na účte, zvyšok je investovaný: ${r} ročne pri inflácii ${i}. Dôchodok nepočíta.`,
  },
};
const number = (lang, n) => new Intl.NumberFormat(lang).format(n);

function lasting(t, months) {
  if (months >= longest) return t.most;
  if (months > 0 && months < 1) return t.short;
  if (months < 24) return t.months(Math.round(months));
  const years = months / 12;
  return t.years(years < 5 ? Math.round(years * 2) / 2 : Math.round(years));
}

// a logarithmic slider: small amounts can be set as finely as large ones
const scales = { have: [0, 1e7, 5000], save: [0, 50000, 500], spend: [300, 50000, 300] };
const place = (k, v) => { const [a, b, c] = scales[k]; return Math.log(1 + (v - a) / c) / Math.log(1 + (b - a) / c); };
const amount = (k, p) => {
  const [a, b, c] = scales[k], v = a + c * ((1 + (b - a) / c) ** p - 1);
  const by = v < 5e3 ? 50 : v < 1e4 ? 100 : v < 5e4 ? 500 : v < 1e5 ? 1e3 : v < 5e5 ? 5e3 : v < 1e6 ? 1e4 : 5e4;
  return Math.min(Math.round(v / by) * by, b);
};
const nice = v => { const e = 10 ** Math.floor(Math.log10(v)); return [1, 1.5, 2, 3, 4, 5, 6, 8, 10].find(x => x * e >= v * (1 - 1e-9)) * e; };
const spans = [12, 24, 36, 60, 120, 180, 240, 360, 480, 600, 720, 960, 1200, 1440];

const style = `
  :host { display: block; color: var(--fg, #1d1d1f); font: inherit; }
  .box { display: grid; gap: 8px 40px; }
  .question { margin: 0; font-size: 17px; }
  .big { display: block; margin: 0; font-size: clamp(40px, 11vw, 64px); line-height: 1.1; font-weight: 700; letter-spacing: -.02em; white-space: nowrap; }
  .small, .note, .legend { color: var(--muted, #5f6368); font-size: 15px; margin: 0; }
  .note { font-size: 13px; margin-top: 8px; }
  svg { display: block; width: 100%; height: 220px; margin-top: 12px; overflow: visible; font-size: 12px; font-variant-numeric: tabular-nums; }
  svg text { fill: var(--muted, #5f6368); }
  .grid { stroke: var(--line, #e4e1d8); }
  .plain { fill: color-mix(in srgb, var(--muted, #5f6368) 30%, var(--bg, #fbfaf7)); }
  .adds { fill: color-mix(in srgb, var(--accent, #005e98) 40%, var(--bg, #fbfaf7)); }
  .path { fill: none; stroke: var(--accent, #005e98); stroke-width: 3; stroke-linejoin: round; }
  .gone { fill: #c5372c; }
  .free { fill: var(--accent, #005e98); }
  svg text.year { fill: var(--accent, #005e98); font-weight: 700; }
  .legend { display: flex; align-items: center; gap: 8px; font-size: 13px; min-height: 20px; }
  .legend[data-off] { visibility: hidden; }
  .legend::before { content: ""; width: 12px; height: 12px; background: color-mix(in srgb, var(--accent, #005e98) 40%, var(--bg, #fbfaf7)); }
  label { display: block; margin-top: 12px; }
  .row { display: flex; justify-content: space-between; gap: 12px; }
  .row b { font-variant-numeric: tabular-nums; }
  input { width: 100%; height: 32px; margin: 0; accent-color: var(--accent, #005e98); touch-action: pan-y; }
`;

if (globalThis.customElements) customElements.define('kingsmint-horizon', class extends HTMLElement {
  connectedCallback() {
    if (this.shadowRoot) return;
    const lang = (this.closest('[lang]')?.lang ?? '').startsWith('sk') ? 'sk' : 'en', t = texts[lang];
    const later = this.getAttribute('question') === 'independence', currency = this.getAttribute('currency') ?? 'EUR';
    const money = new Intl.NumberFormat(lang, { style: 'currency', currency, maximumFractionDigits: 0 });
    const axis = new Intl.NumberFormat(lang, { style: 'currency', currency, notation: 'compact', maximumFractionDigits: 1, minimumFractionDigits: 0 });
    const percent = n => new Intl.NumberFormat(lang, { style: 'percent', maximumFractionDigits: 1 }).format(n / 100);
    const values = { have: 15000, spend: 1800, ...(later && { save: 500 }) };
    const root = this.attachShadow({ mode: 'open' });
    root.innerHTML = `<style>${style}</style><div class="box"><div role="status"><p class="question"></p><strong class="big"></strong><p class="small"></p></div>
      <div><svg role="img"></svg><p class="legend">${t.adds}</p></div>
      <div>${Object.keys(values).map(k => `<label><span class="row"><span>${t[k]}</span><b id="${k}"></b></span><input type="range" name="${k}" min="0" max="250" value="${place(k, values[k]) * 250}"></label>`).join('')}</div>
      <p class="note">${t.note(percent(assumed.return), percent(assumed.inflation))}</p></div>`;
    const $ = s => root.querySelector(s), svg = $('svg'), start = new Date();
    const year = m => new Date(start.getFullYear(), start.getMonth() + Math.floor(m), 1).getFullYear();
    let touched = false, dragging = false, room = [0, 0];

    const draw = () => {
      const h = horizon(values, later ? null : 0), whole = h.lasts >= longest, never = later && h.free === null;
      const [question, big, small] = !later
        ? [whole || h.lasts < 1 ? t.exact : t.lasts, lasting(t, h.lasts),
           whole ? (h.path.at(-1) > h.path[0] ? t.grows : t.holds) : h.lasts === 0 ? t.nothing : t.gone(year(h.lasts))]
        : never ? [t.enough, t.never, t.neverNote] : h.free === 0 ? [t.enoughNow, t.now, t.nowNote]
        : [t.enoughFrom, `${year(h.free)}`, t.in(Math.max(1, Math.round(h.free / 12)))];
      $('.question').textContent = question;
      $('.big').textContent = big;
      $('.small').textContent = touched ? small : t.example;
      for (const k in values) {
        const text = money.format(values[k]);
        $('#' + k).textContent = text;
        $(`[name=${k}]`).setAttribute('aria-valuetext', text);
      }
      svg.setAttribute('aria-label', `${t.chart}: ${question} ${big}. ${small}`);

      // under a finger the scale only grows: the line moves, not the axes
      const far = Math.max(h.stop + h.lasts, (h.free ?? 0) * 1.05);
      const months = never ? last : whole ? Math.max(h.stop, (h.free ?? 0) * later - longest / 2) + longest : spans.find(x => x >= far * 1.1) ?? 1440;
      const top = nice(Math.max(1000, ...h.path.slice(0, months + 1)));
      room = dragging ? [Math.max(room[0], months), Math.max(room[1], top)] : [months, top];
      const [right, most] = room, W = svg.clientWidth, H = svg.clientHeight;
      if (!W) return;
      const marks = [0, .5, 1].map(p => axis.format(most * p)), left = Math.max(...marks.map(m => m.length)) * 7.4 + 10, bottom = H - 24, head = 8;
      const x = m => left + (m / right) * (W - left - 8), y = v => bottom - (v / most) * (bottom - head);
      const end = Math.min(right, h.path.length - 1), gone = whole || never ? null : h.stop + h.lasts;
      const line = of => {
        const points = [];
        for (let m = 0; m <= end; m++) if (of(m) !== null) points.push(`${x(m).toFixed(1)},${y(of(m)).toFixed(1)}`);
        return points;
      };
      const plain = m => (m < h.plain.length ? Math.min(h.plain[m], h.path[m]) : 0), path = line(m => h.path[m]);
      if (gone !== null) path.push(`${x(gone).toFixed(1)},${bottom}`);
      const under = points => `${x(0)},${bottom} ${points.join(' ')} ${points.at(-1).split(',')[0]},${bottom}`;
      let adds = 0;
      for (let m = 0; m <= end; m++) adds = Math.max(adds, h.path[m] - plain(m));
      $('.legend').toggleAttribute('data-off', adds <= most * .02);
      const label = m => (right > 24 ? year(m) : `${m} ${t.mo}`), names = [], taken = [];
      const name = (text, m, kind = '') => {
        const w = `${text}`.length * 7, at = Math.min(Math.max(x(m) - w / 2, 0), W - w);
        if (taken.some(([a, b]) => at < b + 8 && at + w + 8 > a)) return;
        taken.push([at, at + w]);
        names.push(`<text class="${kind}" x="${at + w / 2}" y="${H - 4}" text-anchor="middle">${text}</text>`);
      };
      const free = later && h.free !== null && h.free <= right ? h.free : null;
      if (free !== null) name(free === 0 ? t.today : year(free), free, 'year');
      name(t.today, 0);
      name(label(right), right);
      name(label(right >> 1), right >> 1);
      svg.innerHTML = marks.map((m, i) => `<line class="grid" x1="${left}" x2="${W - 8}" y1="${y(most * i / 2)}" y2="${y(most * i / 2)}"/><text x="${left - 8}" y="${y(most * i / 2) + 4}" text-anchor="end">${m}</text>`).join('')
        + `<polygon class="adds" points="${under(path)}"/><polygon class="plain" points="${under(line(plain))}"/><polyline class="path" points="${path.join(' ')}"/>`
        + (gone !== null && gone <= right ? `<circle class="gone" cx="${x(gone)}" cy="${bottom}" r="6"/>` : '')
        + (free !== null ? `<path class="free" d="M${x(free)} ${bottom + 1}l6 8h-12z"/>` : '') + names.join('');
    };
    root.addEventListener('input', e => {
      touched = dragging = true;
      values[e.target.name] = amount(e.target.name, e.target.value / 250);
      draw();
    });
    root.addEventListener('change', () => { dragging = false; draw(); });
    new ResizeObserver(draw).observe(svg);
    draw();
  }
});
