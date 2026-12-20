// Patrimoine : la sélection (filtres par catégorie, disponibilité, objectif, institution, compte,
// actif) pilote l'écran : total et courbe, répartition, performance, puis la liste des comptes
// ou des actifs. Toucher un compte ou un actif ouvre sa page (wpages.js), avec retour et chemin ;
// la barre de contexte dit toujours ce que l'écran montre. État et lignes : wstate.js ; courbe :
// wmodel.js et wchart.js ; haut de l'écran : whero.js ; panneaux : wsheets.js.
import { BY, FILTERS, FOLD, PRESETS, S, TABS, accLabel, activeCount, asOf, fName, here, lines, match, paths, perfPath, range, remember, scopeLines, sum, trail } from "./wstate.js";
import { SH, SHEETS, announce, closeSheet, errBox, esc, fill, n0, openSheet, sheetEntryOpen, skel, toast } from "../../ui.js";
import { accountPage, assetPage } from "./wpages.js";
import { allocBrief, allocDetail } from "./walloc.js";
import { chartSVG, flagHTML, gutter, legendHTML, nearest, rulerHTML } from "./wchart.js";
import { displayBody, drawLand, drawTop, heroHTML, periodsHTML } from "./whero.js";
import { perfSection, rate, ratePct, signedMoney, units } from "./perf.js";
import { kindFor, model } from "./wmodel.js";
import { moneyRate, perfSel, rateWord, stepFor } from "./wcurve.js";
import { byLabel } from "./wsheets.js";
import { stratBrief, todoRows } from "./strategies.js";
import { row } from "../../accueil.js";
import * as more from "./wcards.js";
import * as place from "./wplace.js";
import * as list from "./wlist.js";
import { base } from "../../format.js";
import { go } from "../../shell.js";
import { linkTo } from "./journal.js";
import { store } from "../../store.js";

const $ = (id) => document.getElementById(id);
const H = 210;
let M = { pts: [], sel: [] }; // modèle de la page affichée
let shown = null; // page affichée au dernier rendu

export function init() {
  fill($("patBody"), `
    <div class="hero" id="evo"><div id="hero"></div><div id="wper"></div>
      <div class="chart-wrap" data-chart="main" id="cw"></div><div class="legend" id="legend"></div><div id="wrul"></div></div>
    <div id="wsecs"></div><div class="endspace"></div>`);
  document.addEventListener("pointerdown", (e) => pointer(e, "down"));
  document.addEventListener("pointermove", (e) => pointer(e, "move"));
  document.addEventListener("pointerup", (e) => pointer(e, "up"));
  document.addEventListener("keydown", keys);
  window.addEventListener("resize", () => { if (store.params.tab === "patrimoine") render(); });
  // la barre du haut change de hauteur (chemin d'un compte ou d'un actif, police chargée) :
  // les onglets Comptes / Actifs se collent toujours juste dessous, jamais à moitié cachés
  new ResizeObserver(() => $("patrimoine").style.setProperty("--topbar-h", `${$("pat-top").offsetHeight}px`)).observe($("pat-top"));
  // téléphone tourné en paysage sur le patrimoine : la courbe passe en plein écran ; revenu en
  // portrait, elle en ressort, sauf si le plein écran avait été ouvert à la main
  // retour du navigateur pendant le plein écran, ou écran quitté par la barre du bas : la courbe
  // ne reste jamais par-dessus un autre écran
  addEventListener("popstate", () => {
    if (S.full && !(history.state && history.state.land)) { S.full = false; drawLand(null); store.notify(); }
  });
  store.on(() => {
    if (S.full && store.params.tab !== "patrimoine") { S.full = false; drawLand(null); }
  });
  const turned = matchMedia("(orientation: landscape) and (max-height: 540px)");
  let auto = false;
  turned.addEventListener("change", (e) => {
    if (store.params.tab !== "patrimoine" || $("patrimoine").hidden) return;
    if (e.matches && !S.full) { auto = true; actions["w-full"]("1"); }
    else if (!e.matches && auto && S.full) { auto = false; actions["w-full"]("0"); }
  });
}

