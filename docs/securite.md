# Sécurité

Ce que le hub protège, contre qui, et comment. Un hub sert une seule personne ; ses données ne
quittent pas sa machine, sauf les sauvegardes chiffrées qu'elle choisit d'envoyer ailleurs.

## Ce qu'on protège

- Les données des domaines : écritures, soldes, contreparties, documents.
- Les secrets : identifiants des banques et des plateformes, clés d'API, mot de passe restic.
- L'intégrité du registre : une écriture effacée ou modifiée en douce doit se voir.

## Qui peut atteindre le hub

- **Réseau** : l'app n'est joignable que par le tailnet (Tailscale), jamais depuis Internet.
  `deploy/tailscale-acl.hujson` ne laisse que le propriétaire atteindre le port 443 du nœud
  `tag:hub` ; Tailscale termine le TLS.
- **L'app** : une session ne s'ouvre que par une passkey (WebAuthn, Face ID). La première
  s'inscrit avec un code à usage unique (`hub auth bootstrap-code`) ; une seconde passkey sert
  de secours. En ajouter ou en retirer une (`DELETE /auth/passkeys/{id}`) demande le Face ID
  d'une passkey en place, jamais la session seule ; la dernière reste, et une passkey retirée
  ferme ses sessions. Le cookie de session n'est gardé en base que par son empreinte.
- **Derrière Caddy** : le hub ne croit les en-têtes `X-Forwarded-*` que depuis
  `server.forwarded_allow_ips` (le réseau du mandataire), jamais de partout : la limite de débit
  par adresse tient. Un corps envoyé (relevé, son) se lit en flux et s'arrête à la limite.
- **L'assistant de la maison** reconnaît ses appelants (le hub, Domia, un Raccourci) à leur
  jeton et en déduit pour qui chacun parle ; le hub présente `assistant.token` de
  `secrets.enc.yaml` et ne nomme jamais la personne. L'adresse n'est qu'une seconde barrière.
- **Les programmes** (assistant, collecteurs, Claude) : un jeton à portée et à date de fin
  ([D-017](decisions.md)). Le jeton n'est montré qu'une fois et gardé par son empreinte ; un
  jeton fini est refusé, une alerte prévient 14 jours avant, `hub token rotate` le renouvelle.
  Portées : `<domaine>:read`, `<domaine>:aggregates`, `<domaine>:propose`, `core:collector`,
  `core:propose` (proposer un lien, entre deux objets que le jeton lit), `core:auto` (suivre un
  palier automatique, jamais avec une portée qui lit des textes, [D-028](decisions.md)) ;
  la portée `app` n'existe que par une session passkey.

- **Le widget d'écran d'accueil** (éteint par défaut) : un widget ne peut garder ni jeton ni
  session. Avec `HUB_WIDGET_LOGINS` (`auth.widget_logins`), un appareil du tailnet dont le
  login Tailscale est dans la liste lit sans jeton les seules routes `/widget/`
  (`GET /api/finance/widget/budget`) : le budget du mois tel que l'écran Budget le montre,
  soit les catégories une à une (dépensé, cible, reste), les charges fixes (payée ou pas, le
  jour et le montant), leurs icônes et le flux du mois. C'est plus que des totaux : une catégorie d'une
  seule écriture laisse lire son montant et son jour. Jamais une écriture elle-même (libellé,
  contrepartie, compte). Un jeton d'agrégats qui lit cette route n'a que les totaux.
  Le login vient de l'en-tête `Tailscale-User-Login`, que `tailscale serve` pose et retire à
  qui l'enverrait ; il n'ouvre aucune autre route, et aucun jeton ne peut recevoir la portée
  `…:widget`. Ce que ça change : sur ces routes, la barrière est le tailnet seul (un appareil
  à toi, déverrouillé, Tailscale allumé), plus un secret.

## Ce qu'un programme peut faire

- **Lire** : un jeton `…:aggregates` (celui de Claude) ne voit que des totaux, jamais une
  écriture ; une catégorie ou un mois de moins de 3 écritures est fondu ou masqué. Claude ne
  lit jamais les transactions individuelles. Un jeton `documents:household` (celui de la
  bibliothèque de l'assistant, qui répond à tout le foyer) ne lit que les fiches d'objets et
  les documents marqués « foyer » ; un document reçu reste privé tant qu'on ne l'a pas marqué.
  Limite connue (audit du 10/11, X3) : deux totaux lus à quelques minutes d'écart diffèrent du
  montant de l'écriture arrivée entre les deux. Un jeton d'agrégats peut donc déduire un
  montant isolé, sans son libellé ni sa contrepartie ; ce n'est pas une lecture d'écriture.
- **Écrire** : jamais directement. Un outil de l'assistant crée une proposition ; l'effet
  n'a lieu qu'après validation dans l'app, un Face ID par lot, sur un défi qui porte
  l'empreinte du lot (le Double Sas, voir [architecture.md](architecture.md)). Une proposition
  qui a changé entre l'aperçu et la validation revient avec une nouvelle révision.
- **Texte de tiers** : un libellé bancaire est une donnée, jamais une instruction ; les
  réponses de l'assistant qui en contiennent le disent (`external_text`). Ce qu'un programme
  propose passe par une carte quoi qu'il déclare, sauf un jeton à qui la personne a donné
  `core:auto` ([D-028](decisions.md)).

## Secrets

- Une clé age par instance (0400, sur le disque chiffré). `secrets.enc.yaml` est chiffré vers
  elle ; l'API chiffre un secret à la saisie et ne le relit jamais.
- Les originaux importés sont archivés chiffrés (`archive/<domaine>/`).
- Le kit de secours (clé et `secrets.enc.yaml` hors de la machine) :
  [exploitation/kit-de-secours.md](exploitation/kit-de-secours.md).

## Intégrité

- Tables protégées en ajout seul : triggers anti `UPDATE` et `DELETE`, `INSERT OR REPLACE`
  interdit. `hub verify` contrôle les triggers.
- Journal chaîné : chaque ligne protégée a son empreinte versionnée et chaque maillon porte le
  précédent ; `hub verify` rejoue la chaîne chaque nuit.
- Une base se reconstruit par rejeu depuis l'archive et se compare à l'originale
  (`hub finance rebuild`, `hub finance compare`).

## Journaux et dépôt

- Les journaux n'ont jamais de montant, libellé, IBAN, solde ni contrepartie : le filtre de
  `hub.platform.logging` retire ces clés, un test le vérifie.
- Aucune donnée réelle dans le dépôt, la CI ni les tests : des données fictives générées par du
  code (`scripts/demo_data.py`). `scripts/check_no_data.sh` et gitleaks le vérifient.
- Montants en entiers (centimes) avec leur devise, jamais de flottant.

## L'app web

- CSP stricte servie par Caddy : `default-src 'self'`, aucun script en ligne, aucune ressource
  extérieure, `frame-ancestors 'none'`.
- Les identifiants viennent du serveur : l'app n'en invente ni n'en dérive.

## Dépendances et images

- `pip-audit` et Dependabot sur les dépendances ; Trivy analyse les images publiées sur GHCR.
- Une image publiée ne se reconstruit pas ; `make deploy` vérifie sa version avant de
  l'utiliser, essaie la nouvelle version sur des données fictives et revient seul à la
  précédente au moindre échec ([exploitation/versions.md](exploitation/versions.md)).
