# Étape B — le savoir-faire Salesforce — plan de réalisation

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal :** Un humain décide de chaque relance dans Salesforce (Approuver, Reporter, Annuler, en corrigeant l'objet et le texte s'il le veut). Le pont applique la décision dans agent-relances, qui recontrôle tout. La fiche client montre la chronologie des emails, factures, relances et réponses.

**Architecture :** Le côté Salesforce est en métadonnées versionnées dans `force-app/` : champs, règles de validation, listes, rapport, Flow à écran « Décider », Flow déclenché « Relance bloquée », classe Apex et composant Lightning (LWC) de chronologie sur une page Lightning du compte. Le côté Python gagne un module `decisions.py`. Il lit les décisions dans Salesforce, les applique par `validate_reminder`, `ReminderStore.postpone` et `ReminderStore.cancel`, puis renvoie le statut. La commande `appliquer-decisions` le lance. `synchroniser` réapplique les décisions après chaque remise à zéro de l'espace, et ne réécrit plus ce que l'humain possède.

**Tech Stack :** Salesforce CLI (`sf`) ; métadonnées au format source, API 62.0 ; Flow ; Apex et tests Apex ; LWC. Côté Python : 3.12, uv, pytest, simple-salesforce, et les agents installés depuis Git.

**Spec :** `docs/superpowers/specs/2026-11-30-agent-salesforce-design.md`, partie « Étape B ».

## Global Constraints

