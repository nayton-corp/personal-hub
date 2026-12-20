# Domaine Finance : registre BCF et VIAC

Ce que font les lots 1 à 4, et comment reprendre ton historique BCF, tes règles et tes PDF
VIAC sur le Mac.
Toutes les commandes passent par le conteneur `importer`, le seul qui voit la boîte d'entrée :

```
alias hubc='HUB_TAG=$(cat deploy/.current-tag) docker compose --env-file deploy/.env -f deploy/compose.yaml'
alias fin='hubc run --rm --no-deps importer hub finance'
```

## Ce qui tourne

- `importer` surveille `~/PersonalHub/inbox/` toutes les 30 s (`hub watch-inbox`) : un fichier posé à la racine part dans `inbox/finance/` quand la finance le réclame (xml, zip, pdf, json, csv, xlsx), puis la finance traite son dossier. Les collecteurs déposent directement dans `inbox/finance/` ; l'archive chiffrée vit dans `archive/finance/`.
  Un `.xml` camt.053 (.001.04 ou .001.08), un `.pdf` VIAC ou un `.zip` y est validé contre le XSD
  ISO 20022, rapproché, puis appliqué s'il n'y a aucune anomalie. Le fichier est ensuite
  chiffré avec ta clé age vers le volume `archive` et retiré de la boîte d'entrée.
- Un relevé avec une anomalie reste « en attente » (`needs_review`) sans rien écrire. Les
  motifs, en liste fermée : `unknown_account`, `no_opening`, `before_opening`,
  `internal_check_failed` (OPBD + écritures ≠ CLBD), `ledger_check_failed` (solde du registre
  ≠ CLBD, souvent un mois manquant), `checkpoint_conflict`, `near_duplicate`,
  `grouped_not_split`, `unknown_currency`, `currency_mismatch`, `missing_balance`.
  Un relevé en attente est rejoué de lui-même quand un autre relevé s'applique, ou à la main
  avec `fin imports retry`.
- `hub verify` (chaque nuit et avant/après chaque migration) recalcule la chaîne du journal et
  l'empreinte de chaque ligne (`verify-ledger`).
- La nuit de la Finance est en morceaux (`hub/domains/finance/nightly.py`), chacun avec sa ligne
  dans Réglages › État des sources › Calculs et son « Actualiser » : courbe du patrimoine,
  stratégies (étapes et DCA repérés), alertes, cartes « À valider » des relevés en attente,
  compositions des fonds (une relecture forcée de « Cours et cryptos »), contrôle du registre.
  « Tout actualiser maintenant » relit toutes les connexions, puis les refait.

## L'app (lot 2)

