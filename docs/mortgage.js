// <kingsmint-mortgage>: how much of a mortgage instalment is interest, now and until the end. The language is that of the
// page; nothing is sent or kept. Interest is counted by months, a bank counts days.
const most = 600;

/** The instalments until the debt is paid as [interest, principal]; null when [pay] does not cover the interest. */
export function mortgage({ debt, rate, pay }) {
  const by = rate / 100 / 12, months = [];
  if (pay <= debt * by) return null;
  for (let left = debt; left > .005 && months.length < most;) {
    const interest = left * by, principal = Math.min(pay - interest, left);
    months.push([interest, principal]);
    left -= principal;
  }
  return months;
}

const texts = {
  en: {
    debt: 'I still owe', rate: 'Interest a year', pay: 'I pay a month', now: 'Interest in your next instalment', of: v => `of ${v}`,
    example: 'An example. Move a slider.', rest: v => `Until the end you pay ${v} in interest`, short: 'The instalment does not cover the interest', long: 'More than 50 years to pay off',
    interest: 'interest for the bank', principal: 'lowers the debt', today: 'today', year: n => `in ${n} ${n === 1 ? 'year' : 'years'}`, month: n => `in ${n} mo.`, chart: 'Interest and principal in the instalment over time',
    note: 'An estimate if the rate and the instalment stay the same. A bank counts by days, so its sum differs a little.',
  },
  sk: {
    debt: 'Ešte dlhujem', rate: 'Úrok za rok', pay: 'Mesačne platím', now: 'Úroky v najbližšej splátke', of: v => `z ${v}`,
    example: 'Príklad. Potiahni posuvník.', rest: v => `Do konca zaplatíš na úrokoch ${v}`, short: 'Splátka nepokryje ani úroky', long: 'Splácanie na viac ako 50 rokov',
    interest: 'úroky pre banku', principal: 'zníži dlh', today: 'dnes', year: n => `o ${n} ${n === 1 ? 'rok' : n < 5 ? 'roky' : 'rokov'}`, month: n => `o ${n} mes.`, chart: 'Úroky a splatený dlh v splátke v čase',
    note: 'Odhad, ak sa úrok ani splátka nezmenia. Banka ráta podľa dní, preto sa jej suma trochu líši.',
  },
};
const scales = { debt: [1000, 500000, 1000], rate: [.1, 10, .1], pay: [50, 4000, 10] };

/** The look shared by the calculators. */
export const style = `
  :host { display: block; color: var(--fg, #1d1d1f); font: inherit; }
  p { margin: 0; }
  .big { display: block; font-size: clamp(40px, 11vw, 64px); line-height: 1.1; font-weight: 700; letter-spacing: -.02em; white-space: nowrap; }
  .big small { font-size: .45em; font-weight: 600; letter-spacing: 0; color: var(--muted, #5f6368); }
  .small, .note, .legend { color: var(--muted, #5f6368); font-size: 15px; }
  .note { font-size: 13px; margin-top: 16px; }
  svg { display: block; width: 100%; height: 190px; margin-top: 16px; font-size: 12px; }
  svg text { fill: var(--muted, #5f6368); }
  .interest { fill: var(--sun, #ffc94f); }
  .principal { fill: var(--accent, #005e98); }
  .legend { display: flex; flex-wrap: wrap; gap: 4px 20px; font-size: 13px; margin-top: 6px; }
  .legend span::before { content: ""; display: inline-block; width: 12px; height: 12px; margin-right: 8px; vertical-align: -1px; background: var(--accent, #005e98); }
  .legend .bank::before { background: var(--sun, #ffc94f); }
  label { display: block; margin-top: 12px; }
  .row { display: flex; justify-content: space-between; gap: 12px; }
  .row b { font-variant-numeric: tabular-nums; }
  input { width: 100%; height: 32px; margin: 0; accent-color: var(--accent, #005e98); touch-action: pan-y; }
`;

if (globalThis.customElements) customElements.define('kingsmint-mortgage', class extends HTMLElement {
  connectedCallback() {
    if (this.shadowRoot) return;
    const lang = (this.closest('[lang]')?.lang ?? '').startsWith('sk') ? 'sk' : 'en', t = texts[lang];
    const money = new Intl.NumberFormat(lang, { style: 'currency', currency: 'EUR', maximumFractionDigits: 0 });
    const percent = new Intl.NumberFormat(lang, { style: 'percent', minimumFractionDigits: 1 });
    const values = { debt: 90000, rate: 3.4, pay: 520 };
    const root = this.attachShadow({ mode: 'open' });
    root.innerHTML = `<style>${style}</style><div role="status"><p>${t.now}</p><strong class="big"></strong><p class="small"></p></div>
      <svg role="img"></svg><p class="legend"><span class="bank">${t.interest}</span><span>${t.principal}</span></p>
      ${Object.entries(scales).map(([k, [min, max, step]]) => `<label><span class="row"><span>${t[k]}</span><b id="${k}"></b></span><input type="range" name="${k}" min="${min}" max="${max}" step="${step}" value="${values[k]}"></label>`).join('')}
      <p class="note">${t.note}</p>`;
    const $ = s => root.querySelector(s), svg = $('svg');
    let touched = false;

    const draw = () => {
      const months = mortgage(values), interest = values.debt * values.rate / 1200, long = months?.length >= most;
      $('.big').innerHTML = `${money.format(interest)} <small>${t.of(money.format(values.pay))}</small>`;
      const rest = !months ? t.short : long ? t.long : t.rest(money.format(months.reduce((sum, [i]) => sum + i, 0)));
      $('.small').textContent = touched ? rest : t.example;
      for (const k in values) {
        const text = k === 'rate' ? percent.format(values[k] / 100) : money.format(values[k]);
        $('#' + k).textContent = text;
        $(`[name=${k}]`).setAttribute('aria-valuetext', text);
      }
      svg.setAttribute('aria-label', `${t.chart}. ${rest}`);
      const W = svg.clientWidth, H = svg.clientHeight - 22;
      if (!W) return;
      // each instalment is a full column: the interest above, what lowers the debt under it
      const n = months?.length ?? 1, top = months ? months.map(([i, p], m) => `${(m / Math.max(1, n - 1) * W).toFixed(1)},${(i / (i + p) * H).toFixed(1)}`) : [`0,${H}`, `${W},${H}`];
      const end = !months || long ? '' : n < 24 ? t.month(n) : t.year(Math.round(n / 12));
      svg.innerHTML = `<rect class="interest" width="${W}" height="${H}"/><polygon class="principal" points="0,${H} ${top.join(' ')} ${W},${H}"/>
        <text x="0" y="${H + 17}">${t.today}</text><text x="${W}" y="${H + 17}" text-anchor="end">${end}</text>`;
    };
    root.addEventListener('input', e => { touched = true; values[e.target.name] = +e.target.value; draw(); });
    new ResizeObserver(draw).observe(svg);
    draw();
  }
});
