// Budget, la tête de l'écran : le reste à dépenser RÉEL (soldes des comptes de dépense moins ce
// qui doit encore en sortir) et ce qu'il laisse par jour, l'écart au budget (PRÉVU : cibles −
// dépensé) nommé comme tel, la courbe du dépensé cumulé face au budget et au mois d'avant, puis
// une seule carte d'action. Les chiffres viennent du serveur (/finance/budget : spendable,
// rest_to_live, daily, prev_daily ; /finance/budget/upcoming) : ici on met en mots et on dessine.
import { MOIS, base, monthName, units } from "../../format.js";
import { esc, ibox, ic, m0, n0, pref, setPref } from "../../ui.js";
import { store } from "../../store.js";

export const UNCAT = "a-categoriser";
export const LABEL = "Reste à dépenser";
const u = (m) => (m ? units(m) : 0);
const P = store.params;
const iso = () => new Date().toISOString().slice(0, 10);
export const dayMonth = (d) => `${Number(d.slice(8, 10))} ${MOIS[Number(d.slice(5, 7)) - 1]}`;

// des écritures en devise sans change ce jour-là : laissées de côté par le serveur, dites ici
function missingFx(items) {
  if (!items.length) return "";
  const n = items.reduce((t, x) => t + x.count, 0);
  const ccys = [...new Set(items.map((x) => x.currency))].join(", ");
  return `<div class="status warn">${ic("alert")}<span>${n} écriture${n > 1 ? "s" : ""} en ${esc(ccys)} sans taux de change ce jour-là :
    pas comptée${n > 1 ? "s" : ""} ici tant que le cours manque.</span></div>`;
}

// le trait du haut de la courbe : le budget du mois (somme des cibles, hors suivies à l'année),
// sur la même base que le dépensé et la projection
export function ceiling(_b, m) {
  return m.T != null ? { v: m.T, label: "Budget" } : null;
}

// l'écart au budget, en mots : « 230 sous le budget », « dépassé de 120 »
export function gapText(m) {
  if (m.rest == null) return "";
  return m.rest >= 0 ? `${m0(m.rest)} ${base()} sous le budget` : `budget dépassé de ${m0(-m.rest)} ${base()}`;
}

// --- la courbe du mois -------------------------------------------------------------------------

function curve(b, m) {
  const d = b.daily || [], p = b.prev_daily || [];
  if (!d.length) return "";
  const N = Math.max(2, Math.round((Date.parse(b.end) - Date.parse(b.start)) / 864e5));
  const W = 343, H = 104, top = 6, bot = 16;
  const cap = ceiling(b, m), T = cap ? cap.v : null, proj = m.projection;
  const mx = (Math.max(T || 0, proj || 0, ...d.map((x) => x / 100), ...p.map((x) => x / 100)) * 1.08) || 1;
  const X = (i) => (i / (N - 1)) * (W - 2) + 1;
  const Y = (v) => top + (1 - v / mx) * (H - top - bot);
  const path = (arr) => arr.map((v, i) => `${i ? "L" : "M"}${X(i).toFixed(1)},${Y(v / 100).toFixed(1)}`).join("");
  const li = d.length - 1, lv = d[li] / 100, over = T != null && lv > T;
  let s = "";
  if (T != null) s += `<defs><clipPath id="bcOv"><rect x="0" y="0" width="${W}" height="${Y(T).toFixed(1)}"/></clipPath></defs>`;
  if (p.length) s += `<path class="bc-prev" d="${path(p.slice(0, N))}"/>`;
  if (T != null) {
    const y = Y(T).toFixed(1);
    s += `<line class="bc-goal" x1="0" x2="${W}" y1="${y}" y2="${y}"/><text class="bc-glab money" x="${W - 2}" y="${(Y(T) - 4).toFixed(1)}" text-anchor="end">${cap.label} ${n0(T)}</text>`;
  }
  if (m.current && proj != null && li < N - 1) {
    const seg = `M${X(li).toFixed(1)},${Y(lv).toFixed(1)}L${X(N - 1).toFixed(1)},${Y(proj).toFixed(1)}`;
    s += `<path class="bc-proj" d="${seg}"/>${T != null && proj > T ? `<path class="bc-proj over" clip-path="url(#bcOv)" d="${seg}"/>` : ""}`;
  }
  s += `<path class="bc-now" d="${path(d)}"/>${over ? `<path class="bc-now over" clip-path="url(#bcOv)" d="${path(d)}"/>` : ""}`;
  s += `<circle class="bc-dot${over ? " over" : ""}" cx="${X(li).toFixed(1)}" cy="${Y(lv).toFixed(1)}" r="3.5"/>`;
  const f = new Date(`${b.start}T00:00:00Z`), e = new Date(Date.parse(`${b.end}T00:00:00Z`) - 864e5);
  s += `<text class="bc-ax" x="1" y="${H - 2}">${f.getUTCDate()} ${MOIS[f.getUTCMonth()]}</text>`;
  s += `<text class="bc-ax" x="${W - 1}" y="${H - 2}" text-anchor="end">${e.getUTCDate()} ${MOIS[e.getUTCMonth()]}</text>`;
  const prev = p.length ? monthName(prevMonth(b.month)).split(" ")[0] : "";
  const label = `Dépenses cumulées du mois : ${n0(lv)} ${base()} à ce jour${T != null ? `, ${cap.label.toLowerCase()} ${n0(T)}` : ""}${proj != null && m.current ? `, projection ${n0(proj)}` : ""}`;
  return `<svg class="bcurve" viewBox="0 0 ${W} ${H}" role="img" aria-label="${label}">${s}</svg>
    <div class="bc-leg"><span><i class="k now"></i>Ce mois</span>${prev ? `<span><i class="k prev"></i>${esc(prev)}</span>` : ""}${m.current && proj != null ?
      `<span><i class="k proj"></i>Projection ${m0(proj)}</span>` : ""}</div>`;
}