- Branche `etape-b`, partie de `main` (51a9123). Rien n'est poussé sans l'accord de Michael.
- Organisation réelle : alias `atelier-lumiere` (Developer Edition, fr_FR, EUR). `sf org display` masque le jeton, le pont le lit par `sf org auth show-access-token`. N'afficher **jamais** un jeton ni une clé.
- Trois décisions, et elles seules, correspondant aux statuts d'agent-relances : **Approuver** (`validee`), **Reporter** (`reportee`, de 1 à 90 jours, 7 par défaut), **Annuler** (`annulee`, raison obligatoire).
- **Le code a le dernier mot** : une relance approuvée n'est « Validée » dans Salesforce qu'après un `validate_reminder` réussi. Si le contrôle refuse, le statut devient **« Bloquée par le contrôle »**, la raison est écrite en clair dans `Raison_Controle__c`, `Decision__c` est vidé et la relance revient à l'humain.
- **Rien n'est jamais envoyé** : une relance validée produit seulement le fichier `.eml` de la boîte d'envoi de l'espace de démo, comme dans agent-relances.
- **agent-factures reste la seule source de vérité** sur les montants : aucun montant ne se modifie dans Salesforce.
- **Ce que l'humain possède dans Salesforce n'est jamais écrasé par le pont.** Pour une `Relance__c` qui existe déjà et que l'agent garde « à valider », le pont n'envoie ni `Objet__c`, ni `Texte__c`, ni `Statut__c`, ni `Raison_Controle__c`.
- Couverture Apex : **au moins 75 %**, comme l'exige Salesforce. Objectif : 90 %.
- Tests Python sans réseau ni clé, et 151 tests existants toujours verts. Le marqueur `salesforce` reste exclu par défaut.
- Garder le vrai code retour : `uv run pytest -q; echo rc=$?`, jamais `| tail` sans `pipefail`.
- Tout le texte visible est en français : libellés, messages et README.
- Les commits sont en français et se terminent par `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.

## Review Focus

1. **Remise à zéro de l'espace entre une décision et son application.** `synchroniser` refait l'espace, puis réapplique les décisions lues dans Salesforce. Une relance déjà « Validée » le reste, sans doublon ni nouveau numéro R- (Task 5).
2. **Texte corrigé par l'humain avec un mauvais montant.** Le contrôle refuse la relance, qui passe en « Bloquée par le contrôle » avec la raison, sans eml. Une nouvelle décision corrigée passe ensuite (Task 4).
3. **Facture payée entre la préparation et la décision.** `validate_reminder` annule la relance, et Salesforce affiche « Annulée » avec la raison « facture payée entre-temps » (Task 4).
4. **Décision sur une relance inconnue de l'espace**, par exemple une fiche créée à la main ou un R- disparu. Elle est ignorée avec un avertissement dans le rapport, sans plantage (Task 4).
5. **Relance « Bloquée » puis resynchronisation sans nouvelle décision.** Le statut « Bloquée » et la raison restent dans Salesforce et ne sont pas remis à « À valider » (Task 5).

---

### Task 1: champs, règles, listes et rapport

**Files :**
- Create : sous `force-app/main/default/objects/Relance__c/fields/`, les fichiers `Decision__c`, `Report_Jours__c`, `Raison_Annulation__c`, `Raison_Controle__c` et `Date_Preparation__c` (`.field-meta.xml`).
- Create : `force-app/main/default/objects/Case/fields/Date_Reception__c.field-meta.xml` et `force-app/main/default/objects/Opportunity/fields/Date_Reception__c.field-meta.xml`.
- Create : `force-app/main/default/objects/Relance__c/validationRules/Validee_Seulement_Si_Approuvee.validationRule-meta.xml` et `Raison_Si_Annulation.validationRule-meta.xml`.
- Create : `force-app/main/default/objects/Facture__c/listViews/Impayees.listView-meta.xml` et `force-app/main/default/objects/Relance__c/listViews/En_Attente_De_Decision.listView-meta.xml`.
- Create : `force-app/main/default/reports/Atelier_Lumiere/Impayes_Par_Client.report-meta.xml`, le dossier `Atelier_Lumiere.reportFolder-meta.xml`, et le type de rapport s'il en faut un.
- Modify : `Relance__c/fields/Statut__c.field-meta.xml` (valeur ajoutée), `permissionsets/Pont_Agents.permissionset-meta.xml`, les mises en page `Relance__c` et `Case`.
- Test : `tests/test_metadonnees.py`.

**Valeurs :**
- `Decision__c` : liste de choix **Approuver, Reporter, Annuler**, non restreinte au vide (le vide veut dire « pas de décision »).
- `Report_Jours__c` : Number(2,0), 7 par défaut.
- `Raison_Annulation__c` : Text(255).
- `Raison_Controle__c` : LongTextArea(4000).
- `Date_Preparation__c` : Date.
- `Date_Reception__c` : DateTime sur Case et Opportunity.
- Valeur de `Statut__c` ajoutée **« Décision enregistrée »**, juste après « À valider ». L'ordre final : À valider, Décision enregistrée, Validée, Reportée, Annulée, À traiter par un humain, Bloquée par le contrôle.
- Règle `Validee_Seulement_Si_Approuvee` : erreur si `ISPICKVAL(Statut__c, "Validée") && !ISPICKVAL(Decision__c, "Approuver")`. Message : « Une relance ne passe à Validée qu'après une décision Approuver. »
- Règle `Raison_Si_Annulation` : erreur si `ISPICKVAL(Decision__c, "Annuler") && ISBLANK(Raison_Annulation__c)`. Message : « Indiquez la raison de l'annulation. »
- Liste « Impayées » : factures dont `Statut_Paiement__c` est différent de « Payée ».
- Liste « En attente de décision » : relances dont le statut est « À valider » ou « Bloquée par le contrôle ».
- Rapport « Impayés par client » : récapitulatif des `Facture__c` impayées, groupées par compte, avec la somme de `Montant_TTC__c`. Le type de rapport exact se vérifie sur l'organisation. Si le type standard du master-detail est refusé, créer un type sur mesure `Factures_Avec_Compte`.
- `Pont_Agents` : lecture et écriture sur chaque nouveau champ.
- Mises en page : les nouveaux champs de décision vont dans une section « Décision » de la relance. `Date_Reception__c` va sur la Case.

- [ ] **Step 1 : tests qui échouent.** Ajouter à `CHAMPS` les 7 champs avec leur type. Ajouter les tests suivants :
  - `test_decisions_de_relance` : les valeurs de `Decision__c` valent `["Approuver", "Reporter", "Annuler"]`.
  - `test_statut_decision_enregistree` : mettre à jour la liste `STATUTS` avec le nouvel ordre.
  - `test_regles_de_validation` : les deux règles existent, sont actives et leurs formules contiennent `"Validée"`/`"Approuver"` et `"Annuler"`/`ISBLANK`.
  - `test_listes` : les deux listes existent.
  - `test_permset_couvre_les_champs_de_decision` : les 7 champs ont `editable=true` dans `Pont_Agents`.

  Commande : `uv run pytest tests/test_metadonnees.py -q`. Attendu : FAIL.
- [ ] **Step 2 : écrire les métadonnées** avec les valeurs ci-dessus.
- [ ] **Step 3 :** `uv run pytest -q; echo rc=$?`. Attendu : tout passe, rc=0.
- [ ] **Step 4 : déployer.** Lancer `sf project deploy start --target-org atelier-lumiere`. Attendu : « Deploy Succeeded ». Corriger les métadonnées si Salesforce refuse, et noter chaque correction dans le rapport.
- [ ] **Step 5 : commit** `feat: champs de décision, règles, listes et rapport des impayés`.

### Task 2: Flows « Décider la relance » et « Relance bloquée »

**Files :**
- Create : `force-app/main/default/flows/Decider_Relance.flow-meta.xml` (Flow à écran).
- Create : `force-app/main/default/quickActions/Relance__c.Decider.quickAction-meta.xml`.
- Create : `force-app/main/default/flows/Relance_Bloquee_Tache.flow-meta.xml` (Flow déclenché par la mise à jour d'un enregistrement).
- Create : `force-app/main/default/flowtests/Relance_Bloquee_Tache_Test.flowtest-meta.xml`, si l'organisation accepte les tests de Flow. Sinon, le test Apex de la Task 3 couvre ce Flow.
- Modify : la mise en page `Relance__c` (bouton « Décider »).
- Test : `tests/test_metadonnees.py`.

**Comportement du Flow `Decider_Relance`** (variable d'entrée `recordId`) :
- **Si le statut n'est ni « À valider » ni « Bloquée par le contrôle »** : un seul écran affiche « Cette relance a déjà été traitée. » et le Flow s'arrête.
- **Sinon, écran 1 « Relire la relance »** :
  - l'objet (`Objet__c`) et le texte (`Texte__c`) sont modifiables, préremplis ;
  - montant, palier, ton et factures sont affichés en lecture seule ;
  - si la relance a été bloquée, la raison du contrôle s'affiche en tête.
- **Écran 2 « Votre décision »** :
  - choix unique entre « Approuver », « Reporter » et « Annuler » ;
  - si « Reporter » : nombre de jours, de 1 à 90, 7 par défaut ;
  - si « Annuler » : raison obligatoire.
- **Mise à jour** de la relance :
  - `Objet__c` et `Texte__c` ;
  - `Decision__c`, ainsi que `Report_Jours__c` ou `Raison_Annulation__c` selon le choix ;
  - `Statut__c` passe à « Décision enregistrée » ;
  - `Raison_Controle__c` est vidé.
- **Écran final** : « Décision enregistrée. Le pont la fera contrôler par agent-relances au prochain passage. »

**`Relance_Bloquee_Tache`** : quand `Statut__c` devient « Bloquée par le contrôle », le Flow crée une Task sur la relance pour son propriétaire.
- Objet de la tâche : « Relance bloquée par le contrôle : {Name} ».
- Description : `Raison_Controle__c`.
- Statut : « Not Started ».

- [ ] **Step 1 : tests qui échouent.**
  - `test_flow_decider` : vérifier le type de processus `Flow`, la variable `recordId` en entrée et les trois choix « Approuver », « Reporter » et « Annuler » présents dans le XML.
  - `test_flow_bloquee` : vérifier un déclencheur sur `Relance__c` en mise à jour, la condition sur « Bloquée par le contrôle » et la création d'une `Task`.
  - `test_action_decider` : l'action rapide `Relance__c.Decider` pointe vers le Flow `Decider_Relance`.
- [ ] **Step 2 : écrire les Flows et l'action**, puis vérifier avec `uv run pytest -q; echo rc=$?`.
- [ ] **Step 3 : déployer**, puis activer les deux Flows : leur `status` doit être `Active` dans le XML. Attendu : « Deploy Succeeded ».
- [ ] **Step 4 : vérification réelle, sans navigateur.** Prendre une relance « À valider ».
  - Faire un `sf data update record` qui passe `Statut__c` à « Bloquée par le contrôle » avec une raison. Une Task « Relance bloquée par le contrôle : R-… » doit exister, vérifié en SOQL.
  - Remettre la relance « À valider » et supprimer la tâche.
  - Le Flow à écran se vérifie plus tard à l'écran (Task 6).
- [ ] **Step 5 : commit** `feat: Flow « Décider la relance » et tâche quand le contrôle bloque`.

### Task 3: chronologie du client (Apex + LWC + page Lightning)

**Files :**
- Create : `force-app/main/default/classes/ChronologieClient.cls` et `ChronologieClient_Test.cls`, chacun avec son `-meta.xml`.
- Create : `force-app/main/default/lwc/chronologieClient/` (`.html`, `.js`, `.js-meta.xml`).
- Create : `force-app/main/default/flexipages/Fiche_Client_Atelier.flexipage-meta.xml`.
- Modify : `Pont_Agents` (accès à la classe `ChronologieClient`).
- Test : `tests/test_metadonnees.py` pour la présence ; tests Apex dans l'organisation.

**Interfaces :**
- Produces (Apex) : `public with sharing class ChronologieClient`, avec la méthode `@AuraEnabled(cacheable=true) public static List<Evenement> pour(Id compteId)`.
- `Evenement` contient : `Datetime quand`, `String genre` (« Email », « Facture », « Relance » ou « Réponse »), `String titre`, `String detail`, `Id ficheId`.
- Tri du plus récent au plus ancien, 200 événements au plus.

**Sources de la chronologie :**

| Genre | Fiches | Date utilisée |
|---|---|---|
| Email | Cases et Opportunities du compte | `Date_Reception__c`, sinon `CreatedDate` |
| Facture | `Facture__c` | `Date_Emission__c` |
| Relance | `Relance__c` | `Date_Preparation__c`, sinon `CreatedDate` |
| Réponse | Tasks dont le `WhatId` est une relance du compte et dont l'objet commence par « Réponse du client » | `CreatedDate` |

Détails à afficher :
- Facture : montant TTC et statut de paiement.
- Relance : statut et montant.

**LWC `chronologieClient`** (cible `lightning__RecordPage` sur `Account`) :
- appelle `ChronologieClient.pour` par `@wire` avec `recordId` ;
- affiche une liste verticale datée (`lightning-card` titrée « Chronologie du client ») avec une icône par genre ;
- chaque titre renvoie vers sa fiche ;
- affiche « Aucun événement » quand la liste est vide.

**FlexiPage :**
- page d'enregistrement `Account` en deux colonnes ;
- à gauche, les onglets standard « Associé » et « Détails » ;
- à droite, `chronologieClient` au-dessus de l'activité ;
- activée comme page par défaut de l'organisation pour `Account`. Si l'activation par métadonnée n'est pas possible, dire dans le rapport comment l'activer (Setup → Lightning App Builder → Activation).

- [ ] **Step 1 : écrire le test Apex `ChronologieClient_Test`.** Il crée 1 compte, 1 Case, 1 Opportunity, 1 facture, 1 relance et 1 tâche de réponse sur la relance, plus 1 tâche hors sujet qui ne doit pas sortir. Il vérifie :
  - 5 événements ;
  - l'ordre décroissant ;
  - les 4 genres présents ;
  - une liste vide pour un compte sans rien ;
  - le cas d'une Case sans `Date_Reception__c`, qui prend `CreatedDate`.

  Le même test couvre `Relance_Bloquee_Tache` : passer une relance à « Bloquée par le contrôle » crée 1 Task.
- [ ] **Step 2 : écrire la classe, le LWC et la FlexiPage**, puis les tests de présence Python.
- [ ] **Step 3 : déployer et lancer les tests Apex.**
  - `sf project deploy start --target-org atelier-lumiere`.
  - `sf apex run test --target-org atelier-lumiere --test-level RunLocalTests --code-coverage --result-format human --wait 10`.
  - Attendu : tous les tests passent, couverture de `ChronologieClient` ≥ 90 % et couverture de l'organisation ≥ 75 %. Noter les chiffres dans le rapport.
- [ ] **Step 4 :** `uv run pytest -q; echo rc=$?`.
- [ ] **Step 5 : commit** `feat: chronologie du client (Apex, LWC, page Lightning du compte)`.

### Task 4: lire et appliquer les décisions (Python)

**Files :**
- Create : `src/agent_salesforce/decisions.py`.
- Modify :
  - `src/agent_salesforce/crm.py` (lecture des relances) ;
  - `tests/faux_crm.py` (même lecture, mise à jour partielle) ;
  - `src/agent_salesforce/correspondance/relances.py` (`Date_Preparation__c`) ;
  - `src/agent_salesforce/correspondance/emails.py` (`Date_Reception__c` sur Case et Opportunity, en ISO 8601).
- Test : `tests/test_decisions.py`, `tests/test_faux_crm.py`, et les tests de correspondance existants.

**Interfaces :**
- Produces :
  - `crm.EtatRelance` : dataclass gelée avec `id_externe: str`, `statut: str`, `decision: str | None`, `report_jours: int | None`, `raison_annulation: str | None`, `objet: str | None`, `texte: str | None`.
  - `Crm.relances_du_pont() -> list[EtatRelance]`. C'est une nouvelle méthode du Protocol. `SalesforceCrm` l'implémente par une requête SOQL sur `Relance__c WHERE Id_Agent__c != null`, et `FauxCrm` à partir de ses fiches.
  - `FauxCrm.envoyer` fusionne désormais les champs envoyés dans la fiche existante, comme un upsert Salesforce. Une valeur `None` explicite vide le champ.
- Produces dans `decisions.py` :
  - `Decision` : dataclass gelée avec `reference: str` (« R-00013 »), `choix: str` (« Approuver », « Reporter » ou « Annuler »), `report_jours: int`, `raison: str | None`, `objet: str` et `texte: str`.
  - `decisions_a_appliquer(etats: list[EtatRelance]) -> list[Decision]`. Elle garde les états dont `decision` est renseignée **et** dont le statut est « Décision enregistrée ». Le choix « Reporter » sans nombre de jours vaut 7.
  - `ResultatDecision` : dataclass gelée avec `reference: str`, `statut: str` (le libellé Salesforce final), `raison: str | None` et `eml: str | None`.
  - `appliquer(decisions: list[Decision], chemins: Chemins, aujourd_hui: date) -> tuple[list[ResultatDecision], list[str]]`. Elle renvoie les résultats et les avertissements.
  - `fiches_de_retour(resultats: list[ResultatDecision]) -> list[Fiche]` : une Fiche `Relance__c` partielle par résultat.
- Consumes :
  - `agent_relances.prepare.validate_reminder(store, source, reminder_id, subject, body, outbox, today)` ;
  - `ReminderStore.postpone(reminder_id, days, today)` et `ReminderStore.cancel(reminder_id, today)`, plus `store.log(reminder_id, "annulee", {"raison": …})` ;
  - `sources._bases_relances(chemins)`. La rendre publique sous le nom `bases_relances` et garder l'ancien nom.
  - La boîte d'envoi de l'espace est un nouveau champ `Chemins.boite_envoi`, sous `espace/boite_envoi`, créé par `reinitialiser`.

**Règles de `appliquer` :**
- Le `reminder_id` est le numéro de la référence (R-00013 → 13).
- Si la relance est absente de l'espace, ou n'y est plus « à valider » : pas de résultat, un avertissement « R-00013 : introuvable ou déjà traitée dans agent-relances, décision ignorée ».
- **Approuver**, puis `validate_reminder` avec l'objet et le texte venus de Salesforce :
  - si `ok` : « Validée », eml = chemin rendu ;
  - si `cancelled` : « Annulée », raison = problèmes joints ;
  - sinon : « Bloquée par le contrôle », raison = problèmes joints par « \n ».
- **Reporter** : `postpone`, statut « Reportée ».
- **Annuler** : `cancel` plus un `log` de la raison, statut « Annulée ».
- **Bloquée** : la fiche de retour porte `Decision__c: None` et `Raison_Controle__c`.
- **Validée, Reportée ou Annulée** : la fiche de retour porte `Statut__c`, plus `Raison_Controle__c: None`. Pour une annulation par le contrôle, `Raison_Controle__c` contient la raison.
- La fiche de retour ne passe **pas** par `propres()` : les `None` doivent partir dans l'envoi.

- [ ] **Step 1 : tests qui échouent**, dans `tests/test_decisions.py`, avec l'espace de démo réel remis à zéro (`reinitialiser`) et la date du 15/10/2026. Pas d'appel à Claude : préparer les relances avec le secours sans modèle si `preparer_relances` le permet, sinon fabriquer une relance « à valider » dans la base de l'espace avec les fabriques existantes. Tests :
  - `test_approuver_valide_et_ecrit_l_eml` : statut « Validée », fichier `.eml` présent, base agent-relances à `validee`.
  - `test_texte_corrige_au_mauvais_montant_est_bloque` (Review Focus 2) : statut « Bloquée par le contrôle », raison non vide, pas d'eml, base toujours « à valider ».
  - `test_facture_payee_entre_temps_annule` (Review Focus 3) : marquer la facture payée dans la base factures de l'espace avant d'appliquer.
  - `test_reporter_et_annuler` : `reportee` avec `postponed_until` = date + 7 ; `annulee` avec la raison dans le journal.
  - `test_reference_inconnue_avertit` (Review Focus 4).
  - `test_decisions_a_appliquer_filtre` : ignore une décision sur un statut « Validée » et un état sans décision.
  - `test_fiches_de_retour_vident_la_decision_si_bloquee` : la fiche contient la clé `Decision__c` avec la valeur `None`.
  - `test_faux_crm_fusionne_et_vide` dans `test_faux_crm.py`.

  Commande : `uv run pytest tests/test_decisions.py tests/test_faux_crm.py -q`. Attendu : FAIL.
- [ ] **Step 2 : implémenter.** Ajouter aussi `Date_Preparation__c` (à partir de `prepared_on`) dans `fiche_relance` et `Date_Reception__c` (à partir de `received_at`) dans les fiches Case et Opportunity d'un email. Mettre à jour les tests de correspondance concernés.
- [ ] **Step 3 :** `uv run pytest -q; echo rc=$?`. Attendu : rc=0.
- [ ] **Step 4 : commit** `feat: le pont applique dans agent-relances les décisions prises dans Salesforce`.

### Task 5: `appliquer-decisions`, et `synchroniser` qui respecte l'humain

**Files :**
- Modify : `src/agent_salesforce/synchro.py`, `src/agent_salesforce/cli.py`.
- Test : `tests/test_synchro.py`, `tests/test_cli.py`.

**Interfaces :**
- Produces :
  - `appliquer_decisions(config: Config, crm: Crm) -> RapportDecisions`. Elle travaille sur l'espace **tel qu'il est**, sans remise à zéro. S'il n'existe pas, elle lève `EspaceRefuse("Lancez d'abord synchroniser.")`.
  - `RapportDecisions` porte `resultats`, `avertissements`, `erreurs` et `appels`, avec une méthode `texte()` en français. Une ligne par relance, par exemple : « R-00013 : Validée — email prêt (non envoyé) : <chemin> » ou « R-00007 : Bloquée par le contrôle — <raison> ».
  - Commande CLI `appliquer-decisions`. Code retour 0, ou 1 si un envoi a échoué. Aucune clé Claude n'est demandée.
- **`synchroniser` change ainsi :**
  1. Remise à zéro de l'espace.
  2. Lecture des trois agents, comme avant.
  3. `etats = crm.relances_du_pont()`.
  4. Réapplication des décisions : les `Decision__c` renseignées dont le statut est « Décision enregistrée », « Validée », « Reportée » ou « Annulée ». Les annulations faites par le contrôle (statut « Annulée » avec `Raison_Controle__c` non vide) se rejouent d'elles-mêmes, car la facture est payée dans l'instantané. Ne pas les réappliquer.
  5. Relecture des relances de l'espace.
  6. Construction des fiches. Pour une `Relance__c` déjà présente dans `etats` et dont l'agent est encore à « à valider », retirer `Objet__c`, `Texte__c`, `Statut__c` et `Raison_Controle__c` de la fiche.
  7. Envoi des fiches, plus les fiches de retour des décisions appliquées.
  8. Le `Rapport` gagne un compteur `decisions_reappliquees`.

- [ ] **Step 1 : tests qui échouent**, avec `FauxCrm` et l'API Claude simulée comme dans les tests de synchro existants.
  - `test_appliquer_decisions_bout_en_bout` : synchroniser, poser une décision « Approuver » dans `FauxCrm`, `appliquer_decisions`. La fiche finit « Validée » et l'eml existe.
  - `test_resynchroniser_garde_la_validation` (Review Focus 1) : après le test précédent, `synchroniser` à nouveau. La relance reste « Validée », le nombre de `Relance__c` ne change pas et l'agent est à `validee`.
  - `test_resynchroniser_garde_texte_et_blocage` (Review Focus 5) : une relance « à valider » au texte modifié dans `FauxCrm`, et une autre « Bloquée par le contrôle » avec sa raison. Après `synchroniser`, le texte, le statut et la raison sont inchangés.
  - `test_cli_appliquer_decisions_sans_espace` : code 2 et message « Lancez d'abord synchroniser. ».
- [ ] **Step 2 : implémenter.**
- [ ] **Step 3 :** `uv run pytest -q; echo rc=$?`. Attendu : rc=0.
- [ ] **Step 4 : commit** `feat: commande appliquer-decisions ; synchroniser réapplique les décisions et respecte l'humain`.