// --- doigt : lire une date, mesurer entre deux dates ------------------------------------------

let dragging = false, release = null;
function ptIndex(e, wrap) {
  const svg = wrap.querySelector("svg"), box = svg.getBoundingClientRect();
  const land = wrap.dataset.chart === "land", rotated = land && wrap.closest(".rot");
  const vw = svg.viewBox.baseVal.width || box.width, frac = (vw - gutter(land)) / vw;
  const t = (rotated ? (e.clientY - box.top) / box.height : (e.clientX - box.left) / box.width) / frac;
  return nearest(M, Math.max(0, Math.min(1, t)));
}
function pointer(e, phase) {
  if (store.params.tab !== "patrimoine" || M.pts.length < 2) return;
  const wrap = e.target.closest ? e.target.closest("[data-chart]") : null;
  if (phase === "down") {
    if (!wrap) return;
    clearTimeout(release);
    const k = ptIndex(e, wrap);
    if (S.rulerOn) { S.ruler = [k, k]; dragging = wrap; }
    else S.scrub = k;
    return updateChart();
  }
  if (phase === "move") {
    const w = wrap || dragging;
    if (!w) {
      if (S.scrub != null && e.pointerType === "mouse") { S.scrub = null; updateChart(); }
      return;
    }
    const k = ptIndex(e, w);
    if (dragging) { S.ruler[1] = k; updateChart(); }
    else if (!S.rulerOn && (e.pointerType === "mouse" || e.buttons) && k !== S.scrub) { S.scrub = k; updateChart(); }
    return;
  }
  if (dragging) {
    dragging = false;
    if (S.ruler && S.ruler[0] === S.ruler[1]) S.ruler = null;
    else S.rulerOn = false;
    return render();
  }
  if (e.pointerType !== "mouse" && S.scrub != null && wrap) release = setTimeout(() => { S.scrub = null; updateChart(); }, 1600);
}
function keys(e) {
  if (e.key === "Escape" && S.full) return actions["w-full"]("0");
  if (store.params.tab !== "patrimoine") return;
  const svg = e.target.closest && e.target.closest("[data-chart] svg");
  if (!svg || !["ArrowLeft", "ArrowRight", "Home", "End", "Escape"].includes(e.key) || M.pts.length < 2) return;
  e.preventDefault();
  const n = M.pts.length, cur = S.scrub == null ? n - 1 : S.scrub;
  S.scrub = e.key === "Escape" ? null : e.key === "Home" ? 0 : e.key === "End" ? n - 1 : Math.max(0, Math.min(n - 1, cur + (e.key === "ArrowLeft" ? -1 : 1)));
  updateChart();
  announce($("hero").innerText.replace(/\s+/g, " "));
}

const width = () => Math.max(280, Math.min(720, ($("cw") && $("cw").clientWidth) || 340));
function updateChart() {
  const all = lines() || [], r = here(), kind = kindFor(r), w = width();
  fill($("hero"), heroHTML(M, all, r) + (S.scrub == null && r.t !== "asset" ? place.breaksLine(M.sel) : ""));
  fill($("cw"), chartSVG(M, kind, w, H, { interactive: true, empty: emptyText() }) + flagHTML(M, w));
  fill($("wrul"), rulerHTML(M, kind));
  drawLand(M, all);
}
const emptyText = () => (M.status === "error" ? `Courbe indisponible : ${M.error.message}` : M.status === "loading" ? "Chargement…" : M.empty ? "Aucune donnée pour cette sélection" : "Pas assez de points sur cette période");

// --- rendu ------------------------------------------------------------------------------------

