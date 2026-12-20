// Journal : une rentrée reçue en avance (un salaire, un remboursement, une rentrée sur une charge
// fixe, peu avant le début du mois budgétaire) compte pour le mois qui commence. Le détail de
// l'écriture le dit, et permet de la garder dans le mois de sa date (`keep_in_month`, Face ID)
// quand elle couvre des frais du mois en cours.
import { monthName } from "../../format.js";
import { esc, failure, ic, toast } from "../../ui.js";
import { outcome, proposeAndApprove } from "./proposals.js";
import { store } from "../../store.js";

const name = (m) => monthName(m).split(" ")[0];

/** La ligne du détail d'une écriture ; rien si elle compte dans le mois de sa date. */
export function row(e) {
  const b = e.budget;
  if (!b || !b.early) return "";
  const next = b.kept ? null : b.counts_in;
  const text = b.kept
    ? `Gardée dans le budget de ${name(b.month)}, le mois de sa date.`
    : `Reçue en avance : compte pour le budget de ${name(next)}.`;
  const label = b.kept ? "Compter pour le mois suivant" : `Garder dans le budget de ${name(b.month)}`;
  return `<div class="status">${ic("info")}<span>${esc(text)}</span></div>
    <button class="link-row" type="button" data-a="tx-keep" data-v="${esc(`${e.id}|${b.kept ? 0 : 1}`)}">${esc(label)}${ic("chev")}</button>`;
}

export const actions = {
  "tx-keep": async (v) => {
    const [id, keep] = v.split("|");
    try {
      const [text, bad] = outcome(await proposeAndApprove([["keep_in_month", { entry_id: id, keep: keep === "1" }]]));
      if (bad) toast(text, { error: true });
      else toast(keep === "1" ? "Gardée dans son mois" : "Comptée pour le mois suivant");
    } catch (err) {
      toast(failure(err), { error: true });
    }
    store.invalidate();
  },
};