export function prevMonth(month) {
  const [y, mo] = month.split("-").map(Number);
  const d = new Date(Date.UTC(y, mo - 2, 1));
  return `${d.getUTCFullYear()}-${String(d.getUTCMonth() + 1).padStart(2, "0")}`;
}

// --- la tête -----------------------------------------------------------------------------------

export function hero(b, m) {
  const real = b.spendable;
  const when = !m.current ? "clos" : m.daysLeft < 1 ? "Dernier jour" : `${m.daysLeft} jour${m.daysLeft > 1 ? "s" : ""} restant${m.daysLeft > 1 ? "s" : ""}`;
  // un mois clos n'a pas de solde « à dépenser » : il se juge sur son budget
  if (!real) {
    const head = m.rest == null ? "Dépensé" : m.rest >= 0 ? "Sous le budget" : "Budget dépassé";
    const v = m.rest == null ? m.spent : Math.abs(m.rest);
    return `<section class="card bflat bhero" aria-labelledby="t-bud">
      <div class="hero-label"><span id="t-bud">${head}</span><span>${when}</span></div>
      <div class="hero-amount num${m.rest != null && m.rest < 0 ? " neg" : ""}"><span class="money">${n0(v)}</span><small>${base()}</small></div>
      <span class="bh-line">${m.rest == null ? "pas de cible ce mois" : `${m0(m.spent)} dépensés sur ${m0(m.T)} de budget`}</span>
      ${curve(b, m)}${missingFx(m.missingFx)}
    </section>`;
  }
  const rest = u(real.rest);
  const per = real.per_day ? u(real.per_day) : null;
  const gap = gapText(m);
  const line = rest < 0 ? `<span class="bh-bad">${ic("alert")}Il manquera ${m0(-rest)} ${base()} d'ici la fin du mois</span>${gap ? ` · ${gap}` : ""}`
    : `${per != null ? `soit <b class="num">${m0(per)} ${base()} par jour</b>` : ""}${gap ? `${per != null ? " · " : ""}${m.rest != null && m.rest < 0 ? `<span class="bh-bad">${gap}</span>` : gap}` : ""}`;
  const today = iso();
  const stale = real.as_of && real.as_of < today ? `<p class="hint">Soldes au ${dayMonth(real.as_of)} : la dernière donnée de tes comptes de dépense.</p>` : "";
  const fx = real.missing_fx && real.missing_fx.length ? `<div class="status warn">${ic("alert")}<span>Compte en ${esc(real.missing_fx.join(", "))} sans cours du jour : pas compté.</span></div>` : "";
  const none = !real.accounts ? '<p class="hint">Aucun compte de dépense : choisis-les dans les réglages de tes comptes.</p>' : "";
  return `<section class="card bflat bhero" aria-labelledby="t-bud">
    <button class="bh-btn" type="button" data-a="bhead" aria-haspopup="dialog">
      <span class="hero-label"><span id="t-bud">${LABEL}</span><span class="bh-more">${when} · Détail${ic("chev")}</span></span>
      <span class="hero-amount num${rest < 0 ? " neg" : ""}"><span class="money">${rest < 0 ? "−" : ""}${n0(Math.abs(rest))}</span><small>${base()}</small></span>
      <span class="bh-line">${line}</span>
    </button>
    ${stale}${none}${fx}${curve(b, m)}${missingFx(m.missingFx)}
  </section>`;
}