export function render() {
  const ae = store.use(paths.accounts), he = store.use(paths.holdings), hi = store.use(paths.history), de = store.use(paths.debts);
  store.use(paths.fresh);
  store.use(paths.goods);
  const err = [ae, he, hi, de].find((e) => e.status === "error");
  const all = lines();
  const key = JSON.stringify(trail());
  if (key !== shown) {
    shown = key;
    Object.assign(S, { scrub: null, ruler: null, rulerOn: false, where: "here" });
    if (here().t !== "asset") S.amode = "pos";
  }
  drawTop(all || []);
  if (err || !all) {
    fill($("hero"), err ? errBox(`Impossible de charger le patrimoine : ${err.error.message}`) : skel());
    for (const id of ["cw", "legend", "wrul", "wper", "wsecs"]) fill($(id), "");
    return;
  }
  const r = here(), kind = kindFor(r);
  M = model(r);
  if (S.scrub != null && S.scrub >= M.pts.length) S.scrub = null;
  updateChart();
  fill($("legend"), M.pts.length > 1 ? legendHTML(M, kind, "line") : "");
  fill($("wper"), periodsHTML());
  fill($("wsecs"), r.t === "acc" ? accountPage(M, r) : r.t === "asset" ? assetPage(M, all, r) : homeSections(all));
}

// le panneau Rendement / Risque lit Mes placements, pas tout le patrimoine
function invCtx(all) {
  const sel = scopeLines(all, { t: "home" }), inv = invModel(sel, all);
  if (!inv) return perfCtx(all);
  return { ...perfCtx(all), perf: inv.perf, src: { status: inv.status, error: inv.error }, sel: inv.sel, pts: inv.pts };
}

// --- patrimoine : répartition, performance, comptes et actifs --------------------------------

const perfCtx = (all) => ({
  S, n: activeCount(), per: { label: range().label }, perf: M.perf, src: { status: M.status, error: M.error }, all, sel: M.sel, pts: M.pts,
  fmtDate: (d) => d.split("-").reverse().join("."),
});

// trois cartes résumé : leur détail s'ouvre dans un grand panneau, Stratégies compris
// les comptes qui suivent les marchés : leur rendement se lit à part, sans l'argent qui dort
const INV_KINDS = new Set(["securities", "pension", "crypto"]);

// Mes placements : la sélection de l'écran réduite aux placements, et sa performance
function invModel(sel, all) {
  const inv = sel.filter((l) => INV_KINDS.has(l.kind));
  const rg = range();
  if (!inv.length || !rg.from) return null;
  const e = store.use(perfPath(rg.from, rg.to, stepFor(rg.from, rg.to || asOf()), perfSel(inv, all)));
  const items = e.data ? e.data.items : [];
  const pts = items.map((it) => ({ d: it.on_date, dd: rate(it.drawdown) }));
  return { sel: inv, value: sum(inv), perf: e.data, status: e.status, error: e.error, pts, only: inv.length === sel.filter((l) => l.kind !== "debt").length };
}

function cards(sel) {
  const a = allocBrief(sel), st = stratBrief();
  const card = (a2, v, l, val, sub, cls = "") => `<button class="sumcard${cls}" type="button" data-a="${a2}"${v ?
    ` data-v="${v}"` : ""} aria-haspopup="dialog"><span class="l">${l}</span><span class="v">${val}</span><span class="s">${sub}</span></button>`;
  const top = `<div class="sumcards wcards">${card("w-card", "alloc", "Répartition", a.v, a.s, " wide")}</div>`;
  const inv = invModel(sel, lines() || []);
  if (!inv) return top;
  const p = inv.perf && inv.perf.summary, k = inv.perf && inv.perf.risk;
  const dd = k ? rate(k.max_drawdown) : null, vol = k ? rate(k.volatility) : null;
  const pts = inv.pts, days = pts.length > 1 ? Math.round((Date.parse(pts[pts.length - 1].d) - Date.parse(pts[0].d)) / 864e5) : 0;
  // le rendement de ton argent, comme la carte du haut : jamais le pondéré dans le temps
  const g = p ? units(p.gain) : null, mine = p ? moneyRate(rate(p.personal), days, rate(p.mwr), rate(p.on_stake)) : null, r = mine ? mine.v : null;
  const rend = card("w-card", "rend", "Rendement", g == null ? "—" : `<span class="${g >= 0 ? "pos" : "neg"}">${signedMoney(g)} ${base()}</span>`,
    `${r == null ? "" : `${ratePct(r)}${rateWord(mine)} · `}${esc(range().label)}`);
  const risk = card("w-card", "risk", "Risque", dd == null ? "—" : dd < 0 ? `<span class="neg">${ratePct(dd)}</span>` : "Aucune baisse",
    vol == null ? "pas assez de recul" : `volatilité ${ratePct(vol).replace("+", "")} par an`);
  const head = `<div class="inv-head"><h2 class="section-title" id="t-inv">Mes placements</h2><span class="inv-sub"><span class="num">${n0(inv.value)} ${base()}</span> · ${inv.only ? "toute la sélection" : "titres, prévoyance, crypto"}</span></div>`;
  return `${top}<section class="inv" aria-labelledby="t-inv">${head}${lookout()}
    <div class="sumcards wcards">${rend}${risk}${more.moreCards()}
    ${card("w-card", "strat", "Stratégies", `${st.v}${st.hot ? ' <span class="pill info">à voir</span>' : ""}`, st.s, " wide")}</div></section>`;
}