L'app (Aperçu, Patrimoine, Budget, Journal, et les réglages de Finance derrière la roue) lit uniquement les routes de
`/api/finance` ; chaque chiffre est calculé côté serveur, en centimes. Chaque route déclare la
forme de sa réponse (`<sous-contexte>/interface/schemas.py`, dans l'OpenAPI) ; un champ rendu
sans être déclaré passe, et `tests/finance/test_api_contracts.py` le signale. L'app lit ces
formes dans `hub/web/api.d.ts` (généré par `make openapi`), que `// @ts-check` vérifie module
par module (`make web`).

| Route | Ce qu'elle donne |
|---|---|
| `kpis?month=` | patrimoine net et variations (1 mois, depuis le 31 décembre), revenus, dépenses, épargne, écart au budget (`rest_to_live`, hors catégories suivies à l'année), jours restants, liquidités, mois couverts, taux d'épargne 3 mois, comptes périmés, à catégoriser, marge 3a |
| `networth/history?from=&to=&step=` | instantanés : patrimoine, versements cumulés, valeur par enveloppe et par compte ; `step=day\|week` calcule un point par jour ou par semaine à la demande (400 points au plus, `from` requis) |
| `performance?from=&to=&step=&account=&line=` | performance d'une sélection : des comptes entiers (`account=`, avec les lignes d'une position vendue depuis : l'app, qui ne connaît que les lignes d'aujourd'hui, demande ainsi tout compte choisi en entier) et des lignes (`compte\|ISIN`, `compte\|cash`, `debt:…`) ; les lignes de l'app par défaut : valeur, apports nets, gain, rendement pondéré dans le temps, rendement personnel (TRI, dès un an), rendement de l'argent engagé (`personal`, à toute durée : le gain rapporté au capital moyen, chaque flux compté depuis son jour ; c'est lui que l'écran met à côté du gain en francs d'une période, carte du haut, carte Rendement et bande Performance d'un compte, le TRI au-delà d'un an ; il n'est pas donné quand ce capital moyen tombe sous la moitié de l'argent mis en jeu, départ + apports, après une vente suivie d'un rachat ou des achats en cours de période par exemple ; quand ni lui ni le TRI ne se disent, l'écran met à la place `on_stake`, le gain rapporté au plus haut de l'argent mis en jeu (valeur de départ plus apports nets cumulés), nommé « de l'argent placé » et jamais annualisé, pour qu'un pourcentage accompagne toujours les francs ; jamais le pondéré dans le temps à côté des francs, qui reste celui de la vue Performance), les mêmes chiffres pour les seuls avoirs quand un crédit est dans la sélection (`owned`), revenus, frais, par compte, par actif, par ligne, par mois et par année, baisse maximale et volatilité, le plus haut et le plus bas de tous les jours (`extremes`), et les événements de la courbe (`events` : gros versements et retraits, revenus, un agrégat par jour ; jamais sur des comptes bancaires seuls). Les points tombent sur le calendrier (chaque jour, chaque dimanche, chaque fin de mois) ; au-delà de 400 le pas s'élargit, jamais « un jour sur N ». Les virements entre mes comptes s'annulent sur le total ; une ligne qui reçoit son premier cours y entre comme un versement |
| `prices?isin=&from=&to=` | cours d'un actif, un par jour (la dernière source l'emporte), 400 points au plus : la courbe de la page d'un actif et le repère de la performance en % |
| `flows?month=&period=m\|q` | revenus → fixe, variable, épargne → catégories, et le reste sur compte |
| `accounts` | comptes, solde, valeur, disponibilité (`immediate`, `days`, `locked`, déduite du type) et objectif (`current`, `safety`, `projects`, `long_term`, `retirement`, déduit du type tant qu'il n'est pas choisi) et montant visé (`target`, réglé dans le compte ; 0 le retire) |
| `entries?account=&category=&from=&to=&direction=in\|out&min_minor=&max_minor=&q=&sort=date\|amount` | le journal filtré : compte, catégorie, dates, sens, montant absolu en centimes, texte (3 lettres au moins) ; tri par date ou par plus gros montant |
| `todo` | le nombre d'écritures à classer et le jour de l'instance, seuls : la pastille du Journal ne recalcule pas les chiffres clés |
| `review` | écritures sans catégorie groupées par contrepartie : nombre, total, sens, comptes, première et dernière date, plus petit et plus gros montant, libellés, communications, codes bancaires et les 10 dernières écritures |
| `budget` (suite) | une charge fixe porte `paid_on` (date de son dernier débit de la période) et, sur le mois en cours, `expected_on` (son jour habituel : la médiane des trois mois d'avant, ramenée au mois budgétaire ; `classement/app/due.py`) ; une catégorie suivie à l'année (`set_budget` avec `cadence: year`) porte `yearly` : cible annuelle, cumul depuis janvier ; elle sort de `budget`, `budgeted_expenses` et `rest_to_live` |
| `settings` | `month_start_day` (1 à 28) du mois en cours, mois budgétaire en cours et ses dates, règles datées (`rules`) ; le jour se change par la proposition `set_month_start` ; `early_days` (0 à 15), les jours d'avance d'un salaire compté au mois suivant, par la proposition `set_early_days` |
| `budget?month=&period=m\|q` | réel et cible par catégorie de dépense, dépassements, reste à vivre ; par ligne `state` (`untracked`, `over`, `likely_over`, `paid`, `ok`), `projected` (fin de période, en cours seulement) et `rest` ; sur la période `current`, `pace` (part écoulée), `expected` (part du budget attendue à ce jour), `projection`, `state` (`no_budget`, `closed_ok`, `closed_over`, `over`, `likely_over`, `on_pace`, avec `over_by`) : la règle de `classement/model/pace.py`, la même que les sentinelles, le front n'en calcule aucun ; `missing_fx` liste les écritures en devise sans change ce jour-là, laissées de côté |
| `budget/totals?month=&period=m\|q` | revenus, dépenses fixes et variables, épargne, placements, taux |
| `budget` (plan, reste réel) | `plan` (`classement/app/plan.py`) : `income` (revenus attendus : saisis par `set_plan_income`, sinon la moyenne des trois mois complets d'avant, mois sans revenu exclus ; `income_source` `set` ou `average`), `savings` (épargne visée : cibles des catégories d'épargne, versé et visé par catégorie dans `savings_lines`), `targets` (cibles des dépenses, douzième des cibles annuelles compris), `unassigned` (revenus attendus − épargne visée − cibles), `pending` (charges fixes du mois en cours encore attendues, d'après « À venir »), `provisions` (douzième des cibles annuelles). `spendable` (`classement/app/spendable.py`, mois en cours seulement, sinon `null`) : le reste à dépenser RÉEL, `balance` (solde des comptes de dépense : comptes courants marqués `budget_account`, en devise de base au cours du jour ; une devise sans cours est laissée de côté et listée dans `missing_fx`), `pending`, `savings_left` (épargne visée pas encore versée, par catégorie), `ahead` (reçu en avance sur ces comptes pour le mois suivant, `ahead_for`), `rest` (`balance` − `pending` − `savings_left` − `ahead`), `per_day` (reste ÷ jours restants, aujourd'hui compris, rien si négatif), `accounts`, `as_of` (la plus récente des dernières données de ces comptes : un compte sans mouvement ne date pas le solde). L'écart au budget (prévu) est `rest_to_live` : cibles du mois − dépensé hors catégories suivies à l'année, le même dans le résumé du patrimoine. `daily` et `prev_daily` : le dépensé cumulé à la fin de chaque jour du mois et du mois d'avant (absents pour la portée `aggregates`). Un crédit classé dans une catégorie de dépense la diminue sans la rendre négative sur la période, l'excédent compte en revenu (`totals.netted`). Une ligne suivie à l'année porte aussi `yearly.pace` (part écoulée de l'année), `yearly.set_aside` ((cible − cumul) ÷ mois restants) et l'état `likely_over` (cumul projeté à décembre au-delà de la cible de plus de 10 %, après trois mois) |
| `budget` (modes) | chaque catégorie a un mode (`categories`, champ `mode`, le choisi sinon celui du pack pays : `retraits`, `divers`, `a-qualifier` suivies sans cible, `twint-particuliers` hors budget en Suisse) : `target` (cible, rythme, alertes), `tracked` (compte dans le dépensé et le reste, sans cible ni alerte, même si une ancienne ligne de `budgets` en porte une), `off_budget` (ni dépensé, ni reste, ni revenus : listée à part dans `off_budget` avec son net envoyé − reçu ; sentinelle `off_budget_up` quand ce net grossit trois mois clos de suite) |
| `budget/upcoming?month=` | « À venir » du mois (`classement/app/upcoming.py`) : une ligne par catégorie du groupe Fixes, payée ou attendue, par date ; une catégorie fixe est attendue au jour habituel pour sa cible, sinon pour sa médiane des trois mois d'avant (proposée comme cible, arrondie à la dizaine, en mode `target` sans cible) ; un abonnement repéré rangé dans une catégorie fixe la date (prochaine échéance) et la nomme (`via`), sans ligne à lui ; une catégorie suivie à l'année n'y est pas (provisions) ; `status` `paid`, `due` ou `late` (pas vue 3 jours après le jour habituel : sentinelle `fixed_missing`, une fois par mois) ; un abonnement tout juste repéré donne la sentinelle `recurring_new` ; portée agrégats : totaux seulement (outil `finance_budget_upcoming`) |
| `budget` (déplacer) | proposition `move_budget` (`classement/app/move_kinds.py`) : un montant pris sur la cible d'une catégorie et mis sur une autre, pour un seul mois ouvert (« Reprendre sur… ») ; en ajout seul dans `budget_moves` (migration 0033), lu par `insights.targets` : la somme des cibles du mois ne change pas, le mois suivant repart des cibles saisies ; seulement entre catégories de dépense avec cible mensuelle, au plus la cible de départ ; annulable (un déplacement en sens inverse) |
| `budget/months?month=&months=6` | les mêmes totaux, mois par mois (graphique Tendance), et pour chaque mois `budget` (la somme des cibles), `budgeted_expenses` (les dépenses hors catégories suivies à l'année) et `over` (le dépassement, dans le périmètre du reste à vivre) |
| `breaks` | soldes non expliqués d'aujourd'hui (rapprochement) : compte, actif, parts, valeur, cause, et leur total ; une fenêtre d'historique non lue (`source_gap`) donne `since` et `until` ; règle dans [finance-politique.md](finance-politique.md) |
| `export.csv?from=&to=` | journal complet en CSV (session passkey seulement) |

- **Mois.** Le mois affiché est toujours un paramètre ; l'app part du mois budgétaire en cours dans le fuseau de l'instance (`HUB_TZ`, Zurich par défaut).
  Le mois budgétaire commence le jour choisi dans les réglages (1 par défaut) : une règle datée (table `budget_period_rules`, proposition `set_month_start`) vaut pour les mois à partir de son mois, les mois d'avant gardent leur découpage. Après le 15, il porte le nom du mois où il finit : début le 25, « novembre » va du 25 octobre au 24 novembre. Budget, flux, tendance, sentinelles et outils suivent tous ce découpage.
  **Argent reçu en avance.** Un salaire (catégorie `salaire`), un remboursement (catégorie `remboursements`) ou une rentrée classée dans une charge fixe (une part de loyer remboursée) reçus dans les `early_days` jours avant le début d'un mois budgétaire comptent pour ce mois-là (`period.budget_month`, clause `totals.window`) : avec un début le 25 et 10 jours, un salaire versé 5 jours avant le début compte pour le mois qui commence. Les dépenses et les autres rentrées (autres revenus, intérêts) restent au mois de leur date. Réglage non daté (table `budget_early_rules`, proposition `set_early_days`, la dernière posée l'emporte) : il vaut pour tout l'historique. La migration 0036 le pose à 10 si le mois commence déjà un autre jour que le 1er, à 0 sinon. Une rentrée qui couvre des frais du mois en cours se garde dans le mois de sa date depuis son détail au journal (proposition `keep_in_month`, table `budget_keep` en ajout seul, vue `v_budget_kept` ; migration 0037) ; le détail d'une écriture (`GET /entries/{id}`) donne `budget` : `month`, `counts_in`, `early`, `kept`. Le journal d'une catégorie (« Voir les écritures ») reste filtré par dates : une rentrée en avance y figure au mois de sa date.
  `period=q` couvre les trois mois complets avant le mois choisi. Un mois futur est refusé.
- **Virements.** Deux écritures de même montant entre deux de mes comptes sont appariées (IBAN, code de virement, ou même établissement à un jour d'écart pour le compte Revolut et ses poches). Un côté apparié sans catégorie, ou classé seulement par une règle « tout le reste », compte comme « Virement entre mes comptes » (vue `v_entry_shown`).
- **Règle d'un compte.** `create_rule` avec `account_id` limite la règle à ce compte ; son motif peut être vide (« tout débit de la poche Vacances → Vacances »).
- **Comptes suivis.** Budget, flux, totaux et tendance comptent en entier les comptes « Suivi par le budget ». Un autre compte courant (l'épargne) n'y entre que par ses dépenses catégorisées (fixes ou variables) : des impôts payés depuis l'épargne comptent dans Impôts, mais ses intérêts, ses virements et ses écritures sans catégorie restent dehors.
- **Sans catégorie.** Les règles (lot 3) catégorisent à l'import ; ce qui reste sans
  catégorie compte en dépense variable si c'est négatif, en revenu sinon, sous le nom
  « À catégoriser », jusqu'à ce que tu le catégorises.
- **Remboursements.** Un remboursement qui doit réduire une dépense se classe dans la catégorie
  de cette dépense : il la diminue, pour le budget, le flux, la tendance, la courbe et les
  sentinelles. « Remboursements » reste un revenu : rien n'y est versé d'office dans une autre
  catégorie. Une catégorie remboursée au-delà de ce qu'elle a
  coûté sur la période tombe à 0 et le surplus compte en revenu (`totals.netted`), dans le flux
  comme dans les totaux.
- **Épargne sur mes comptes.** Un virement entre mes comptes reste neutre (patrimoine,
  journal). Pour le budget seulement (vue `v_budget_allocation`, migration 0035), celui qui va
  d'un compte à l'objectif courant ou projets vers un compte à l'objectif d'épargne (réserve,
  long terme, retraite) compte dans la catégorie d'épargne « Épargne sur mes comptes »
  (`epargne-comptes`) ; repris depuis ce compte, il la diminue. Seul le côté du compte qui
  n'est pas d'épargne est compté. Un virement classé à la main ou par une règle garde sa
  catégorie. Une poche de projets (vacances, voiture) reste un déplacement : ses dépenses
  comptent quand on paie.
- **Flux et « Mon budget ».** Deux vues du même mois, avec les mêmes montants par catégorie :
  le flux range ce qui est passé par nature (fixe, variable, épargne), sans regrouper les petits
  postes ; « Mon budget » range chaque catégorie selon la façon de la suivre (charges fixes du
  mois, par mois, par an, sans cible) et montre ce qui reste à payer. « À catégoriser » compte
  dans le dépensé et a sa ligne sous « Sans cible ».
- **Réel et prévu.** Deux chiffres, chacun sous un seul nom partout (écran, aperçu, assistant) :
  le « Reste à dépenser » est réel (soldes des comptes de dépense − charges fixes encore dues −
  épargne visée pas encore versée ; mois en cours seulement), l'« écart au budget » est prévu
  (cibles − dépensé, avec le rythme et la projection). La courbe du mois compare le dépensé au
  budget (somme des cibles), sur la même base que la projection. Un dépassement des catégories
  suivies à l'année remonte dans la carte d'action. Le Budget n'a qu'une période : le mois.
- **Portée aggregates.** Une catégorie de moins de 3 écritures sur la période rejoint
  « Autres » (flux, budget, résumé).
- **Instantanés.** Une ligne par fin de mois depuis la première écriture, plus une pour
  aujourd'hui, recalculées en entier chaque nuit et après chaque import appliqué (un relevé
  ancien corrige donc aussi les mois passés). La valeur d'un compte est son solde, sauf pour
  les titres VIAC, valorisés par leurs positions (lot 4).
- **3e pilier.** Plafond 2026 : 7'258 CHF. Une autre valeur se règle dans `settings.toml`,
  section `[finance]`, clé `pillar3a_cap_minor` (en centimes).
- **Seuils.** Dans la même section (audit m2), en devise de base ou en jours :
  `tolerance_minor` (rupture du rapprochement ignorée en dessous ; 1 unité de la devise de base
  sans réglage), `stale_account_days` (45 : compte à rafraîchir), `stale_price_days` (14) et
  `stale_crypto_price_days` (3 : cours ancien), `stale_fx_days` (7 : change ancien),
  `quantity_epsilon` (`1e-9` : reste d'arrondi d'une quantité tenu pour zéro),
  `event_floor_minor`, `event_share_pct` et `event_income_floor_minor` (1 500, 4 % de la
  veille, 10 : seuils des événements de la courbe de performance, audit m16).
- **Compositions versionnées.** Chaque composition de fonds importée est gardée avec sa date
  (audit m16) ; la transparence à une date lit la dernière composition connue à cette date.

## Reprendre l'historique (L1-11)

Décision du 27/10/2026 : tout ce que la BCF fournit en camt.053, sans importeur « ancien
format ».

1. Dans l'e-banking BCF, regarde jusqu'à quelle date l'export camt.053 remonte, puis exporte
   tous les relevés de chaque compte depuis cette date (un fichier par mois, ou un `.zip`).
2. Dépose-les dans `~/PersonalHub/inbox/history/` (un sous-dossier : la surveillance ne le lit
   pas).
3. Crée chaque compte, avec son IBAN :
   ```
   fin accounts add "BCF privé" --iban CH… --budget --liquid
   fin accounts add "BCF épargne" --iban CH… --liquid
   fin accounts list
   ```
4. Lance la reprise :
   ```
   fin import-history /srv/hub/inbox/history
   ```
   Elle trie les relevés par compte et par date, vérifie que chaque CLBD égale l'OPBD du
   relevé suivant **avant d'écrire quoi que ce soit**, crée le solde d'ouverture de chaque
   compte (veille du relevé le plus ancien), puis applique tout. Pendant ce temps, la boîte
   d'entrée et le dépôt par l'API sont en pause. La sortie ne contient que des compteurs et des
   IBAN masqués ; un trou affiche la période manquante et n'écrit rien.
5. Vérifie : `fin verify-ledger`, `fin imports list --status needs_review` (doit être vide),
   puis supprime le dossier `history/` du Mac (les originaux sont archivés chiffrés).

La reprise n'est possible qu'une fois par compte : dès qu'un compte a des écritures, un relevé
plus ancien est refusé (`before_opening`). Pour revenir plus loin, il faut repartir d'une base
vide pour ce compte : exporte d'abord tout l'historique disponible.

## Catégories et Double Sas (lot 3)

**Règles.** Chaque écriture importée reçoit la catégorie de la règle active qui la reconnaît,
la plus prioritaire d'abord (priorité la plus basse, puis identifiant). Une règle ne touche
jamais une écriture que tu as catégorisée toi-même.

**Packs de règles.** Une base neuve reçoit les règles de départ des packs livrés dans
`hub/domains/finance/classement/app/packs/` : `base` (mots génériques et services internationaux) et le pack
du pays du profil (`ch` pour la Suisse : commerces, transports, caisses maladie, opérateurs,
prestataires 3a). Une base créée avant les packs garde ses règles `seed-` et n'en reçoit
aucun sans qu'on le demande. Le reste de ce que la finance sait du pays (libellés de carte
de la banque, localités, plafonds 3a, consignes de l'IA, régions des fonds, pictogrammes des
commerçants) est dans le pack pays `hub/domains/finance/packs/ch.py`.

```
fin rules packs list                       # packs livrés et version installée
fin rules packs install ch --dry-run       # compteurs seulement
fin rules packs install base ch            # ajoute ce qui manque, sans doublon
fin rules export /srv/hub/inbox/perso.yaml --origin user   # tes règles, au format d'un pack
fin rules packs install /srv/hub/inbox/perso.yaml          # sur un autre hub
```

Une règle déjà présente sous une autre origine n'est pas doublée ; une règle d'un pack que tu
as désactivée le reste ; une nouvelle version d'un pack désactive les règles qu'elle retire. Un
export contient tes mots-clés : il reste hors du dépôt.

**Reprise de l'ancien script.** Sur une base d'avant les packs, les règles de
`bcf_aggregate.py` sont déjà en base (préfixe `seed-`) ; le fichier de règles personnel se
reprend, une fois, par un script hors du hub (`scripts/legacy_rules.py <fichier.json>`, dans
le conteneur), qui n'affiche que des compteurs. Une règle `seed-` ou `legacy-` absente du
fichier est désactivée ; les IBAN propres sont ignorés (les virements internes ont leurs règles
système). `fin rules list [--all]` montre les règles, `fin rules run` les rejoue.

**Double Sas.** Rien ne change au registre sans une proposition validée. L'app montre
« À valider » sur l'Accueil : coche, puis un seul Face ID valide le lot. Il ne signe que ce
qui est à l'écran et coché : la carte de l'Accueil signe ses trois lignes, « Tout voir » porte
les autres. Une carte proposée par un assistant, ou qui a changé depuis sa lecture, n'est jamais
cochée d'avance (`hub/web/picks.js`). Le défi signé
porte la révision et l'empreinte de chaque proposition ; si un import change ce qu'une
proposition toucherait entre l'aperçu et la validation, elle revient avec une nouvelle
révision (409) et rien n'est appliqué. Dans le Journal, le filtre « À catégoriser » groupe
les écritures par contrepartie : « Ces N écritures » les recatégorise, « Toujours » crée une
règle qui sert aussi aux prochains imports. « Toujours » vers une autre catégorie remplace
(désactive) l'ancienne règle de l'utilisateur au même motif, même sens et même compte
(`create_rule` avec `replace`) : sans cela, à priorité égale, l'ancienne gagnait.

| Proposition | Effet | Inverse |
|---|---|---|
| `recategorize` | catégorie d'une écriture (ou ventilation en lignes) | oui |
| `correct_entry` | montant, date ou compte d'une écriture (`reason` obligatoire) : une annulation (`kind` `correction`, le montant opposé, `corrects_seq`) puis une remplaçante, la catégorie suivant ; l'original reste et porte ses corrections ; refusée pour une ouverture, une annulation ou une écriture déjà corrigée | oui (corrige la remplaçante avec les valeurs d'origine) |
| `create_rule` · `disable_rule` | règle, appliquée tout de suite à ce qu'elle peut toucher ; `replace` désactive les règles `user-` au même motif vers une autre catégorie | — |
| `set_plan_income` | revenus attendus du plan du budget, par mois, dès le 1er du mois (en ajout seul dans `plan_income`) ; sans montant, retour à la moyenne des trois derniers mois | oui |
| `set_budget` | cible d'une catégorie de dépense ou d'épargne (elle fait alors l'épargne visée du plan), `amount_minor` tel que saisi avec sa `cadence` (`month` ou `year`, l'annuel n'est plus divisé par douze), dès le 1er du mois | oui |
| `add_note` | note sur une écriture | — |
| `apply_import` | applique un relevé en attente dont les motifs se forcent | — |
| `set_account_goal` | objectif d'un compte (filtre « Objectif » du patrimoine) | — |
| `edit_account` | réglages d'un compte dans l'app : nom, objectif, disponibilité, catégorie (`auto` rend la déduction par type), masqué, compte de dépense (`budget_account`) | — |
| `create_account` · `create_category` | comptes et catégories (le CLI passe par là) ; sans `id`, le hub le tire du nom (« Cours de piano » → `cours-de-piano`), avec `mode` et `icon` facultatifs | — |
| `edit_category` | nom, icône (`pictogramme:teinte`), groupe ou mode budgétaire d'une catégorie (`classement/app/category_kinds.py`) ; un changement de groupe est refusé si un mois clos a des écritures dans la catégorie | oui |
| `merge_categories` | deux catégories du même groupe : écritures (ventilations comprises), règles et cible passent sur `into_id`, `from_id` est archivée ; les totaux des mois clos ne bougent pas | — |
| `archive_category` | archive (`archived: false` : restaure) : elle sort des listes, ses règles ne classent plus, l'historique reste | oui |
| `set_month_start` | jour où commence le mois budgétaire, pour les mois dès `valid_from` (le mois en cours par défaut) | oui |
| `keep_in_month` | garder une rentrée reçue en avance dans le mois budgétaire de sa date (`keep`), ou la rendre à la règle des jours d'avance | oui |
| `set_early_days` | jours (0 à 15) avant le début d'un mois budgétaire où un salaire ou une rentrée sur une charge fixe comptent déjà pour lui | oui |
| `decide_break` | règle une rupture du rapprochement : `cost` (avec `cost_minor`), `accept`, `gone` ; l'assistant peut la proposer | oui (`withdraw_break_decision` : une ligne de retrait, la rupture se rouvre) |
| `link_crypto_moves` | relie deux mouvements crypto : `transfer` (une arrivée et l'envoi d'un autre de mes comptes) ou `stake` (un envoi et le claim qui l'a rendu) ; le hub la demande quand une fenêtre de quelques jours ou un claim dans les 60 jours le laisse deviner, l'assistant peut la proposer | oui (`unlink_crypto_moves` : une ligne de retrait, le mouvement redevient hors de mes comptes) |
| `save_debt` · `record_debt_balance` | une dette (taux annuel et convention de décompte des intérêts : `act/365` par défaut, `act/360`, `30/360`) et ses soldes constatés (en ajout seul : le dernier relevé d'un jour fait foi) | — |

Aucune route d'un domaine n'écrit hors de ces propositions (`tests/test_double_sas_everywhere.py`) ;
une lecture n'écrit pas non plus : le rafraîchissement des instantanés part après la réponse.

Un relevé en attente pour un motif qui se force (`ledger_check_failed`, `near_duplicate`…)
devient une carte `apply_import` à valider ; il est rejoué avant d'appliquer. Depuis le Mac,
`hubc run --rm --no-deps importer hub proposals list|show|accept|reject` fait la même chose
sans Face ID (le terminal du Mac vaut validation).

## VIAC et patrimoine (lot 4)

**Deux comptes par portefeuille.** Chaque portefeuille VIAC devient deux comptes de
prévoyance : les liquidités 3a (`viac:<n°>:cash`), où passent versements, dividendes,
intérêts et commissions, et les titres (`viac:<n°>:titres`). Un achat débite les liquidités et
crédite les titres du même montant (et l'inverse pour une vente).

**Ce qui est lu.** Les PDF passent par `pdftotext -layout` (poppler, dans l'image), puis par
les motifs de tes scripts `viac_parser.py` et `viac_rapport.py`, portés côté serveur :

| Document | Ce qu'il écrit |
|---|---|
| Opération de bourse (achat, vente) | deux écritures (liquidités et titres), l'opération (parts, ISIN), le cours |
| Transaction de fonds (fusion d'un fonds dans un autre, document « Transaction de titres ») | aucune écriture : la sortie des parts de l'ancien ISIN et l'entrée du nouveau, au coût moyen de l'ancien |
| Avis de dividende, intérêts, commission | une écriture sur les liquidités, catégories `rendement` ou `frais-placement` |
| Versement, retrait | une écriture sur les liquidités, catégorie `transfer-own` (c'est un apport) |
| Rapport « Rapport au JJ.MM.AAAA » | les positions (parts, valeur), leurs cours, et le solde du compte 3a comme point de contrôle |
| Attestation fiscale, relevé récapitulatif | rien (`ignored`) : une attestation cite des versements, elle n'en est pas un |

Un PDF qui ne se lit pas entièrement est refusé (`viac.unrecognized`, `viac.unreadable`) au
lieu d'écrire une ligne « inconnue ». Un rapport ne bloque jamais : s'il ne colle pas aux avis,
l'import est appliqué et signale `holdings_mismatch` (parts), `ledger_check_failed`
(liquidités) ou `checkpoint_conflict` dans ses motifs.

**Valeur et effet marché.** Les titres valent leurs parts (dernier rapport, plus les achats et
ventes des avis postérieurs) fois le dernier cours connu. Les versements nets sont toutes les
écritures sauf le rendement et les frais, chacune convertie au change de son jour : l'effet
marché (valeur moins versements) comprend donc la hausse des cours, les dividendes, les
intérêts, les commissions et le change. Valeur, performance, résultat des cryptos et
rapprochement lisent une seule série ([politique de calcul](finance-politique.md#valeur)). La marge 3a compte
les versements reçus par VIAC (ou, s'ils sont plus élevés, les paiements « Épargne 3a » des
comptes BCF). `GET /api/finance/holdings?on=` donne les positions (valeur, prix de revient au
coût moyen, plus-value, poids) ; l'onglet Patrimoine les affiche. `GET /api/finance/trades?isin=`
donne les achats et ventes d'un actif, affichés quand on ouvre ses écritures
depuis le Patrimoine.

**Reprendre tes PDF VIAC (sur le Mac).**

1. Pour chaque portefeuille (le numéro est en tête de chaque avis, `3.xxx.xxx.xxx.xx`) :
   ```
   fin viac add-portfolio 3.123.456.789.01 --name "VIAC 1"
   ```
2. Copie tes PDF dans `~/PersonalHub/inbox/viac-history/` : les avis
   (`~/Downloads/viac_out/viac_pdfs/` ou l'export de l'app VIAC) et les rapports, avec leurs
   sous-dossiers si tu veux (la surveillance ne lit pas les sous-dossiers).
3. Lance la reprise :
   ```
   fin viac import-history /srv/hub/inbox/viac-history
   ```
   Elle lit **tous** les PDF avant d'écrire ; un PDF illisible ou un portefeuille inconnu
   arrête tout sans rien écrire. Elle ouvre ensuite les deux comptes à zéro la veille du plus
   ancien document, puis applique tout par date (le même jour : versements, ventes, achats,
   le reste, puis les rapports). La sortie ne contient que des compteurs ; `warnings` liste
   les écarts relevés par les rapports.
4. Vérifie : `fin verify-ledger`, `fin imports list --status needs_review` (vide), l'onglet
   Patrimoine (valeur VIAC égale au dernier rapport), puis supprime le dossier du Mac.

Ensuite, un nouveau PDF déposé dans `~/PersonalHub/inbox/` est traité comme un relevé BCF.
La collecte automatique (bot VIAC) est décrite dans [collectors.md](collectors.md). Pour lancer le hub hors conteneur sur le
Mac, installe d'abord poppler : `brew install poppler`.

**Reconstruction par rejeu.** `fin rebuild --out /srv/hub/data/rebuild` reconstruit le
registre dans une base neuve, sans toucher l'originale : données de référence (comptes avec
leurs identifiants, catégories, règles dans leur état final, cours de change), ouvertures,
puis chaque import relu depuis son archive chiffrée et chaque proposition validée, dans
l'ordre où ils sont arrivés. Il compare ensuite les deux bases (`fin compare <base>` fait la
comparaison seule) : soldes, écritures, catégories, totaux mensuels, notes, étiquettes,
budgets, points de contrôle, imports, opérations, positions, cours, change, compositions,
virements appariés et abonnements ; code 1 au moindre écart,
avec des compteurs et des identifiants opaques seulement. Un écart attendu : une catégorie posée
par une règle depuis désactivée. La base reconstruite ouvre une nouvelle époque du journal ;
la mettre en service se fait hub arrêté (remplacer `finance.db`, puis `fin verify-ledger`).

## Revolut (lot 5)

Deux sources pour les mêmes comptes : les fichiers `hub.revolut.v1` du collecteur Enable
Banking et le CSV exporté de l'app (secours). Chaque compte Revolut est identifié par
`revolut:<DEVISE>` (compte courant) ou `revolut:<DEVISE>:<produit>`, au lieu d'un IBAN. Un
fichier dont le compte n'existe pas attend (`unknown_account`) ; `fin revolut pending` liste ces
comptes sans montant, `fin revolut add-account <ref> --name …` les ouvre et rejoue l'attente.
Seul le solde comptabilisé (`CLBD`, `ITBD`) devient un point de contrôle ; les écritures en
attente sont ignorées jusqu'à leur comptabilisation. Les doublons entre synchros et entre CSV
et Enable Banking sont traités comme pour la BCF. Mise en place : [collectors.md](collectors.md).

## Liste Comptes / Actifs (écran)

Sous les cartes du patrimoine, chaque ligne montre sa valeur, son gain depuis l'achat en devise
de base (valeur − prix de revient) et une pastille du même gain en % du prix de revient (▲ vert,
▼ rouge), comme les apps de placement : la période choisie en haut ne change que la courbe et la
carte du haut. Le prix de revient est celui des positions (`holdings`, `cost`) ; une crypto
tenue dans plusieurs comptes prend le prix de revient commun (`crypto.since_purchase`, celui de
sa page) ; un compte additionne ses positions, sans ses liquidités. Sans prix de revient (prévoyance, achat
absent du registre), le gain depuis l'ouverture : valeur − versements nets sur toute l'histoire,
en % de l'argent versé ; des liquidités ou un bien n'en ont pas ; une dette dit ses
intérêts de la période. La page d'un compte (Positions) et celle d'un actif (« Depuis l'achat »)
disent le même pourcentage. Un actif montre sa quantité (« 0.236 BTC », « 380 parts ») et « N comptes »
quand il est à plusieurs endroits. Le panneau « Trier et afficher » choisit un critère (valeur,
gain en francs, gain en %, nom) et son ordre ; ce qui n'a pas de gain se range en bas. Une ligne
se masque à la main (l'œil) ou d'elle-même quand elle vaut zéro : elle quitte la liste, sans
trace, mais reste dans le total, la courbe, la répartition et le gain. Le tri et le masquage
sont des préférences de l'appareil (`hub.wealth` : `sort`, `dir`, `zero`, `muted`), pas des
données du hub : masquer sur le téléphone ne masque pas sur l'ordinateur.

## Patrimoine complet (lot 6)

**Enveloppes.** Le patrimoine net se lit en quatre enveloppes : `cash`, `pilier3a`, `titres`
(l'ancienne enveloppe « IBKR » : tous les comptes de titres, IBKR, Revolut, autres) et
`crypto`. Tout est valorisé dans la devise de base de l'instance (`HUB_CURRENCY`, CHF par
défaut, fixée à la création de `finance.db` : le hub refuse de démarrer si elle change ensuite,
car les instantanés et les cours enregistrés ne se convertissent pas). Les budgets et les chiffres
clés sont dans cette devise. Un compte en devise est converti au dernier cours de
change connu à la date (BCE par le collecteur « market », ou cours IBKR), une position vaut ses
parts fois son dernier cours, converti de la devise du cours. `kpis` et
`networth/history` signalent les cours qui manquent au lieu d'inventer une valeur.

**IBKR (Flex Query).** Un compte IBKR devient un compte `ibkr:<n°>:titres` (les positions) et
un compte de liquidités par devise (`ibkr:<n°>:CHF`, `ibkr:<n°>:USD`…), créés au premier relevé
qui les cite et ouverts la veille de ce relevé à son solde de départ. Ce qui est écrit :

| Ligne du relevé | Écriture |
|---|---|
| Versement, retrait | `IBKR/DEPOSIT`, catégorie `transfer-own` (un apport) |
| Achat, vente d'un titre | liquidités dans la devise du titre, titres en CHF (cours du jour d'IBKR), l'opération et son cours ; `transfer-titres` |
| Change | deux écritures `IBKR/FX` (une par devise), `transfer-own` |
| Commission | `IBKR/FEE/COMMISSION`, `frais-placement` |
| Dividende, retenue, intérêts | `IBKR/INCOME/…`, `rendement` |
| Positions ouvertes, cours de change | positions et cours du jour du relevé |
| Solde de fin par devise | point de contrôle `CLBD` ; un écart est signalé (`ledger_check_failed`) sans bloquer |

Les relevés quotidiens se chevauchent sans doublon (clé : `transactionID` d'IBKR). Mise en
place :

1. `fin ibkr add-account U1234567 --name "IBKR"` (le n° est en haut du relevé) ;
2. reprise de l'historique : dans le Client Portal, une Flex Query « Activity » (voir
   [collectors.md](collectors.md)) lancée par périodes d'un an au plus, au format XML, dans
   `~/PersonalHub/inbox/ibkr-history/`, puis `fin ibkr import-history /srv/hub/inbox/ibkr-history`.
   Comme pour VIAC, tout est lu avant d'écrire, et le plus ancien relevé ouvre les comptes.

**Cryptos.** Un portefeuille se déclare avec `fin crypto add-wallet ledger-btc --label "Ledger"`
(compte `crypto:ledger-btc`) ; le collecteur « market » relève chaque jour le solde de ses
adresses publiques et le cours (CoinGecko, en CHF) ; Binance, KuCoin et Coinbase ont leur
collecteur. Une crypto détenue chez Revolut passe par le CSV de positions ci-dessous.
Une crypto renommée que Binance remplace par une distribution « Token Swap » (RNDR devenu
RENDER, MATIC devenu POL) est un échange part pour part : le nouveau jeton entre, l'ancien sort,
sans revenu. Chez Coinbase, une crypto reçue de Coinbase Earn (un « send » hors chaîne de
« Coinbase Earn » ou décrit « Earn Task ») est une récompense, pas un dépôt.

**Transactions d'un portefeuille BTC.** Le collecteur dépose aussi chaque transaction confirmée
(net reçu ou envoyé, frais de réseau payés) : elle devient une opération du compte en CHF et
un mouvement de parts, qui donne le prix de revient. Une arrivée de la même quantité de la même
crypto qu'un retrait d'une plateforme (SwissBorg) au plus 5 jours avant prend la valeur du
retrait et s'apparie avec lui (`CRYPTO/RECEIVE`, `transfer-own`) ; sinon elle est valorisée au
dernier cours connu. Un envoi donne `CRYPTO/SEND` et ses frais `CRYPTO/FEE`
(`frais-placement`). Rien de cela n'est un versement au patrimoine. Pour que l'appariement
trouve les retraits, le relevé SwissBorg doit être au registre avant le premier passage du
collecteur qui dépose les transactions.

**Résultat des cryptos depuis l'achat** (`crypto_cost.py`, `holdings.crypto.since_purchase`,
section « Depuis l'achat » du Patrimoine quand la sélection ne contient que des comptes crypto).
La performance du patrimoine mesure une période : une crypto y entre au cours du jour où le hub
la voit. Ici chaque crypto a un prix de revient (coût moyen) commun à tous les comptes crypto,
tiré des mouvements (`crypto_moves` : rôle, crypto, parts, txid ; `crypto_links` : l'autre
côté d'un mouvement, écrit une fois par la source ou par une carte validée, jamais deviné à la
lecture) : un achat ajoute ce qu'il a coûté,
une vente retire sa part du coût et réalise la différence, un mouvement relié entre deux de
mes comptes déplace les parts sans toucher au coût, une récompense entre sans coût, des frais
retirent des parts sans retirer de coût, une arrivée de l'extérieur coûte sa valeur du jour, un
envoi vers l'extérieur retire sa part du coût sans gain ni perte. Les parts tenues sans
historique qui les explique n'ont pas de coût : leur valeur est montrée à part, hors du
résultat. Le même calcul en dollars (chaque montant au change de son jour) donne le résultat en
USD, à comparer avec CoinStats ; converti au change du jour, c'est l'effet des cryptos, et le
reste du résultat en francs l'effet du dollar.

**Performance des cryptos (anciennes mesures).** Deux mesures, dans la réponse de
`/finance/holdings` :
- *globale* : investi = paiements nets de la catégorie « Crypto » (virements vers SwissBorg,
  Binance, Coinbase, KuCoin…, reconnus par les règles, moins ce qui en revient), en CHF au change
  du jour ; résultat = valeur des portefeuilles moins investi, frais compris. Ce qui attend
  chez une plateforme sans relevé compte comme investi sans valeur ;
- *par actif* : prix de revient = valeur en CHF de chaque arrivée sur le portefeuille, le jour
  où le relevé la voit (une baisse retire sa part du coût). Le gain se mesure depuis l'arrivée,
  pas depuis l'achat sur la plateforme.

Un paiement « Crypto » achète une position tenue hors registre : comme « Achats et ventes de
titres », il ne compte pas comme une sortie du patrimoine dans les versements.

**SwissBorg.** Pas d'API : le relevé de compte de l'app (Profil → Documents → Relevé de compte,
format Excel, **depuis l'ouverture du compte**) se dépose tel quel (`.xlsx`) dans la boîte
d'entrée ou par l'import de l'app. Déclare d'abord le compte : `fin crypto add-wallet swissborg
--label SwissBorg` (compte `crypto:swissborg`). Les mouvements sont rejoués depuis le premier :
chaque jour où un solde bouge devient un relevé complet des positions (cryptos, et les francs en
attente en `SYM:CHF`), avec le cours du jour tiré du fichier (contre-valeur ÷ quantité). Les
contre-valeurs sont dans la devise de référence du profil SwissBorg, que nomment les en-têtes
(`Gross amount (USD)`, `Gross amount (CHF)`…) : en francs, elles servent telles quelles ; dans
une autre devise, son change en francs vient des mouvements en francs du fichier. Achat, dépôt, rendement et remise de frais
créditent le net ; vente, retrait et frais périodiques débitent.

**Binance, paires retirées et anciens échanges.** Ce que l'API ne rend plus (une paire retirée
comme BTC/BUSD, ou des échanges anciens que `myTrades` ne sert plus, même sur une paire encore
cotée) se reprend par l'export « Trade History » de Binance (Ordres → Ordre Spot → Historique
des échanges → Exporter, période « Tout » : la liste à l'écran s'arrête à 6 mois, l'export non).
Deux formes sont lues : `Date(UTC),Pair,Side,Price,Executed,Amount,Fee` (chaque exécution) et
l'export français `N° de commande,Durée,Paire,Côté,…` (les exécutions d'un ordre regroupées).
Le fichier entier se dépose tel quel : un ordre déjà au registre (même actif, même quantité, à
un jour près) n'est pas repris, les autres deviennent des échanges du compte `crypto:binance`
avec leurs frais, une seule fois quelle que soit la relecture, valorisés par leur prix (en dollar
pour un stablecoin). Un frais en BNB attend
le cours du jour comme les autres opérations. Le collecteur relit d'abord ce qu'il peut : une
paire déclarée dans `pairs` des secrets est demandée à chaque passage.

Chaque ligne est aussi une opération au registre du compte, en CHF (contre-valeur au change
du jour, le franc tel quel), la quantité en communication, et un mouvement de parts (`trades`)
qui donne le prix de revient comme pour IBKR :

| Ligne | Écriture | Catégorie |
|---|---|---|
| Dépôt, retrait (et ses frais à part) | `SWISSBORG/DEPOSIT`, `SWISSBORG/WITHDRAWAL` | `transfer-own`, appariée au virement de la banque |
| Achat, vente (un échange = une vente + un achat) | `SWISSBORG/TRADE/BUY`, `…/SELL` | `transfer-titres` |
| Rendement | `SWISSBORG/INCOME/YIELD` | `rendement` |
| Frais d'échange, de retrait, sur rendement, périodiques ; remise | `SWISSBORG/FEE/…` | `frais-placement` |

Aucune n'est un versement au patrimoine : le virement de la banque est déjà catégorisé
« Crypto ». Le prix de revient d'une crypto est la valeur de ce qui a été donné en échange (net
des frais d'échange, comptés à part). Un relevé importé avant ces opérations se rejoue depuis
l'archive : `fin imports replay swissborg` (les positions déjà lues sont des doublons).
Redéposer un relevé plus récent ajoute les jours nouveaux (ceux déjà lus sont des doublons) :
il doit toujours couvrir toute la période, sinon les soldes rejoués seraient faux (un solde
négatif fait refuser le fichier).

**Positions saisies à la main (titres et cryptos Revolut, autres).** Les placements Revolut ne
passent pas par PSD2. Déclare le compte une fois :
`fin positions add-account revolut:invest --name "Revolut actions" --institution Revolut`
(`--kind crypto` pour les cryptos), puis dépose quand tu veux un CSV comme :
```
date,account,instrument,name,kind,quantity,price,currency
2026-10-27,revolut:invest,US0378331005,Apple,stock,3,230.10,USD
2026-10-27,revolut:crypto,BTC,,crypto,0.01,,
```
Chaque couple (compte, date) est un relevé complet des positions ; le cours est facultatif
(sinon le dernier cours connu). Le registre ne voit pas d'écriture : l'argent envoyé vers ce
compte compte comme un versement s'il est catégorisé `transfer-titres`.

**Répartition du patrimoine.** `GET /api/finance/lookthrough?dimension=region|sector|currency|holding`
répartit le patrimoine affiché, liquidités comprises (`patrimoine/app/allocation.py`) : un seul
calcul, côté serveur, sur les lignes de la courbe (comptes non masqués par défaut ; `line=` pour
la sélection de l'écran, comme `/performance`). La somme des cases est `total` ; `total + owed`
(dettes et soldes négatifs, à part) est la valeur de la sélection, au centime. Chaque franc
arrive dans une case par un chemin connu : la composition publiée d'un fonds ; les liquidités
d'un compte (« Liquidités », ou la devise du compte) ; une crypto ; sinon ce que l'on sait de
l'instrument (sa classe, sa devise de cotation), dit `estimated`. La part qu'un fonds ne détaille
pas va dans « Non réparti » (`kind: undetailed`), un actif sans fiche dans « Secteur inconnu »,
« Région inconnue » ou « Devise inconnue » (`kind: unknown`). `covered` est la part sûre du
total ; `unpriced` nomme les positions sans cours, hors de la répartition. Deux fichiers de
composition sont reconnus : la liste des lignes publiée par l'émetteur (iShares, Vanguard… : le
fichier doit avoir l'ISIN du fonds dans son nom, par ex. `IE00B3RBWM25_holdings.csv`), ou un CSV
générique `isin,dimension,bucket,weight_pct,on_date`. Le collecteur `market` dépose seul la liste des lignes des fonds détenus (docs/collectors.md, « Compositions des fonds ») ; le hub lui donne leurs ISIN (`FinanceDomain.collector_needs`). Chaque case liste aussi les actifs qui la
composent et leur part (touche une case de la carte de répartition).

**Virements appariés.** Un débit et un crédit de mes comptes à 5 jours au plus s'apparient, par
ordre de confiance : IBAN de contrepartie, référence commune, puis montant seul quand il est
unique dans la fenêtre. Le côté sans catégorie d'une paire compte comme `transfer-own` dans le
budget ; un virement entre mes comptes sans autre côté apparaît dans « À traiter ». Les deux
côtés d'une paire ne comptent pas comme versements du patrimoine, quelle que soit leur
catégorie. Route : `GET /api/finance/transfers` (compteurs seuls pour la portée `aggregates`).

**Abonnements.** Les paiements au même commerçant, au même rythme (semaine, mois, trimestre,
année) et à montant proche deviennent des abonnements, avec leur prochaine échéance et le total
mensuel (`GET /api/finance/recurring`, carte « Abonnements » du Budget). La portée
`aggregates` ne voit que des totaux par catégorie, et rien sous trois abonnements.
`fin derived` recalcule virements et abonnements (c'est fait aussi après chaque import, et
depuis l'app : « Rechercher à nouveau », `POST /api/finance/recurring/refresh`). Le nom est
tiré du libellé bancaire sans date, heure, référence ni numéro de carte. La détection se
trompe parfois : la proposition `set_recurring` (clé de l'abonnement) le renomme, change sa
catégorie ou le retire (`hidden`, « ce n'est pas un abonnement ») et le remet ; ces choix
(`recurring_choices`, en ajout seul, le dernier fait foi) survivent aux recalculs et
`v_recurring` les applique. Un abonnement retiré ne compte nulle part (budget, alertes) et
apparaît sous `removed`.

**Raiffeisen.** L'export camt.053 de Raiffeisen (e-banking → Paiements → Relevés de compte,
format ISO 20022) se lit comme celui de la BCF : déclare le compte avec son IBAN,
`fin accounts add "Raiffeisen épargne" --iban CH… --institution Raiffeisen`, puis dépose le
fichier dans la boîte d'entrée.

## Stratégies

Une stratégie est une décision écrite une fois, en une phrase : sur quoi, quand, le geste prévu
(« Quand Altcoins revient à son prix d'achat, j'en vends 50 % »). **Le hub ne passe jamais
d'ordre** : il prévient, la personne agit chez sa plateforme, le hub constate au journal.

| Genre | Cible | Réglages | Étape atteinte quand |
|---|---|---|---|
| `ladder` vendre par paliers | une crypto, `crypto:alt` (tout sauf bitcoin et stablecoins), `crypto:all` | 1 à 4 paliers (niveau en % du prix d'achat, part à vendre), 10 points d'écart au moins | la valeur dont le prix d'achat est connu atteint le niveau ; un palier à la fois, dans l'ordre |
| `recurring` achat régulier | un instrument tenu, ou `account:<id>` (versements sur un compte de prévoyance) | chaque mois (jour 1 à 28) ou chaque semaine, montant | l'échéance arrive ; un achat (un versement) déjà au journal (jusqu'à 3 jours avant) la coche sans alerte |
| `dip` grosse baisse | un instrument coté | baisse (15 % au moins) sous le plus haut des 90 ou 365 derniers jours, montant | le dernier cours (5 jours au plus) est sous le seuil ; une alerte par baisse, il faut un nouveau plus haut pour la suivante |

- Tables `strategies` et `strategy_steps` (migration 0027) ; règles pures dans
  `patrimoine/model/strategy.py` : des réglages et des chiffres à une date, rien d'autre, pour
  que le même calcul serve à un rejeu sur le passé.
- La vérification tourne dans la tâche de nuit (`patrimoine/app/strategy_watch.py`) : elle
  constate d'abord le journal sur l'étape en cours (close à 80 % du montant prévu), puis ouvre
  l'étape atteinte et demande une notification (`notify.request`, texte générique, lien
  `/#strategy=<étape>`). Un achat régulier pas encore vu reçoit un seul rappel, 3 jours après ;
  il passe (`expired`) quand l'échéance suivante arrive.
- Écrire, modifier, mettre en pause, terminer : proposition `save_strategy` ; répondre à une
  étape (`done`, `later`, `skip`) : `answer_strategy_step`. Lecture : `GET /api/finance/strategies`
  (les stratégies, où elles en sont, et `scopes` : sur quoi elles peuvent porter).
- Le suivi compte des étapes tenues ou passées, jamais un rendement.

### Stratégies repérées (DCA)

Chaque nuit, après la vérification, le hub cherche dans le journal des achats réguliers
(`patrimoine/app/strategy_detect.py`, règles pures dans `patrimoine/model/regular_buys.py`) et
propose la stratégie dans « À valider ». Il ne l'écrit jamais seul. Sans attendre la nuit :
« Chercher maintenant » dans le panneau Stratégies, ou « Actualiser » sur la ligne Stratégies
d'État des sources.

- **Où.** Chaque crypto (achats du journal crypto) et chaque titre d'un compte de titres. Un
  compte de prévoyance (3a) se lit au niveau du compte : ce sont ses versements qui sont
  réguliers (cible `account:<id>`) ; ses achats de fonds, faits par le compte lui-même, ne sont
  pas lus un par un. Une plateforme (IBKR, SwissBorg… : l'établissement d'un compte de titres
  ou de crypto) se lit aussi par ses versements, du côté de la banque : les virements d'un compte
  bancaire dont le texte nomme la plateforme (`patrimoine/app/platform_deposits.py`, alias
  `interactive brokers` pour IBKR). Ils arrivent avec les relevés de la banque, même sans API
  ni relevé de la plateforme ; la cible est son premier compte de titres ou de crypto.
- **Relevé déposé à la main.** Une crypto achetée seulement sur un compte tenu par un relevé
  déposé à la main (SwissBorg) est jugée « en cours » au jour du dernier relevé, pas aujourd'hui.
- **Garde-fous.** Tout doit être vrai à la fois : au moins 4 achats d'affilée chaque mois (6
  chaque semaine) ; chaque écart dans la plage du rythme (26 à 35 jours, 6 à 8 jours) ; chaque
  montant à 15 % au plus de la médiane ; le dernier achat date de moins d'un écart maximal ; aucune
  vente (aucun retrait) pendant la série ; pas plus d'achats hors série que la moitié de la série.
  Plusieurs achats le même jour comptent pour un ; un ancien montant (avant une augmentation) sort
  de la série. Une cible qui a déjà une stratégie d'achat régulier n'est pas proposée. La série
  peut finir à n'importe quel achat du dernier écart maximal : un achat en plus après la dernière
  échéance (un échange, un coup de cœur, un versement complémentaire) ne la cache pas. Côté 3a,
  les achats de fonds (`VIAC/TRADE`, que le compte titres reçoit en entrée) ne sont pas des
  versements.
- **Rien trouvé ?** La ligne Stratégies d'État des sources dit la cible la plus proche, son nombre
  d'achats d'affilée et ce qui lui manque ; `hub finance dca-explain` le dit pour chaque cible
  (des compteurs et des raisons, jamais un montant ni une date).
- **La carte.** Une demande `proposal.request` de `save_strategy` avec `since` (la première
  échéance de la série) et une `create_key` (`finance:strategy-detect:<cible>:<rythme>:<tranche>`,
  tranches de montant d'environ 30 %). Le cœur ne crée qu'une carte par clé : refusée ou expirée,
  elle ne revient pas, sauf si le rythme ou le montant change de tranche. L'aperçu montre chaque
  échéance et ce que le journal en dit (`details.detected`).
- **Validée.** La stratégie porte `origin = 'detected'` (migration 0030) et commence à `since` :
  les échéances déjà passées sont posées tenues (le journal montre l'achat) ou passées
  (`patrimoine/app/strategy_history.py`) ; l'échéance en cours reste à la vérification de nuit.
- Paliers et achats sur creux ne sont pas devinés : une vente ou un gros achat isolé ne dit pas
  quelle règle on suivait.

## Biens hors comptes et frais des fonds

- **Biens.** Un logement, un véhicule, un objet de valeur ou un prêt accordé n'est sur aucun
  compte : il se saisit dans Réglages > Comptes et biens. Tables `goods` et `good_value_records`
  (migration 0028) : une valeur datée, et une variation par an facultative qui la fait évoluer
  entre deux saisies (`patrimoine/app/goods.py`). Proposition `save_good` (créer, corriger la
  valeur, sortir le bien) ; lecture `GET /api/finance/goods`.
- Un bien entre dans le patrimoine net (enveloppe `biens`, présente seulement quand un bien
  existe) et dans la répartition (« Biens »). Il n'entre jamais dans le rendement : une
  estimation n'est ni un gain ni une perte.
- **Frais des fonds.** Table `fund_fees` (migrations 0029, 0031) : le TER d'un fonds, en % par
  an, relevé par le collecteur « market » sur le site d'une plateforme ou du fonds (fichier
  `isin,ter_pct,origin,on_date`, `patrimoine/infra/fee_file.py` ; `source = 'issuer'`, avec le
  site dans `origin`) ou saisi par la proposition `set_fund_fee` (`source = 'user'`). Une saisie
  l'emporte toujours sur un TER relevé ; un TER relevé identique au précédent n'ajoute rien.
  `GET /api/finance/fees` donne, pour les fonds détenus, la valeur, le TER, sa source, son site
  et son jour, le coût par an, la valeur couverte et non couverte, et l'écart de valeur finale
  sur 30 ans à 5 % par an avant frais (`patrimoine/app/fees.py`). Un fonds dont aucun site ne
  publie le TER reste « frais inconnus » : le hub n'en devine aucun et ne propose aucun autre
  fonds. Voir [collectors.md](collectors.md) pour la cascade des sites.

## Autres commandes

| Commande | Rôle |
|---|---|
| `fin accounts add|list|open` | comptes (`add` passe par une proposition `create_account`) ; `open` crée un solde d'ouverture à la main |
| `fin categories add|list` | catégories, créées par une proposition `create_category` |
| `fin rules list [--all]` · `fin rules run` · `fin rules packs list\|install` · `fin rules export FICHIER` | règles de catégorisation |
| `fin imports list [--status …]` · `fin imports retry [ID…]` | suivi et rejeu des imports |
| `fin watch-inbox --once` | un passage de la boîte d'entrée |
| `fin verify-ledger` | chaîne et empreintes, code 1 au moindre écart |
| `fin rebuild-fts` | index de recherche, après une restauration |
| `fin viac add-portfolio N° --name …` · `fin viac import-history DOSSIER` | comptes et reprise VIAC |
| `fin rebuild --out DOSSIER` · `fin compare BASE` | reconstruction par rejeu et comparaison |
| `fin golden save [--as-of JOUR] [--out FICHIER]` · `fin golden check [FICHIER]` | étalon des agrégats (patrimoine, positions, performance, ruptures, budget, dettes) figé avant une mise à jour, vérifié après : code 1 au moindre écart, chaque écart nommé (section, clé, avant, après) ; une table ou un chiffre de performance apparus depuis la photo, à toute profondeur, ne sont pas des écarts ; rien que des chiffres et des identifiants dans le fichier |
