// <kingsmint-sum question="holiday|rent|return|home">: one question, a few sliders, the answer and what it is made of.
// The language is that of the page; nothing is sent or kept.
import { mortgage, style } from './mortgage.js';

/** The return a year when all of [paid] went in at the start. */
export const yearly = (paid, now, years) => (now / paid) ** (1 / years) - 1;

/** The return a year when [paid] went in by equal sums at the start of each month. */
export function monthly(paid, now, years) {
  const n = years * 12, sum = paid / n;
  let low = -1, high = 100;
  const end = by => { let v = 0; for (let m = 0; m < n; m++) v = (v + sum) * (1 + by); return v; };
  for (let i = 0; i < 60; i++) { const by = (low + high) / 2; if (end(by) < now) low = by; else high = by; }
  return (1 + low) ** 12 - 1;
}

const years = {
  en: n => `${n} ${n === 1 ? 'year' : 'years'}`,
  sk: n => `${n} ${n === 1 ? 'rok' : n < 5 ? 'roky' : 'rokov'}`,
};

// sliders: name: [value, min, max, step, unit]; count: values → { big, unit, small, parts: [label, sum] }
const questions = {
  holiday: {
    sliders: { trip: [1590, 0, 10000, 10, 'money'], there: [340, 0, 5000, 10, 'money'], months: [12, 1, 24, 1, 'months'] },
    en: { title: 'Set aside each month', trip: 'Travel and accommodation', there: 'Spending while there', months: 'Months until you leave', all: v => `The whole holiday: ${v}`, note: 'An estimate at the prices you enter.' },
    sk: { title: 'Odkladaj každý mesiac', trip: 'Doprava a ubytovanie', there: 'Čo minieš na mieste', months: 'Mesiacov do odchodu', all: v => `Celá dovolenka: ${v}`, note: 'Odhad pri cenách, ktoré zadáš.' },
    count: ({ trip, there, months }, t, f) => ({ big: f.money((trip + there) / months), small: t.all(f.money(trip + there)), parts: [[t.trip, trip], [t.there, there]] }),
  },
  rent: {
    sliders: { rent: [480, 50, 4000, 10, 'money'], fees: [85, 0, 1500, 5, 'money'], interest: [155, 0, 2500, 5, 'money'], empty: [0, 0, 12, 1, 'months'] },
    en: { title: 'Left in a year, before tax', rent: 'Rent a month', fees: 'Fees and repairs a month', interest: 'Mortgage interest a month', empty: 'Months without a tenant', left: 'is left', of: v => `Of ${v} received in rent`, less: 'The rent does not cover the costs', costs: 'fees and repairs', bank: 'interest', note: 'Before tax. The part of the instalment that lowers your debt is not a cost, but it still leaves your account.' },
    sk: { title: 'Za rok ostane pred daňou', rent: 'Nájom za mesiac', fees: 'Poplatky a opravy za mesiac', interest: 'Úroky z hypotéky za mesiac', empty: 'Mesiace bez nájomníka', left: 'ostane', of: v => `Z prijatého nájmu ${v}`, less: 'Nájom nepokryje náklady', costs: 'poplatky a opravy', bank: 'úroky', note: 'Pred daňou. Časť splátky, ktorá znižuje dlh, nie je náklad, ale z účtu aj tak odíde.' },
    count: ({ rent, fees, interest, empty }, t, f) => {
      const all = rent * (12 - empty), left = all - 12 * (fees + interest);
      return { big: f.money(left), small: left < 0 ? t.less : t.of(f.money(all)), parts: [[t.left, Math.max(0, left)], [t.costs, 12 * fees], [t.bank, 12 * interest]] };
    },
  },
  return: {
    sliders: { paid: [15800, 100, 300000, 100, 'money'], now: [20800, 100, 600000, 100, 'money'], years: [5, 1, 30, 1, 'years'] },
    en: { title: 'A year, if you put it all in at the start', paid: 'I put in', now: 'It is worth now', years: 'I started investing', ago: v => `${v} ago`, by: v => `${v} a year, if you paid in the same sum each month`, gain: 'gain', loss: 'loss', put: 'you put in', rest: 'is left', note: 'An estimate. The exact number needs the date of each deposit and withdrawal.' },
    sk: { title: 'Ročne, ak si všetko vložil na začiatku', paid: 'Vložené peniaze', now: 'Dnešná hodnota', years: 'Začiatok investovania', ago: v => `pred ${v}`, by: v => `${v} ročne, ak si vkladal každý mesiac rovnako`, gain: 'zisk', loss: 'strata', put: 'vložené', rest: 'ostalo', note: 'Odhad. Presné číslo potrebuje dátum každého vkladu a výberu.' },
    count: ({ paid, now, years }, t, f) => ({
      big: f.percent(yearly(paid, now, years)), small: t.by(f.percent(monthly(paid, now, years))),
      parts: now < paid ? [[t.rest, now], [t.loss, paid - now]] : [[t.put, paid], [t.gain, now - paid]],
    }),
  },
  home: {
    sliders: { value: [184000, 10000, 1000000, 1000, 'money'], debt: [90000, 0, 800000, 1000, 'money'], rate: [3.4, .1, 10, .1, 'rate'], pay: [520, 50, 5000, 10, 'money'] },
    en: { title: 'Yours already', value: 'The home would sell for', debt: 'I still owe', rate: 'Interest a year', pay: 'I pay a month', mine: 'yours', bank: 'debt', under: 'You owe more than the home is worth', paid: 'All of it is yours', all: v => `All of it in about ${v}`, never: 'The instalment does not cover the interest', long: 'More than 50 years to pay off', note: 'An estimate if the rate and the instalment stay the same. The value is your guess, not an offer.' },
    sk: { title: 'Už je tvoje', value: 'Byt by sa predal za', debt: 'Ešte dlhujem', rate: 'Úrok za rok', pay: 'Mesačne platím', mine: 'tvoje', bank: 'dlh', under: 'Dlh je vyšší než hodnota bytu', paid: 'Celý byt je tvoj', all: v => `Celý bude tvoj asi o ${v}`, never: 'Splátka nepokryje ani úroky', long: 'Splácanie na viac ako 50 rokov', note: 'Odhad, ak sa úrok ani splátka nezmenia. Hodnota je tvoj odhad, nie ponuka kupca.' },
    count: ({ value, debt, rate, pay }, t, f) => {
      const months = mortgage({ debt, rate, pay }), n = months?.length;
      const small = !debt ? t.paid : debt > value ? t.under : !months ? t.never : n >= 600 ? t.long : t.all(f.years(Math.max(1, Math.round(n / 12))));
      return { big: f.money(value - debt), small, parts: [[t.mine, Math.max(0, value - debt)], [t.bank, debt]] };
    },
  },
};