// « À regarder » : ce qui demande un geste sur tes placements, de zéro à trois lignes
function lookout() {
  const out = [...todoRows()];
  const k = store.use(`/finance/kpis?month=${store.today}`).data, p3 = k && k.pillar3a;
  if (p3 && p3.margin.minor > 0) out.push({ ic: "piggy", c: "var(--s1)", t: `Marge 3a ${p3.year} : ${n0(units(p3.margin))} ${base()}`, s: "Jusqu'au 31 décembre", a: "ret3a" });
  const f = store.use("/finance/fees").data, unk = f ? f.items.filter((i) => i.ter_pct == null).length : 0;
  if (unk) out.push({ ic: "alert", c: "var(--s3)", t: `${unk} fonds sans frais connus`, s: "Le hub les cherche chaque nuit ; tu peux les saisir", a: "w-more", v: "fees" });
  return out.length ? `<div class="card inv-look">${out.slice(0, 3).map(row).join("")}</div>` : "";
}

// en bas du patrimoine : les outils qui regardent tes placements autrement (maquette : à venir)
function tools() {
  const r = (icon, t, sub) => row({ ic: icon, c: "var(--accent)", t, s: sub, a: "noop" });
  return `<section class="card inv-tools" aria-labelledby="t-tools"><h2 class="section-title" id="t-tools">Outils</h2>
    ${r("list", "Mes opérations", "Achats, ventes, revenus et versements de tes placements")}
    ${r("clock", "Ta répartition rejouée", "Tes actifs d'aujourd'hui rejoués sur 5 ans · bientôt")}
    ${r("trend", "Et demain ?", "Projection prudente et résistance aux crises · bientôt")}</section>`;
}

SHEETS.walloc = () => ({ title: "Répartition", tall: true, body: allocDetail(scopeLines(lines() || [], { t: "home" })) });
SHEETS.wperf = () => ({
  title: "Performance", tall: true,
  body: `<div class="seg small" id="tabSeg" role="group" aria-label="Thème">${TABS.map(([k, l]) =>
    `<button type="button" data-a="w-tab" data-v="${k}" aria-pressed="${S.tab === k}">${l}</button>`).join("")}</div><p class="hint">Sur tes placements · ${esc(range().label)}</p>${perfSection(invCtx(lines() || []))}`,
});
SHEETS.wdisplay = () => ({ title: "Affichage", body: displayBody(M, lines() || []) });

function homeSections(all) {
  const sel = scopeLines(all, { t: "home" });
  return cards(sel) + list.listSection(sel, M) + (sel.some((l) => INV_KINDS.has(l.kind)) ? tools() : "");
}

// --- actions ----------------------------------------------------------------------------------

