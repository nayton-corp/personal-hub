// Rubriques de la finance dans Sources et réglages (la page est celle de la coquille, sources.js) :
// connexions et calculs (connections.js, tasks.js), comptes avec leur fraîcheur et leurs réglages (accounts.js), ceux
// que les relevés attendent et la page « Ajouter un compte » (addaccount.js), dettes (debts.js),
// budget, impôts.
import { accountsList } from "./accounts.js";
import { accountsCard, enterAddAccount } from "./addaccount.js";
import { connectionsCard } from "./connections.js";
import { tasksCard } from "./tasks.js";
import { debtsList } from "./debts.js";
import { goodsList } from "./goods.js";
import { daysSince, locale, staleDays } from "../../format.js";
import { TAX_RATES, taxRate } from "./meta.js";
import { outcome, proposeAndApprove } from "./proposals.js";
import { monthStartDay, store } from "../../store.js";
import { esc, failure, fill, pf, setPref, toast } from "../../ui.js";

const $ = (id) => document.getElementById(id);
const SETTINGS = "/finance/settings";
const DAYS = Array.from({ length: 28 }, (_, i) => i + 1);

// exemple lisible du réglage : « novembre va du 25 octobre au 24 novembre »
function example(s) {
  if (!s) return "";
  const [a, b] = [s.current_period.start, s.current_period.end].map((x) => new Date(`${x}T00:00:00Z`));
  b.setUTCDate(b.getUTCDate() - 1);
  const f = (d) => d.toLocaleDateString(locale(), { day: "numeric", month: "long", timeZone: "UTC" });
  const name = new Date(`${s.current_month}-01T00:00:00Z`).toLocaleDateString(locale(), { month: "long", timeZone: "UTC" });
  return `Le mois en cours, ${name}, va du ${f(a)} au ${f(b)}.`;
}

// [texte, ton] de chaque rubrique (rubricStatus) ; null tant que la donnée n'est pas là
export function rubricStatus(k) {
  const d = (path) => store.data(path);
  if (k === "conn") {
    const c = d("/collectors/connections");
    if (!c) return null;
    const miss = c.items.filter((x) => !x.ready).length;
    if (miss) return [`${miss} à régler`, "warn"];
    return c.items.length ? [`${c.items.length} active${c.items.length > 1 ? "s" : ""}`, "ok"] : ["aucune", ""];
  }
  if (k === "accounts") {
    const f = d("/finance/freshness"), pe = d("/finance/accounts/pending");
    if (!f) return null;
    const wait = pe ? pe.items.length : 0;
    if (wait) return [`${wait} en attente`, "warn"];
    const vis = f.items.filter((x) => !x.hidden);
    const late = vis.filter((x) => { const a = daysSince(x.last_data); return a == null || a > staleDays(); }).length;
    return late ? [`${late} en retard`, "warn"] : [`${vis.length} à jour`, "ok"];
  }
  if (k === "debts") {
    const x = d("/finance/debts");
    return x ? [x.items.length ? `${x.items.length}` : "aucune", ""] : null;
  }
  if (k === "budget") {
    const day = monthStartDay();
    return [`début le ${day === 1 ? "1er" : day}`, ""];
  }
  if (k === "tax") return [`${pf(taxRate(), 0)} %`, ""];
  return null;
}

export function rubric(r) {
  if (r === "add-account") enterAddAccount();
  if (r === "conn") { connectionsCard(); tasksCard(); }
  if (r === "accounts") { accountsList(); accountsCard(); goodsList(); }
  if (r === "debts") debtsList();
  if (r === "budget") {
    const se = store.use(SETTINGS), day = se.data ? se.data.month_start_day : monthStartDay();
    fill($("budget-rows"), `
    <div class="setrow"><label for="month-start" id="month-start-lbl">Début du mois budgétaire<small>${se.data ? esc(example(se.data)) : "Le jour de ta paie, par exemple."} Après le 15, le mois porte le nom du mois où il finit.</small></label>
      <select id="month-start" class="select-day">${DAYS.map((d) => `<option value="${d}" ${d === day ? "selected" : ""}>le ${d === 1 ? "1er" : d}</option>`).join("")}</select></div>
    <div class="setrow"><label for="early-days" id="early-days-lbl">Argent reçu en avance<small>${EARLY_HINT}</small></label>
      <select id="early-days" class="select-day" ${se.data ? "" : "disabled"}>${earlyOptions(se.data)}</select></div>`);
  }
  if (r === "tax") {
    const t = taxRate();
    fill($("tax-rows"), `
    <div class="setrow col"><span id="tax-lbl">Ton taux marginal d'impôt<small>Sert à estimer l'impôt économisé par tes versements 3a, sur l'accueil. Gardé sur cet appareil : il dépend de ton revenu et de ta commune.</small></span>
      <div class="scroll-x"><div class="seg small" role="group" aria-labelledby="tax-lbl">${TAX_RATES.map((x) => `<button type="button" data-a="tax" data-v="${x}" aria-pressed="${Math.abs(t - x) < 1e-9}">${pf(x, 0)} %</button>`).join("")}</div></div></div>`);
  }
}

export const actions = {
  tax: (v) => {
    setPref("tax", Number(v));
    store.notify();
  },
};

const EARLY = Array.from({ length: 16 }, (_, i) => i);
const earlyLabel = (d) => (d === 0 ? "jamais" : `${d} jour${d > 1 ? "s" : ""} avant`);
const earlyOptions = (data) =>
  EARLY.map((d) => `<option value="${d}" ${data && d === data.early_days ? "selected" : ""}>${earlyLabel(d)}</option>`).join("");
const EARLY_HINT =
  "Un salaire, ou un remboursement classé dans une charge fixe (la part de loyer d'une colocataire), " +
  "reçu jusqu'à ce nombre de jours avant le début du mois compte pour le mois qui commence. " +
  "Les dépenses restent dans le mois de leur date.";

// les jours d'avance sont une proposition (`set_early_days`) : un Face ID, et tout le budget
// se recalcule
document.addEventListener("change", async (e) => {
  if (e.target.id !== "early-days") return;
  const days = Number(e.target.value);
  try {
    const [text, bad] = outcome(await proposeAndApprove([["set_early_days", { days }]]));
    if (bad) toast(text, { error: true });
    else toast(days ? `Reçu jusqu'à ${days} jour${days > 1 ? "s" : ""} avant : compté au mois suivant` : "L'argent reçu en avance reste dans son mois");
  } catch (err) {
    toast(failure(err), { error: true });
  }
  store.invalidate();
});

// le jour de début est une proposition (`set_month_start`, Double Sas) : un Face ID, et le
// mois en cours suit ; les mois d'avant gardent leur découpage
document.addEventListener("change", async (e) => {
  if (e.target.id !== "month-start") return;
  const day = Number(e.target.value);
  try {
    const [text, bad] = outcome(await proposeAndApprove([["set_month_start", { start_day: day }]]));
    if (bad) toast(text, { error: true });
    else {
      store.setMonthStart(day);
      toast(`Le mois budgétaire commence le ${day === 1 ? "1er" : day}`);
    }
  } catch (err) {
    toast(failure(err), { error: true });
    store.invalidate();
  }
});