### Task 6: en vrai, mesures, captures et README

- [ ] **Step 1 : déploiement complet et tests Apex**, comme à la Task 3. Noter le nombre de tests Apex et la couverture.
- [ ] **Step 2 : test d'intégration** `tests/test_salesforce_reel.py::test_decision_approuver_en_vrai`, avec le marqueur `salesforce`.
  - Partir d'une Matinee minimale, envoyer, poser `Decision__c=Approuver` et `Statut__c=Décision enregistrée` par l'API, puis `appliquer_decisions`.
  - Vérifier par SOQL que la relance est « Validée » et que `Decision__c` vaut toujours « Approuver ».
  - Nettoyer à la fin.
  - Commande : `uv run pytest -m salesforce -q; echo rc=$?`.
- [ ] **Step 3 : démo réelle.**
  - `uv run agent-salesforce synchroniser`.
  - Dans Salesforce, un humain (Michael, ou le contrôleur à l'écran) ouvre R-00013 → « Décider » → Approuver. Il ouvre une autre relance et met un mauvais montant dans le texte → Approuver.
  - `uv run agent-salesforce appliquer-decisions`. Attendu : une relance « Validée » avec son eml, une « Bloquée par le contrôle », et la tâche « Relance bloquée » créée.
  - Puis `synchroniser` à nouveau : ces statuts ne bougent pas.
  - Noter les appels, les secondes et le coût (0 $ pour `appliquer-decisions`).
- [ ] **Step 4 : captures**, faites par Michael avec Cmd+Shift+4 :
  - l'écran « Votre décision » du Flow ;
  - la relance bloquée avec sa raison et sa tâche ;
  - la fiche Hôtel des Canuts avec la chronologie ;
  - le rapport « Impayés par client ».

  Les enregistrer dans `docs/captures/` sous les noms `decider.png`, `relance-bloquee.png`, `chronologie.png` et `rapport-impayes.png`.
- [ ] **Step 5 : README.** Ajouter une section « Étape B : décider dans Salesforce » avec :
  - le circuit de décision et la règle « le code a le dernier mot » ;
  - les captures ;
  - les chiffres : tests Apex, couverture, tests Python ;
  - le bloc d'installation complété, avec `appliquer-decisions` ;
  - « Étape C à venir ».

  Aucun chiffre ne doit être absent du rapport.
- [ ] **Step 6 : commit** `docs: étape B en vraie organisation, captures et chiffres`.