function toggle(key, v) {
  const s = S.filters[key];
  if (s.has(v)) s.delete(v);
  else s.add(v);
  S.scrub = null;
}
// la répartition filtrée sur une seule valeur passe à l'axe suivant qui a encore plusieurs valeurs
function autoBy() {
  const sel = (lines() || []).filter((l) => match(l));
  if (new Set(sel.map((l) => l[S.by])).size > 1) return null;
  const k = BY.find((x) => x !== S.by && new Set(sel.map((l) => l[x])).size > 1);
  if (k) S.by = k;
  return k || null;
}
const announceSel = () => announce(`Sélection : ${n0(sum((lines() || []).filter((l) => match(l))))} ${base()}`);
const set = (patch) => { Object.assign(S, patch); remember(); store.notify(); };
const openPage = (page) => go("patrimoine", { page: page.slice(-4) });

export function only(key, v) {
  for (const f of FILTERS) S.filters[f.key].clear();
  S.filters[key].add(v);
  S.scrub = null;
  if (S.by === key) autoBy();
}

export const actions = {
  ...place.actions,
  ...more.actions,
  ...list.actions,
  filters: () => openSheet("filters"),
  "w-opt": (v) => { const i = v.indexOf("|"); toggle(v.slice(0, i), v.slice(i + 1)); store.notify(); announceSel(); },
  "w-clear": () => { for (const f of FILTERS) S.filters[f.key].clear(); store.notify(); announceSel(); },
  "w-byopen": () => openSheet("by"),
  "w-by": (v) => { if (SH.kind === "by") closeSheet(); set({ by: v }); },
  "w-card": (v) => {
    if (v === "alloc" || v === "strat") return openSheet(`w${v}`);
    S.tab = v;
    openSheet("wperf");
  },
  "w-display": () => openSheet("wdisplay"),
  "w-alloc": (v) => {
    const prev = { filters: Object.fromEntries(FILTERS.map((f) => [f.key, new Set(S.filters[f.key])])), by: S.by };
    const adding = !S.filters[S.by].has(v), name = fName(S.by, v);
    closeSheet();
    toggle(S.by, v);
    const nb = adding ? autoBy() : null;
    remember();
    store.notify();
    announceSel();
    const undo = () => Object.assign(S, prev);
    if (adding) toast(nb ? `Filtré sur « ${name} ». Répartition par ${byLabel(nb).toLowerCase()}.` : `Filtré sur « ${name} ».`, { undo });
  },
  "w-mode": (v) => set({ mode: v, scrub: null, ruler: null }),
  "w-unit": (v) => set({ unit: v, scrub: null }),
  "w-cmp": () => openSheet("cmp"),
  "w-cmp-set": (v) => { closeSheet(); set({ cmp: v || null }); },
  "w-tab": (v) => set({ tab: v }),
  "w-only": (v) => {
    const i = v.indexOf("|");
    only(v.slice(0, i), v.slice(i + 1));
    remember();
    if (store.params.tab !== "patrimoine" || trail().length) go("patrimoine", { top: true });
    else window.scrollTo({ top: 0 });
    store.notify();
    announceSel();
  },
  "w-period": (v) => { closeSheet(); set({ period: v, custom: null, scrub: null, ruler: null }); },
  "w-periods": () => openSheet("periods"),
  "w-pin": (v) => {
    if (S.pinned.includes(v)) {
      if (S.pinned.length <= 2) return toast("Garde au moins 2 périodes dans la barre");
      S.pinned = S.pinned.filter((x) => x !== v);
    } else {
      if (S.pinned.length >= 6) return toast("6 périodes au plus dans la barre");
      S.pinned = PRESETS.map((p) => p.k).filter((k) => k === v || S.pinned.includes(k));
    }
    set({});
  },
  "w-custom": () => {
    const a = $("w-d0").value, b = $("w-d1").value;
    if (!a || !b || b <= a) return toast("La fin doit suivre le début");
    closeSheet();
    set({ custom: [a, b], scrub: null, ruler: null });
  },
  "w-view": (v) => set({ view: v }),
  // un compte (a:<id>) ou un actif (s:<actif>) : sa page, ajoutée au chemin
  "w-open": (v) => {
    closeSheet(true);
    const t = trail(), r = here();
    if (v.startsWith("a:")) {
      const id = v.slice(2);
      if (r.t === "acc" && r.id === id) return;
      openPage([...t, { t: "acc", id }]);
    } else openPage([...t, { t: "asset", id: v.slice(2), from: r.t === "acc" ? r.id : null }]);
  },
  "w-jump": (v) => actions["w-open"](v),
  "w-crumb": (v) => openPage(trail().slice(0, Number(v))),
  "w-home": () => { closeSheet(true); go("patrimoine", { page: null }); },
  "w-switch": () => openSheet("switch"),
  "w-switch-acc": (v) => { closeSheet(true); openPage([{ t: "acc", id: v }]); },
  "w-gross": (v) => { set({ gross: v === "gross", scrub: null, ruler: null }); announce(S.gross ? "Brut : dettes exclues" : "Net : dettes comprises"); },
  "w-where": (v) => { S.where = v; S.ruler = null; store.notify(); },
  "w-amode": (v) => { S.amode = v; S.ruler = null; S.scrub = null; store.notify(); },
  "w-series": (v) => {
    if (S.hidden.has(v)) S.hidden.delete(v);
    else S.hidden.add(v);
    set({});
  },
  "w-ruler": () => { closeSheet(); Object.assign(S, { rulerOn: !(S.rulerOn || S.ruler), ruler: null, scrub: null }); render(); },
  "w-ruler-clear": () => { Object.assign(S, { rulerOn: false, ruler: null }); render(); },
  "w-full": (v) => {
    const open = v === "1";
    // le plein écran a son entrée d'historique : le geste retour le ferme au lieu de changer
    // d'écran par-dessous ; le fermer à la main retire cette entrée. Ouvert depuis un panneau,
    // il prend l'entrée du panneau.
    const inSheet = sheetEntryOpen();
    closeSheet(false, false, open && inSheet);
    if (open && !S.full) {
      const st = { ...(history.state || {}), land: true };
      delete st.sheet;
      if (inSheet) history.replaceState(st, "");
      else history.pushState(st, "");
    } else if (!open && history.state && history.state.land) history.back();
    Object.assign(S, { full: open, scrub: null });
    render();
    if (S.full) { const l = $("lcw"); if (l) l.querySelector("svg").focus({ preventScroll: true }); }
    else $("cw").querySelector("svg")?.focus({ preventScroll: true });
  },
  "w-why": (v) => toast(v),
  "w-bucket": (k) => openSheet("bucket", k),
  "w-fold": (k) => { FOLD[k] = !FOLD[k]; store.notify(); },
  // le journal filtré sur ce compte, cet actif ou les paiements de cette dette ; le retour revient ici
  "w-journal": (key) => {
    const ls = (lines() || []).filter((l) => (key.startsWith("a:") ? `a:${l.acc}` : `s:${l.asset}`) === key);
    const f = ls[0];
    if (!f) return;
    let spec;
    if (f.kind === "debt") {
      const d = (store.data(paths.debts) || { items: [] }).items.find((x) => x.id === f.debt) || {};
      spec = { kind: "debt", id: f.debt, label: `Dette : ${f.name}`, jf: { ...(d.category_id ? { category: d.category_id } : {}), ...(d.account_id ? { account: d.account_id } : {}) } };
    } else if (key.startsWith("s:") && f.isin) {
      const r = here(), accs = [...new Set(ls.map((l) => l.acc))];
      const acc = r.t === "asset" && r.from && S.where === "here" ? r.from : accs.length === 1 ? accs[0] : null;
      spec = { kind: "asset", id: f.asset, label: `Actif : ${f.name}`, asset: { isin: f.isin, account: acc } };
    } else spec = { kind: "acc", id: f.acc, label: `Compte : ${accLabel(f)}`, jf: { account: f.acc } };
    go("journal", { link: linkTo(spec), top: true });
  },
};