const more = `
  .bar { display: flex; gap: 2px; height: 28px; margin-top: 16px; }
  .bar i { min-width: 0; background: var(--accent, #005e98); }
  .bar i:nth-child(2), .legend span:nth-child(2)::before { background: var(--sun, #ffc94f); }
  .bar i:nth-child(3), .legend span:nth-child(3)::before { background: var(--muted, #5f6368); }
`;

if (globalThis.customElements) customElements.define('kingsmint-sum', class extends HTMLElement {
  connectedCallback() {
    if (this.shadowRoot) return;
    const lang = (this.closest('[lang]')?.lang ?? '').startsWith('sk') ? 'sk' : 'en';
    const { sliders, count, [lang]: t } = questions[this.getAttribute('question')];
    const money = new Intl.NumberFormat(lang, { style: 'currency', currency: 'EUR', maximumFractionDigits: 0 });
    const percent = new Intl.NumberFormat(lang, { style: 'percent', minimumFractionDigits: 1, maximumFractionDigits: 1 });
    const f = { money: v => money.format(v), percent: v => percent.format(v), years: years[lang], months: v => `${v}`, rate: v => percent.format(v / 100) };
    // Slovak says "pred 5 rokmi" but "o 5 rokov"
    const ago = n => t.ago(lang === 'sk' ? `${n} ${n === 1 ? 'rokom' : 'rokmi'}` : f.years(n));
    const values = Object.fromEntries(Object.entries(sliders).map(([k, [v]]) => [k, v]));
    const root = this.attachShadow({ mode: 'open' });
    root.innerHTML = `<style>${style}${more}</style><div role="status"><p>${t.title}</p><strong class="big"></strong><p class="small"></p></div>
      <div class="bar" aria-hidden="true"></div><p class="legend"></p>
      ${Object.entries(sliders).map(([k, [v, min, max, step]]) => `<label><span class="row"><span>${t[k]}</span><b id="${k}"></b></span><input type="range" name="${k}" min="${min}" max="${max}" step="${step}" value="${v}"></label>`).join('')}
      <p class="note">${t.note}</p>`;
    const $ = s => root.querySelector(s);
    const draw = () => {
      const { big, small, parts } = count(values, t, f);
      $('.big').textContent = big;
      $('.small').textContent = small;
      $('.bar').innerHTML = parts.map(([, v]) => `<i style="flex: ${v} 0 0"></i>`).join('');
      $('.legend').innerHTML = parts.map(([label, v]) => `<span>${label} ${f.money(v)}</span>`).join('');
      for (const k in values) {
        const text = k === 'years' ? ago(values[k]) : f[sliders[k][4]](values[k]);
        $('#' + k).textContent = text;
        $(`[name=${k}]`).setAttribute('aria-valuetext', text);
      }
    };
    root.addEventListener('input', e => { values[e.target.name] = +e.target.value; draw(); });
    draw();
  }
});