// --- une carte d'action, au plus : une carte masquée laisse place à la suivante ---------------------------------------------------------------

const hidden = (key) => pref("bactHide", "") === `${iso()}|${key}`;
const card = (key, icon, color, title, text, acts) => hidden(key) ? "" : `<section class="card bflat bact" aria-label="À faire">
  <div class="bact-head">${ibox(ic(icon), color)}<span><b>${title}</b><span>${text}</span></span>
    <button class="bact-x" type="button" data-a="bdismiss" data-v="${esc(key)}" aria-label="Masquer jusqu'à demain">${ic("close")}</button></div>
  <div class="bact-acts">${acts}</div></section>`;

export function action(b, m, up) {
  if (!m.current || P.period !== "m") return "";
  const uncl = m.lines.find((l) => l.category === UNCAT);
  if (uncl && uncl.count && !hidden("uncat")) {
    return card("uncat", "help", "var(--warn)", `${uncl.count} écriture${uncl.count > 1 ? "s" : ""} à classer`,
      `${m0(uncl.s)} ${base()} ne sont dans aucune catégorie : le budget reste faux tant qu'elles sont là.`,
      '<button class="primary" type="button" data-a="gotodo">Classer maintenant</button>');
  }
  const over = m.lines.filter((l) => l.group !== "fixed" && l.t != null && !l.yearly && l.state === "over")
    .sort((x, y) => y.s - y.t - (x.s - x.t))[0];
  if (over && !hidden(`over:${over.category}`)) {
    return card(`over:${over.category}`, "alert", "var(--neg)", `${esc(over.name)} : ${m0(over.s - over.t)} ${base()} au-dessus`,
      "Reprends-les sur une catégorie qui a de la marge, pour ce mois seulement : le total ne bouge pas.",
      `<button class="primary" type="button" data-a="bmove" data-v="${esc(over.category)}" aria-haspopup="dialog">${ic("swap")}Reprendre</button>
       <button class="secondary" type="button" data-a="cat" data-v="${esc(over.category)}">Changer la cible</button>`);
  }
  const late = up ? up.items.find((x) => x.status === "late") : null;
  if (late && !hidden(`late:${late.category || late.name}`)) {
    return card(`late:${late.category || late.name}`, "clock", "var(--warn)", `${esc(late.name)} pas encore vu`,
      `Attendu vers le ${dayMonth(late.on)}. Vérifie qu'il n'a pas changé de compte ou de montant.`,
      late.category ? `<button class="secondary" type="button" data-a="cat" data-v="${esc(late.category)}">Voir</button>` : "");
  }
  // les catégories suivies à l'année ne comptent pas dans le budget du mois : leur dépassement
  // depuis janvier remonte ici, pour ne pas rester caché dans sa ligne
  const yo = m.lines.filter((l) => l.yearly && l.yearly.target && l.state === "over");
  if (yo.length && !hidden("yearly")) {
    const tot = yo.reduce((t, l) => t + u(l.yearly.spent) - u(l.yearly.target), 0);
    const names = yo.map((l) => esc(l.name)).join(", ");
    return card("yearly", "alert", "var(--neg)", `Par an : ${m0(tot)} ${base()} au-dessus depuis janvier`,
      `${names} ${yo.length > 1 ? "dépassent leur" : "dépasse sa"} cible annuelle. Ce n'est pas compté dans le budget du mois.`,
      `<button class="secondary" type="button" data-a="cat" data-v="${esc(yo[0].category)}">Voir</button>`);
  }
  const gap = b.plan && b.plan.unassigned ? u(b.plan.unassigned) : 0;
  if (gap < -0.5 && !hidden("plan")) {
    return card("plan", "wallet", "var(--warn)", `Le plan dépasse les revenus de ${m0(-gap)} ${base()}`,
      "Les cibles et l'épargne visée demandent plus que les revenus attendus du mois.",
      '<button class="secondary" type="button" data-a="plan" aria-haspopup="dialog">Ajuster les cibles</button>');
  }
  return "";
}

export const heroActions = {
  bdismiss: (key) => {
    setPref("bactHide", `${iso()}|${key}`);
    store.notify();
  },
};

