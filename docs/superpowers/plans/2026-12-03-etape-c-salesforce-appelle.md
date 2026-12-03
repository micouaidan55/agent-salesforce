# Étape C — Salesforce appelle les agents — plan de réalisation

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal :** depuis Salesforce, un humain demande un travail aux agents (vérifier les factures d'un client, préparer sa relance, relire ses réponses, appliquer ses décisions) et voit le résultat arriver sur la fiche. Il décide aussi des réponses des clients aux relances dans Salesforce. Claude Desktop peut interroger le CRM.

**Architecture :**
- Le pont gagne une petite API HTTP (FastAPI) hébergée sur Render. Elle accepte une demande, répond aussitôt « acceptée », puis fait le travail en arrière-plan et écrit le résultat dans Salesforce.
- Côté Salesforce, une `Demande_Agent__c` trace chaque demande. Un Apex invocable la crée et met en file un `Queueable` qui appelle l'API. L'appel passe par des identifiants nommés (Named Credential), sans secret en clair.
- Un composant Lightning sur la fiche client lance les demandes. Il affiche « l'agent se réveille » tant que Render dort.
- Les réponses des clients deviennent des `Reponse_Client__c`, décidées par un Flow « Décider » comme les relances. Elles sont appliquées par `confirm_reply`, `dismiss_reply` et `record_agreement` d'agent-relances, qui recontrôlent tout.
- serveur-mcp-pme gagne trois outils Salesforce en lecture.

**Tech Stack :**
- Côté Salesforce : métadonnées source (API 62.0), Apex (`Queueable` avec `Database.AllowsCallouts`, `@InvocableMethod`, `HttpCalloutMock`), Flow, LWC, External Credential + Named Credential, Agentforce (GenAiFunction / GenAiPlugin) si l'organisation l'accepte.
- Côté Python 3.12 : FastAPI + uvicorn, simple-salesforce, requests (déjà tiré par simple-salesforce), pytest + `fastapi.testclient`.
- Render (offre gratuite, `render.yaml`).

**Spec :** `docs/superpowers/specs/2026-11-30-agent-salesforce-design.md`, partie « Étape C ». Elle reprend aussi les choix des étapes A et B, dans le README et dans `src/agent_salesforce/decisions.py`.

## Global Constraints

**Branches et accès**
- Branche `etape-c`, partie de `main` (25b37a2).
- Pour serveur-mcp-pme : branche `feat/outils-salesforce` partie de **son `main` (77eb78d)**, dans un **worktree séparé**. Le dossier `serveur-mcp-pme` est sur `feat/commandes-taches`, une autre réalisation non poussée : on n'y touche pas.
- Rien n'est poussé sans l'accord de Michael.
- Organisation réelle : alias `atelier-lumiere`. N'afficher **jamais** un jeton, une clé, un secret client ou la valeur de `PONT_CLE`.
- Michael crée lui-même les comptes et saisit lui-même les secrets : l'application cliente externe Salesforce, le service Render, la clé dans l'External Credential et les variables d'environnement Render. Claude lui donne les étapes, il ne tape jamais ces valeurs.

**Règles de fond**
- **Le code a le dernier mot**, comme à l'étape B. Une décision n'est « Appliquée » qu'après un appel réussi à `confirm_reply` ou `record_agreement`. Sinon : statut **« Bloquée par le contrôle »**, la raison en clair dans `Raison_Controle__c`, `Decision__c` vidé.
- **Une réponse jugée frauduleuse n'est jamais proposée à la confirmation** (`suspicious` vrai). Statut « Suspecte : non proposée ». Le Flow la refuse, une règle de validation aussi, et le pont la bloque même si la décision est posée à la main.
- **Rien n'est jamais envoyé** : les brouillons d'échéancier vont dans `boite_envoi` de l'espace, comme les relances.
- **Ce que l'humain possède n'est jamais écrasé par le pont.** Une `Reponse_Client__c` déjà dans Salesforce ne reçoit plus `Statut__c` ni `Raison_Controle__c` tant que l'agent la garde « à traiter » (même règle que `_fiche_relance_respectueuse`).

**Appels Salesforce → pont**
- Tous les appels Salesforce → pont sont **asynchrones** : l'API répond `202` en moins d'une seconde, le travail se fait ensuite.
- Délai d'appel Apex : **120 000 ms**, le maximum autorisé, pour laisser Render se réveiller (30 à 60 s).
- Texte de `Demande_Agent__c.Message__c` à la création : « L'agent se réveille (jusqu'à une minute), puis travaille. »
- Texte en cas d'échec de l'appel : « L'agent n'a pas répondu (le service se réveille peut-être) : réessayez dans une minute. »
- Authentification Salesforce → pont : en-tête `X-Cle-Pont`, comparé à la variable d'environnement `PONT_CLE` par `hmac.compare_digest`. Sans `PONT_CLE` : toute demande est refusée en `503`. Mauvaise clé ou clé absente : `401`. La clé vit dans un paramètre de principal de l'External Credential `Pont_Agents`, saisi par Michael, **jamais dans le dépôt**.
- Authentification pont → Salesforce sur Render : flux OAuth **client credentials** d'une application cliente externe. Variables `SF_DOMAINE` (ex. `https://orgfarm-40a737534c-dev-ed.develop.my.salesforce.com`), `SF_CLIENT_ID` et `SF_CLIENT_SECRET`. En local, sans `SF_CLIENT_ID`, on garde `sf org auth show-access-token`.

**Qualité et forme**
- Couverture Apex : **au moins 75 %**, objectif 90 %.
- Tests Python sans réseau ni clé, et les 206 tests existants toujours verts. Le marqueur `salesforce` reste exclu par défaut.
- Garder le vrai code retour : `uv run pytest -q; echo rc=$?`.
- Tout le texte visible est en français.
- Les commits sont en français et se terminent par `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.
- Toute action Salesforce visible (bouton, Flow, composant) est montrée dans le README, avec une capture prise par Michael (Cmd+Shift+4).

## Review Focus

1. **Render dort ou ne répond pas.**
   - Le `Queueable` attrape l'exception ou le code ≠ 2xx et passe la demande en « Erreur » avec le texte d'échec. Aucune demande ne reste « En attente » pour toujours.
   - Le composant arrête de rafraîchir après 5 minutes.
   - Tâches 5 et 6.
2. **Deux demandes en même temps**, par exemple un double clic ou deux décisions coup sur coup.
   - Le pont les exécute **l'une après l'autre**, avec une seule file et un seul fil de travail. Jamais deux travaux sur l'espace de démo à la fois.
   - Une demande déjà vue (même `demande_id`) n'est pas refaite.
   - Tâche 4.
3. **Espace de démo vide au réveil de Render** (disque perdu).
   - Le premier travail rejoue toute la matinée et réapplique toutes les décisions lues dans Salesforce, relances puis réponses, avant de faire ce qu'on lui demande.
   - Le message de la demande le dit.
   - Tâches 3 et 4.
4. **Réponse confirmée puis espace remis à zéro.**
   - La réapplication refait l'échéancier ou le report une seule fois, sans appel à Claude (`api=None`, brouillon de secours).
   - Le statut Salesforce « Appliquée » ne change pas.
   - Tâche 3.
5. **Identifiant de demande ou action invalide envoyés à l'API.**
   - `demande_id` qui n'est pas un identifiant Salesforce (`^[a-zA-Z0-9]{15}([a-zA-Z0-9]{3})?$`), action inconnue ou compte mal formé : réponse `422`, aucun travail lancé.
   - Tâche 4.

---

### Task 1: les réponses des clients deviennent des `Reponse_Client__c`

**Files :**
- Create : `force-app/main/default/objects/Reponse_Client__c/` : l'objet, les champs ci-dessous, une mise en page `Reponse_Client__c-Presentation Reponse.layout-meta.xml` (tout en lecture seule), un onglet `tabs/Reponse_Client__c.tab-meta.xml`, et la liste `A_Decider`.
- Modify : `src/agent_salesforce/correspondance/relances.py` (`fiche_reponse`), `src/agent_salesforce/synchro.py` (règle « respectueuse » pour les réponses), `permissionsets/Pont_Agents.permissionset-meta.xml`, `layouts/Relance__c-Presentation Relance.layout-meta.xml` (liste associée Réponses), `layouts/Account-Account Layout.layout-meta.xml` (liste associée Réponses), `classes/ChronologieClient.cls` et son test (la chronologie lit `Reponse_Client__c` au lieu des tâches « Réponse du client »), `crm.py` (`ORDRE_SUPPRESSION` gagne `Reponse_Client__c` juste après `Task`).
- Test : `tests/test_correspondance_relances.py`, `tests/test_synchro.py`, `tests/test_metadonnees.py`, `ChronologieClient_Test.cls`.

**Interfaces :**
- Produces : `fiche_reponse(reponse: dict) -> Fiche | None`.
  - Elle rend maintenant `Fiche("Reponse_Client__c", f"reponse:{reponse['message_id']}", champs)`.
  - `None` seulement si la réponse n'a **ni client ni référence R-**.
  - Une réponse suspecte **donne une fiche**, avec `Suspecte__c = True` et `Statut__c = "Suspecte : non proposée"`.
- Produces : constantes de `relances.py` :
  - `STATUTS_REPONSE` : `ReplyStatus` → libellé ;
  - `INTENTIONS` : `ReplyIntent` → libellé ;
  - `ACTIONS` : `ActionKind` → libellé ;
  - `SUSPECTE = "Suspecte : non proposée"`.
- Produces : `Matinee.reponses_connues: frozenset[str]`, les `Reponse_Client__c` déjà dans Salesforce. Pour celles-ci, quand la réponse est encore `a_traiter` dans agent-relances, on retire `Statut__c` et `Raison_Controle__c` de la fiche.

**Champs de `Reponse_Client__c`** (nom automatique non, `Name` texte = objet de l'email coupé à 80 caractères) :

| Champ | Type | Valeur envoyée par le pont |
|---|---|---|
| `Id_Agent__c` | Text(255), externe, unique | `reponse:<message_id>` |
| `Compte__c` | Lookup Account | `{"Id_Agent__c": "client:<client_key>"}`, absent si pas de client |
| `Relance__c` | Lookup Relance__c | `{"Id_Agent__c": "R-xxxxx"}` (référence validée, comme `_reference_relance`), absent sinon |
| `Expediteur__c` | Email | `sender` |
| `Date_Reception__c` | DateTime | `received_at` |
| `Resume__c` | LongTextArea(4000) | `summary` |
| `Intention__c` | Picklist | Paiement annoncé, Date de paiement promise, Demande d'échéancier, Accord sur l'échéancier, Contestation, Autre |
| `Action_Proposee__c` | Picklist | Report, Suspension, Proposer un échéancier, Activer l'échéancier, À traiter par un humain, Sans objet |
| `Jusqu_Au__c` | Date | `action_until` |
| `Mensualites_Demandees__c` | Number(2,0) | `requested_installments` |
| `Suspecte__c` | Checkbox | `suspicious` |
| `Statut__c` | Picklist, dans cet ordre | À décider, Décision enregistrée, Appliquée, Écartée, Bloquée par le contrôle, Suspecte : non proposée, Non rattachée |
| `Decision__c` | Picklist | Confirmer, Écarter, Accord par téléphone |
| `Mensualites__c` | Number(2,0) | jamais envoyé (choix de l'humain) |
| `Motif_Derogation__c` | Text(255) | jamais envoyé |
| `Raison_Controle__c` | LongTextArea(4000) | jamais envoyé à la création |

Correspondance des statuts d'agent-relances vers Salesforce :

| agent-relances | Salesforce |
|---|---|
| `a_traiter` | « À décider » |
| `appliquee` | « Appliquée » |
| `classee` | « Écartée » |
| `non_rattachee` | « Non rattachée » |

Quand `suspicious` est vrai, le statut est toujours « Suspecte : non proposée ».

- [ ] **Step 1 : écrire les tests qui échouent.**
  - `test_fiche_reponse_devient_reponse_client` : objet `Reponse_Client__c`, id `reponse:<message_id>`, `Relance__r == {"Id_Agent__c": "R-00012"}`, `Intention__c == "Date de paiement promise"`, `Statut__c == "À décider"`.
  - `test_reponse_suspecte_donne_une_fiche_non_proposee` : `Suspecte__c is True` et `Statut__c == "Suspecte : non proposée"`.
  - `test_reponse_sans_client_ni_reference_ignoree` : rend `None`.
  - `test_reponse_connue_a_traiter_garde_le_statut_salesforce` : dans `fiches_de_la_matinee`, ni `Statut__c` ni `Raison_Controle__c`.
  - `test_reponse_client_metadonnees` dans `test_metadonnees.py` :
    - tous les champs du tableau existent ;
    - les valeurs des listes, dans l'ordre ;
    - `Id_Agent__c` est externe et unique ;
    - le permset donne lecture et modification sur chaque champ non obligatoire.
- [ ] **Step 2 :** `uv run pytest -q tests/test_correspondance_relances.py tests/test_synchro.py tests/test_metadonnees.py; echo rc=$?` → échecs attendus.
- [ ] **Step 3 :** écrire les métadonnées et le code. `Expediteur__c` est passé par `adresse_propre` : une adresse invalide devient absente.
- [ ] **Step 4 :** la chronologie Apex lit `Reponse_Client__c` (type « Réponse », titre `Name`, détail `Intention__c — Statut__c`).
  - Le test Apex crée une réponse et vérifie qu'elle apparaît.
  - Le test vérifie aussi qu'une `Task` dont le sujet commence par « Réponse du client » n'est plus lue comme une réponse.
- [ ] **Step 5 :** `uv run pytest -q; echo rc=$?` → rc=0.
  - `sf project deploy start --target-org atelier-lumiere --source-dir force-app` réussit.
  - `sf apex run test --target-org atelier-lumiere --test-level RunLocalTests --code-coverage --wait 10` : tout vert, couverture ≥ 75 %.
- [ ] **Step 6 : commit** `feat: les réponses des clients deviennent des fiches Reponse_Client__c`.

Note pour le README (tâche 9) : les anciennes tâches « Réponse du client » de l'étape B disparaissent au prochain `nettoyer-salesforce --oui`.

---

### Task 2: décider d'une réponse dans Salesforce

**Files :**
- Create : `flows/Decider_Reponse.flow-meta.xml` (Flow à écran), `quickActions/Reponse_Client__c.Decider.quickAction-meta.xml`, et les règles `Reponse_Client__c/validationRules/Pas_De_Decision_Si_Suspecte.validationRule-meta.xml`, `Appliquee_Seulement_Si_Decidee.validationRule-meta.xml` et `Motif_Si_Derogation.validationRule-meta.xml`.
- Modify : la mise en page de `Reponse_Client__c` (bouton « Décider »), `tests/test_metadonnees.py`.
- Test : `tests/test_metadonnees.py`, et un `flowtests/Decider_Reponse_Test` seulement si Salesforce l'accepte pour un Flow à écran (sinon, le test Apex de la tâche 5 couvre l'enregistrement).

**Comportement du Flow `Decider_Reponse`**, sur le modèle de `Decider_Relance` :

1. **Garde d'entrée.**
   - Pour Confirmer et Écarter : `Statut__c` = « À décider » ou « Bloquée par le contrôle », `Suspecte__c` faux et `Id_Agent__c` non vide.
   - Pour « Accord par téléphone » : `Statut__c` = « Appliquée » et `Action_Proposee__c` = « Proposer un échéancier ».
   - Sinon, écran « Cette réponse ne se décide pas ici » avec la raison.
2. **Écran 1 : lire la réponse** (résumé, intention, action proposée, date de fin, mensualités demandées). Les choix proposés sont :
   - Confirmer l'action proposée ;
   - Écarter (classer sans rien faire) ;
   - Accord par téléphone, seulement dans le cas d'entrée ci-dessus.
3. **Si Confirmer et l'action est « Proposer un échéancier »** : champ `Mensualites__c` de 2 à 12, vide par défaut (le vide veut dire « le code choisit »). Champ `Motif_Derogation__c`, obligatoire si plus de 4 mensualités.
4. **Mise à jour** : `Decision__c`, `Mensualites__c`, `Motif_Derogation__c`, `Statut__c` = « Décision enregistrée », `Raison_Controle__c` vidée.
   - Un `faultConnector` mène à un écran d'erreur.
   - Puis l'action Apex `Demander à l'agent`, avec `appliquer_decisions` et le compte de la réponse. Elle est ajoutée à la tâche 6, quand l'action existe. Avant la tâche 6, le Flow s'arrête après la mise à jour.

**Règles de validation**

| Règle | Condition d'erreur | Message |
|---|---|---|
| `Pas_De_Decision_Si_Suspecte` | `Suspecte__c && NOT(ISBLANK(TEXT(Decision__c)))` | « Une réponse suspecte n'est jamais confirmée : traitez-la à la main. » |
| `Appliquee_Seulement_Si_Decidee` | `AND(NOT(ISNEW()), ISCHANGED(Statut__c), ISPICKVAL(Statut__c, "Appliquée"), ISBLANK(TEXT(Decision__c)))` | « Une réponse ne passe à Appliquée qu'après une décision. » |
| `Motif_Si_Derogation` | `Mensualites__c > 4 && ISBLANK(Motif_Derogation__c)` | « Au-delà de 4 mensualités, écrivez le motif de la dérogation. » |

- [ ] **Step 1 :** tests de métadonnées qui échouent (`test_flow_decider_reponse`).
  - Le Flow existe et vise `Reponse_Client__c`.
  - Il met `Statut__c` à « Décision enregistrée ».
  - Il a un `faultConnector`.
  - Les trois règles ont exactement ces formules.
  - La mise en page a l'action `Reponse_Client__c.Decider` et tous ses champs en `Readonly`.
- [ ] **Step 2 :** `uv run pytest -q tests/test_metadonnees.py; echo rc=$?` → échecs.
- [ ] **Step 3 :** écrire le Flow, l'action et les règles. Déployer.
- [ ] **Step 4 :** `uv run pytest -q; echo rc=$?` → rc=0. Le déploiement réussit.
- [ ] **Step 5 : commit** `feat: bouton Décider sur les réponses des clients`.

---

### Task 3: appliquer les décisions sur les réponses (Python)

**Files :**
- Create : `src/agent_salesforce/decisions_reponses.py`.
- Modify :
  - `src/agent_salesforce/crm.py` : `EtatReponse` et `Crm.reponses_du_pont()`.
  - `tests/faux_crm.py` : il simule les 3 règles de la tâche 2.
  - `src/agent_salesforce/synchro.py` : `synchroniser` et `appliquer_decisions` traitent aussi les réponses. Le rapport compte les deux.
- Test : `tests/test_decisions_reponses.py`, `tests/test_synchro.py`, `tests/test_faux_crm.py`.

**Interfaces :**
- Consumes : `bases_relances(chemins)` ; `confirm_reply`, `dismiss_reply` et `record_agreement` d'`agent_relances.replies.process` ; `RecoveryStore.list_replies()` et `open_plan_for(client_key)`.
- Produces dans `crm.py` :
  - `EtatReponse(id_externe: str, statut: str, decision: str | None, mensualites: int | None, motif_derogation: str | None, raison_controle: str | None)` ;
  - `SalesforceCrm.reponses_du_pont() -> list[EtatReponse]`, avec `query_all` sur `Reponse_Client__c WHERE Id_Agent__c != null`.
- Produces dans `decisions_reponses.py` :
  - `DecisionReponse(reference: str, choix: str, mensualites: int | None, motif: str | None)`. `reference` est l'`Id_Agent__c`, c'est-à-dire `reponse:<message_id>`.
  - `ResultatReponse(reference: str, statut: str, raison: str | None, rattrape: bool = False, decision: str | None = None)`.
  - `decisions_reponses_a_appliquer(etats) -> list[DecisionReponse]` : statut « Décision enregistrée » seulement.
  - `decisions_reponses_a_reappliquer(etats) -> list[DecisionReponse]`. En plus des précédentes :
    - « Appliquée » donne « Confirmer » ;
    - « Appliquée » avec la décision « Accord par téléphone » donne « Confirmer » puis « Accord par téléphone », **dans cet ordre** ;
    - « Écartée » donne « Écarter ».
  - `appliquer_reponses(decisions, chemins, aujourd_hui, api) -> tuple[list[ResultatReponse], list[str]]`.
  - `fiches_de_retour_reponses(resultats) -> list[Fiche]`, avec des champs partiels comme `fiches_de_retour`.
- Produces dans `synchro.py` :
  - `Rapport.reponses_reappliquees: int` ;
  - `RapportDecisions.reponses: list[ResultatReponse]`.

**Règles d'application**, une décision à la fois, chacune dans son `try` comme `appliquer` :

1. La réponse se retrouve par `message_id` dans `recovery.list_replies()`. Si elle est introuvable : avertissement « reponse:… : introuvable dans agent-relances, décision ignorée », sans résultat.
2. Si la réponse est suspecte dans agent-relances : résultat « Bloquée par le contrôle » avec la raison « Réponse suspecte : jamais confirmée automatiquement. », **quel que soit le choix**.
3. « Confirmer » appelle `confirm_reply(reply_id, store, recovery, source, chemins.boite_envoi, api, ENTREPRISE, aujourd_hui, installments=mensualites, exception_reason=motif)`.
   - Une liste vide donne « Appliquée ».
   - Une liste non vide donne « Bloquée par le contrôle », avec la raison = les erreurs jointes par des retours à la ligne.
4. « Écarter » appelle `dismiss_reply`. `True` donne « Écartée ». `False` donne un rattrapage (point 6).
5. « Accord par téléphone » appelle `recovery.open_plan_for(client_key)` :
   - pas d'échéancier : « Bloquée par le contrôle », raison « Aucun échéancier proposé à activer pour ce client. » ;
   - sinon, `record_agreement(plan.id, …)` : une liste vide donne « Appliquée » et la décision reste « Accord par téléphone » ; des erreurs donnent « Bloquée par le contrôle ».
6. **Rattrapage** : la réponse n'est plus `a_traiter` pour « Confirmer » ou « Écarter ». On recopie son statut d'agent-relances (`STATUTS_REPONSE`) avec `rattrape=True` et un avertissement. Si le statut est « Appliquée » et que la décision Salesforce est vide, on renvoie `decision="Confirmer"` (sinon la règle `Appliquee_Seulement_Si_Decidee` refuse).
7. Un choix inconnu ou vide donne « Bloquée par le contrôle », raison « Décision absente : utilisez le bouton Décider. »
8. Une décision « Bloquée » vide `Decision__c` au retour : la réponse revient à l'humain.

**Appels à Claude**
- `appliquer_decisions` passe le vrai `api` : le brouillon d'échéancier est rédigé par Claude.
- La **réapplication** dans `synchroniser` passe `api=None` : brouillon de secours, 0 $, sans changement visible dans Salesforce.

**Ordre dans `synchroniser`** :
1. remise à zéro ;
2. lecture des agents (dont `lire_reponses`) ;
3. décisions des relances ;
4. décisions des réponses ;
5. un seul envoi.

Le retour d'une réponse l'emporte sur la fiche de la matinée (même fusion que `_fusionner`, étendue à `Reponse_Client__c`).

- [ ] **Step 1 : tests qui échouent** (`tests/test_decisions_reponses.py`). Ils partent d'un espace de démo réel (`reinitialiser` sur l'instantané + `lire_reponses` avec un faux lecteur ; prendre la fabrique de `tests/fabriques.py` si elle existe déjà pour les réponses, sinon en ajouter une).
  - `test_confirmer_un_report_applique` : statut « Appliquée », une pause `report` existe dans `recovery`.
  - `test_confirmer_echeancier_depose_un_brouillon` : un fichier dans `boite_envoi`, et `api=None` utilise le brouillon de secours.
  - `test_echeancier_trop_long_sans_motif_bloque` : 8 mensualités sans motif donnent « Bloquée par le contrôle », avec une raison qui contient « dérogation ».
  - `test_reponse_suspecte_jamais_confirmee` : « Confirmer » sur la réponse frauduleuse de la démo (`reponse_5_reponse_frauduleuse.eml`) donne « Bloquée par le contrôle ».
  - `test_ecarter` : « Écartée ».
  - `test_accord_par_telephone_sans_echeancier_bloque`.
  - `test_accord_par_telephone_apres_confirmation_active` : la confirmation de la demande d'échéancier puis l'accord donnent un échéancier `en_cours`.
  - `test_double_confirmation_rattrapee` : la deuxième fois, `rattrape=True` et le statut reste « Appliquée ».
  - `test_reappliquer_apres_remise_a_zero` : `decisions_reponses_a_reappliquer` sur des états « Appliquée » et « Écartée », puis `appliquer_reponses` sur un espace neuf. Mêmes statuts, aucun avertissement.
  - `test_fiche_de_retour_bloquee_vide_la_decision`.
  - `test_synchroniser_reapplique_les_reponses` (dans `test_synchro.py`, avec `FauxCrm`) : `rapport.reponses_reappliquees == 1`, pas d'erreur.
- [ ] **Step 2 :** `uv run pytest -q tests/test_decisions_reponses.py; echo rc=$?` → échecs.
- [ ] **Step 3 :** écrire `crm.py`, `faux_crm.py`, `decisions_reponses.py` et `synchro.py`. Le texte du rapport ajoute une ligne par réponse : `reponse:… : <statut> — <raison>`.
- [ ] **Step 4 :** `uv run pytest -q; echo rc=$?` → rc=0.
- [ ] **Step 5 : commit** `feat: les décisions sur les réponses des clients sont appliquées par agent-relances`.

---

### Task 4: l'API HTTP du pont

**Files :**
- Create : `src/agent_salesforce/taches.py` (le travail, sans HTTP) et `src/agent_salesforce/api.py` (FastAPI).
- Modify :
  - `pyproject.toml` : dépendances `fastapi>=0.115` et `uvicorn>=0.32`, plus `httpx` dans le groupe dev pour `TestClient`.
  - `crm.py` : `SalesforceCrm.depuis_identifiants`, `crm_depuis_env(config)`, et la méthode `mettre_a_jour(objet: str, id_sf: str, champs: dict) -> ResultatEnvoi` (au protocole et au faux CRM).
  - `config.py` : `PONT_CLE`, `SF_DOMAINE`, `SF_CLIENT_ID` et `SF_CLIENT_SECRET` sont lus à la demande, jamais affichés.
  - `correspondance/factures.py` : nouveaux champs `Anomalies__c` et `Verifiee_Le__c`.
  - `force-app/.../Facture__c/fields/Anomalies__c` (LongTextArea 4000) et `Verifiee_Le__c` (Date), le permset et la mise en page `Facture__c`.
- Test : `tests/test_taches.py`, `tests/test_api.py`, `tests/test_crm.py`, `tests/test_metadonnees.py`.

**Interfaces :**
- Produces dans `crm.py` :
  - `crm_depuis_env(config: Config) -> SalesforceCrm`.
    - Si `SF_CLIENT_ID` est défini : `depuis_identifiants(SF_DOMAINE, SF_CLIENT_ID, SF_CLIENT_SECRET)` fait un POST `{SF_DOMAINE}/services/oauth2/token` avec `grant_type=client_credentials`, puis `Salesforce(instance_url=…, session_id=access_token)`.
    - Sinon : `depuis_cli(alias)`.
    - Erreur d'authentification : `ErreurCrm("Connexion à Salesforce refusée : vérifiez SF_CLIENT_ID et SF_CLIENT_SECRET.")`, **sans le contenu de la réponse**.
- Produces dans `taches.py` :
  - `ACTIONS = ("verifier_factures", "preparer_relance", "lire_reponses", "appliquer_decisions", "synchroniser")`.
  - `RapportTache(statut: str, message: str, cout_usd: float, secondes: float)`, où `statut` vaut « Terminée » ou « Erreur ».
  - `executer(action: str, compte: str | None, config: Config, crm: Crm, api) -> RapportTache`, sans jamais lever d'exception.
    - Une exception donne « Erreur » avec `type: message`.
    - Une `ErreurCrm` est rendue telle quelle.
- Produces dans `api.py` :
  - `creer_app(config: Config, fabrique_crm=crm_depuis_env, fabrique_api=_api, demarrer_fil=True) -> FastAPI` ;
  - `app = creer_app(Config.depuis_env())`.

**Ce que fait chaque action** (`compte` = `client:<clé>`, obligatoire sauf pour `appliquer_decisions` et `synchroniser`) :

| Action | Travail | Écrit dans Salesforce |
|---|---|---|
| `verifier_factures` | `check_amounts` et `check_due_date` d'agent-factures sur les factures émises du client (déterministe, 0 $). | `Facture__c` du client avec `Anomalies__c` (messages, ou « Aucune anomalie. ») et `Verifiee_Le__c` = date de la démo. |
| `preparer_relance` | `prepare_today` (ne prépare que ce qui est dû et sans relance en attente). | `Account` et `Relance__c` de ce client, par la règle respectueuse. Message : les références R- avec leur statut, ou « Aucune relance due pour ce client. » |
| `lire_reponses` | `lire_reponses` (seulement les nouveaux emails). | Les `Reponse_Client__c` de ce client. Message : « N réponse(s) pour ce client, dont X à décider. » |
| `appliquer_decisions` | `appliquer_decisions` (relances puis réponses). | Les retours. Message : le texte du rapport. |
| `synchroniser` | `synchroniser`. | Toute la matinée. Message : le texte du rapport. |

**Espace au réveil.** Avant toute action autre que `synchroniser`, si l'espace n'a pas le témoin `PRET`, `executer` lance d'abord `synchroniser`. Le message de la demande commence alors par « Espace reconstruit (matinée rejouée, décisions réappliquées). ».

**API**
- `GET /sante` → `200 {"ok": true}`. Sans clé : sert à réveiller Render.
- `POST /taches`, corps `{"demande_id": str, "action": str, "compte": str | null}`.
  - Contrôles, dans cet ordre :
    1. `PONT_CLE` est défini, sinon `503 {"detail": "Pont non configuré."}` ;
    2. la clé est bonne, sinon `401 {"detail": "Clé absente ou invalide."}` ;
    3. le corps est valide, sinon `422` : `demande_id` suit l'expression régulière de la Review Focus, `action` est dans `ACTIONS`, `compte` suit `^client:[a-z0-9-]{1,80}$` quand il est exigé.
  - Ensuite, `202 {"acceptee": true}`.
  - Un `demande_id` déjà reçu depuis le démarrage donne `202 {"acceptee": false, "detail": "Demande déjà reçue."}`, sans nouveau travail.
- **Le fil de travail** : un seul `threading.Thread` démon, qui lit une `queue.Queue`. Pour chaque demande :
  1. `crm.mettre_a_jour("Demande_Agent__c", demande_id, {"Statut__c": "En cours", "Message__c": "L'agent travaille…"})` ;
  2. `executer` ;
  3. `mettre_a_jour` avec `Statut__c`, `Message__c` (coupé à 32 000 caractères), `Cout_USD__c` et `Duree_S__c`.
  - Le CRM et le client Anthropic sont créés **à chaque demande** : un jeton expiré ne bloque jamais la suivante.
  - Si même la mise à jour finale échoue, on écrit une ligne dans le journal (`logging`), sans secret.

- [ ] **Step 1 : tests qui échouent.**
  - `tests/test_api.py`, avec `TestClient(creer_app(config, fabrique_crm=lambda c: faux, fabrique_api=lambda: None, demarrer_fil=False))` :
    - `test_sante_sans_cle` ;
    - `test_sans_pont_cle_503` ;
    - `test_mauvaise_cle_401` (vérifier aussi que `hmac.compare_digest` est utilisé, par lecture du source) ;
    - `test_demande_id_invalide_422` ;
    - `test_action_inconnue_422` ;
    - `test_compte_exige_422` ;
    - `test_acceptee_202_et_mise_en_file` ;
    - `test_demande_en_double_non_refaite` ;
    - `test_le_fil_traite_une_demande` : appeler la fonction du fil une fois, puis vérifier que le faux CRM a reçu « En cours » puis « Terminée ».
  - `tests/test_taches.py`, avec un espace réel et des faux lecteurs d'agents comme dans `test_synchro.py` :
    - `test_verifier_factures_ecrit_les_anomalies` : une facture en retard donne « Échéance du … dépassée » dans `Anomalies__c` ;
    - `test_espace_absent_rejoue_la_matinee` : le message commence par « Espace reconstruit » ;
    - `test_preparer_relance_seulement_ce_client` : aucune `Relance__c` d'un autre client n'est envoyée ;
    - `test_exception_devient_erreur` ;
    - `test_deux_demandes_jamais_en_meme_temps` : deux demandes en file, une `executer` lente simulée par un `Event`, et le compteur d'exécutions simultanées ne dépasse jamais 1.
  - `tests/test_crm.py` :
    - `test_identifiants_client_credentials` : `requests.post` est simulé, l'URL et le corps sont vérifiés ;
    - `test_identifiants_refuses_sans_detail` : le message ne contient pas le corps de la réponse ;
    - `test_crm_depuis_env_choisit_cli_sans_client_id`.
- [ ] **Step 2 :** `uv run pytest -q tests/test_api.py tests/test_taches.py tests/test_crm.py; echo rc=$?` → échecs.
- [ ] **Step 3 :** `uv add fastapi uvicorn` et `uv add --dev httpx`. Écrire le code et les deux champs de `Facture__c`. Déployer les métadonnées.
- [ ] **Step 4 :** `uv run pytest -q; echo rc=$?` → rc=0.
  - Essai local : `PONT_CLE=essai uv run uvicorn agent_salesforce.api:app --port 8010`, puis `curl -s localhost:8010/sante` → `{"ok":true}`.
  - Le serveur est lancé en arrière-plan, puis arrêté.
- [ ] **Step 5 : commit** `feat: API HTTP du pont (demandes asynchrones, une à la fois)`.

---

### Task 5: Salesforce appelle le pont (Apex)

**Files :**
- Create :
  - `objects/Demande_Agent__c/` : l'objet, ses champs, la mise en page et l'onglet ;
  - `externalCredentials/Pont_Agents.externalCredential-meta.xml` ;
  - `namedCredentials/Pont_Agents.namedCredential-meta.xml` ;
  - `classes/AgentPont.cls`, `AgentPontAppel.cls` (le Queueable) et `AgentPont_Test.cls`, avec leurs `-meta.xml`.
- Modify : `permissionsets/Pont_Agents.permissionset-meta.xml` (objet, champs, classes, accès au principal de l'External Credential), la mise en page Account (liste associée Demandes).
- Test : `tests/test_metadonnees.py`, `AgentPont_Test.cls`.

**`Demande_Agent__c`** (`Name` en numérotation automatique `D-{00000}`) :

| Champ | Type |
|---|---|
| `Compte__c` | Lookup Account |
| `Action__c` | Picklist, valeurs = API : `verifier_factures` « Vérifier les factures », `preparer_relance` « Préparer la relance », `lire_reponses` « Lire les réponses », `appliquer_decisions` « Appliquer les décisions », `synchroniser` « Rejouer la matinée » |
| `Statut__c` | Picklist : En attente, En cours, Terminée, Erreur |
| `Message__c` | LongTextArea(32000) |
| `Cout_USD__c` | Number(6,4) |
| `Duree_S__c` | Number(6,1) |

**Identifiants nommés**
- External Credential `Pont_Agents` : protocole `Custom`, un principal `Pont` (type `NamedPrincipal`), un paramètre d'authentification `Cle`. **Sa valeur n'est pas dans le dépôt** : Michael la saisit dans Setup.
- Named Credential `Pont_Agents` :
  - URL `https://agent-salesforce.onrender.com`, remplacée à la tâche 7 si Render donne une autre adresse ;
  - en-tête personnalisé `X-Cle-Pont` = `{!$Credential.Pont_Agents.Cle}` ;
  - `allowMergeFieldsInHeader` vrai, `generateAuthorizationHeader` faux.

**Apex**
- `AgentPont.demander(List<Requete>)` : `@InvocableMethod(label='Demander à l\'agent' description='Demande un travail aux agents de la suite (asynchrone)')`.
  - `Requete` a `@InvocableVariable` `compteId` (Id, facultatif) et `action` (String, obligatoire).
  - Par requête : une `Demande_Agent__c` (Statut « En attente », Message = texte de réveil des Global Constraints), puis `System.enqueueJob(new AgentPontAppel(demandeId))`.
  - Rend `List<Resultat>` avec `demandeId` et `message`, pour Agentforce.
- `@AuraEnabled public static Id lancer(Id compteId, String action)` pour le LWC. Une action hors des 5 valeurs lève `AuraHandledException('Action inconnue.')`.
- `@AuraEnabled(cacheable=true) public static List<Demande_Agent__c> dernieres(Id compteId)` : les 5 dernières demandes du compte, `WITH USER_MODE`.
- `AgentPontAppel implements Queueable, Database.AllowsCallouts`.
  - Il fait un POST `callout:Pont_Agents/taches` avec un JSON `{demande_id, action, compte}`, où `compte` = `Account.Id_Agent__c`, ou `null`.
  - Délai : 120 000 ms.
  - Un code 202 ne change rien (le pont écrit lui-même la suite).
  - Un autre code, ou une `CalloutException`, passe la demande en « Erreur » avec le texte d'échec, suivi de `(code N)` ou du message d'exception.
  - Un compte sans `Id_Agent__c` donne « Erreur » avec « Ce compte n'a pas été créé par le pont : aucun agent ne le connaît. », sans appel.

- [ ] **Step 1 : tests Apex qui échouent** (`AgentPont_Test`, avec `HttpCalloutMock`).
  - `demander_cree_une_demande_en_attente` ;
  - `appel_202_laisse_la_demande_au_pont` ;
  - `appel_500_passe_en_erreur` ;
  - `exception_passe_en_erreur` ;
  - `compte_sans_id_agent_erreur_sans_appel` ;
  - `action_inconnue_refusee` ;
  - `dernieres_rend_cinq_au_plus`.
  - Plus des tests de métadonnées (`test_identifiants_nommes_sans_secret` : aucun fichier de `force-app` ne contient de valeur pour `Cle`, l'en-tête utilise `$Credential`).
- [ ] **Step 2 :** `uv run pytest -q tests/test_metadonnees.py; echo rc=$?` → échecs.
- [ ] **Step 3 :** écrire, puis déployer. Si l'External Credential refuse de se déployer sans valeur, la créer à la main d'après le README et le noter dans le ledger : `Ruling`.
- [ ] **Step 4 :** `sf apex run test … --code-coverage` : tout vert, couverture d'`AgentPont` et d'`AgentPontAppel` ≥ 90 %, organisation ≥ 75 %. Puis `uv run pytest -q; echo rc=$?` → rc=0.
- [ ] **Step 5 : commit** `feat: Salesforce demande un travail au pont (Apex asynchrone, identifiants nommés)`.

---

### Task 6: le composant « Agents » sur la fiche client et les Flows reliés

**Files :**
- Create : `lwc/agentsAtelier/` (html, js, js-meta.xml).
- Modify :
  - `flexipages/Fiche_Client_Atelier.flexipage-meta.xml` : le composant au-dessus de la chronologie ;
  - `flows/Decider_Relance.flow-meta.xml` et `flows/Decider_Reponse.flow-meta.xml` : après la mise à jour, l'action Apex `AgentPont` avec `appliquer_decisions` et le compte, et l'écran de fin « Décision enregistrée : l'agent l'applique, le statut change d'ici une à deux minutes. » ;
  - `tests/test_metadonnees.py`.

**Comportement du composant `agentsAtelier`**
- Trois boutons : « Vérifier les factures », « Préparer la relance », « Lire les réponses ». Chacun appelle `AgentPont.lancer(recordId, action)`.
- La liste des 5 dernières demandes (`dernieres`, `@wire` + `refreshApex`) montre : numéro, action, statut (badge), message et coût.
- Si une demande est « En attente » ou « En cours » : rafraîchissement toutes les 5 s, jusqu'à 5 minutes au plus après le dernier clic, puis arrêt. Texte d'aide en attente : « L'agent se réveille (jusqu'à une minute), puis travaille. »
- Les boutons sont désactivés pendant l'appel à `lancer`. Une erreur s'affiche en `ShowToastEvent`.
- `disconnectedCallback` arrête le minuteur.
- Accessibilité : un `aria-live="polite"` sur la zone de statut.

- [ ] **Step 1 :** tests de métadonnées qui échouent.
  - Le composant est exposé sur `lightning__RecordPage` pour `Account`.
  - Le js importe `lancer` et `dernieres`.
  - Il contient `clearInterval` dans `disconnectedCallback`.
  - La flexipage le contient.
  - Les deux Flows appellent `AgentPont` avec `appliquer_decisions`.
- [ ] **Step 2 :** `uv run pytest -q tests/test_metadonnees.py; echo rc=$?` → échecs.
- [ ] **Step 3 :** écrire, puis déployer. Lancer `sf apex run test` : couverture toujours ≥ 75 %.
- [ ] **Step 4 :** `uv run pytest -q; echo rc=$?` → rc=0.
- [ ] **Step 5 : commit** `feat: composant Agents sur la fiche client, les décisions partent seules vers le pont`.

---

### Task 7: mise en ligne sur Render et essai de bout en bout (avec Michael)

**Files :**
- Create : `render.yaml`.
- Modify : `.env.example` (les 4 nouvelles variables, sans valeur), `README.md` (section « Mettre le pont en ligne »), et l'URL de `namedCredentials/Pont_Agents` si besoin.

**`render.yaml`**
- Un service `web`, nom `agent-salesforce`, `runtime: python`, `plan: free`.
- `buildCommand: pip install uv && uv sync --frozen --no-dev`.
- `startCommand: uv run --no-dev uvicorn agent_salesforce.api:app --host 0.0.0.0 --port $PORT`.
- `healthCheckPath: /sante`.
- `envVars` : `PYTHON_VERSION=3.12.7` ; `SF_ESPACE=/tmp/espace_demo` ; `ANTHROPIC_API_KEY`, `PONT_CLE`, `SF_DOMAINE`, `SF_CLIENT_ID` et `SF_CLIENT_SECRET` avec `sync: false`.

**Étapes de Michael**, écrites pas à pas dans le README et données dans la conversation :
1. Dans Setup, créer l'application cliente externe « Pont Render » : OAuth, flux client credentials activé, utilisateur d'exécution = lui-même, périmètres `api` et `refresh_token`. Copier la clé et le secret client.
2. Sur Render, « New → Blueprint » depuis le dépôt public, puis remplir les 5 variables secrètes. Pour `PONT_CLE`, une longue chaîne aléatoire qu'il génère lui-même, par exemple avec `openssl rand -hex 32` dans son terminal.
3. Dans Setup, External Credentials → `Pont_Agents` → principal `Pont` : saisir la même valeur que `PONT_CLE` dans `Cle`.
4. Donner à son utilisateur le permset `Pont_Agents`, s'il ne l'a pas déjà.

**Essai de bout en bout** (Claude le pilote, Michael clique dans Salesforce) :
- [ ] **Step 1 :** l'URL de Render répond `{"ok":true}` sur `/sante`. Une demande sans clé reçoit `401` (`curl`, sans afficher de clé).
- [ ] **Step 2 :** sur la fiche « Hôtel des Canuts », « Vérifier les factures ».
  - La demande passe En attente → En cours → Terminée.
  - `Anomalies__c` est rempli.
  - Noter la durée totale, avec le réveil de Render.
- [ ] **Step 3 :** décider d'une relance (Approuver) puis d'une réponse (Confirmer une demande d'échéancier). Les statuts deviennent seuls « Validée » et « Appliquée », sans commande.
- [ ] **Step 4 :** essayer « Confirmer » sur la réponse suspecte. Le Flow refuse.
- [ ] **Step 5 :** arrêter puis relancer le service Render (« Manual Deploy → Restart »), puis « Lire les réponses ».
  - Le message commence par « Espace reconstruit ».
  - Les statuts déjà décidés n'ont pas bougé.
- [ ] **Step 6 :** noter les mesures dans le ledger : réveil, durée de chaque action, coût, appels.
- [ ] **Step 7 : commit** `feat: pont en ligne sur Render (render.yaml, marche à suivre)`.

---

### Task 8: Agentforce (si l'organisation l'accepte)

**Files :**
- Create : `genAiFunctions/Demander_Agent/` (l'action qui pointe sur `AgentPont.demander`, avec ses schémas d'entrée et de sortie), `genAiPlugins/Atelier_Lumiere_Agents.genAiPlugin-meta.xml` (le sujet), et `docs/agentforce.md` (la marche à suivre dans Agent Builder).
- Test : `tests/test_metadonnees.py`.

**Contenu**
- Le sujet « Agents d'Atelier Lumière », en français.
- Ses instructions :
  - « Pour un client nommé, retrouve son compte, puis demande le travail avec l'action Demander à l'agent. » ;
  - « N'applique jamais une décision toi-même : dis à l'utilisateur d'utiliser le bouton Décider. » ;
  - « Le résultat arrive sur la fiche du client dans une à deux minutes. ».
- L'action expose `compteId` et `action`. Les descriptions donnent les 5 valeurs possibles d'`action`.

- [ ] **Step 1 :** test de métadonnées : la fonction vise `AgentPont`, et le sujet contient la consigne « jamais une décision ».
- [ ] **Step 2 :** déployer.
  - **Si le déploiement des métadonnées GenAi échoue** (type non pris en charge par cette organisation ou cette version de l'API) : on garde l'action Apex invocable, on retire ces fichiers, et `docs/agentforce.md` décrit l'ajout de l'action dans Agent Builder à la main.
  - Noter la décision dans le ledger : `Ruling: … — … — …`.
- [ ] **Step 3 :** avec Michael, dans Agent Builder : ajouter le sujet à l'agent par défaut, l'activer, puis demander dans le panneau d'essai « Vérifie les factures de l'Hôtel des Canuts ». Une `Demande_Agent__c` apparaît.
- [ ] **Step 4 :** `uv run pytest -q; echo rc=$?` → rc=0.
- [ ] **Step 5 : commit** `feat: Agentforce peut demander un travail aux agents`.

---

### Task 9: outils Salesforce dans serveur-mcp-pme

**Dépôt** : `serveur-mcp-pme`, dans un worktree `../serveur-mcp-pme-sf` sur la branche `feat/outils-salesforce`, créée depuis `main` (77eb78d).

**Files :**
- agent-salesforce :
  - Create : `src/agent_salesforce/lecture.py`.
  - Test : `tests/test_lecture.py`.
- serveur-mcp-pme :
  - Create : `workers/salesforce.py`.
  - Modify : `config.py` (`PROJETS["salesforce"] = "agent-salesforce"`), `outils.py`, `rendu.py`, `serveur.py` (3 outils + descriptions) et le README.
  - Test : `tests/test_outils.py` (ou le fichier de tests des outils déjà en place).

**Interfaces :**
- agent-salesforce, `lecture.py`. Chaque fonction prend un objet qui a `.query_all(soql) -> {"records": [...]}` et échappe le texte avec `_echappe` de `crm.py`. Toutes les requêtes sont `WITH USER_MODE`.
  - `chercher_comptes(sf, texte: str, limite: int = 5) -> list[dict]` : `Name`, `Id_Agent__c`, et le nombre de factures impayées. Le texte fait de 2 à 80 caractères, sinon `ValueError`.
  - `impayes(sf, id_agent: str) -> list[dict]` : les factures dont le statut n'est pas « Payée », avec `Name`, `Montant_TTC__c`, `Echeance__c` et `Anomalies__c`.
  - `demandes(sf, id_agent: str) -> dict` : `{"cases": [...], "relances": [...], "reponses": [...]}`, avec les cas ouverts, les relances non validées et les réponses à décider.
- serveur-mcp-pme, `workers/salesforce.py` :
  - il est exécuté avec le Python d'agent-salesforce ;
  - il lit `{"outil": …, "texte"|"compte": …}` ;
  - il se connecte par `crm_depuis_env(Config.depuis_env())` ;
  - il rend `{"ok": true, "resultat": …, "cout_usd": 0}`, ou `{"ok": false, "erreur": "<message français>"}` si l'organisation n'est pas connectée.
- serveur-mcp-pme, outils MCP `chercher_compte(texte)`, `impayes_client(compte)` et `demandes_client(compte)`.
  - `compte` est l'`Id_Agent__c` rendu par `chercher_compte`.
  - Descriptions en français, qui disent « lecture seule ».

- [ ] **Step 1 : tests qui échouent.**
  - Dans agent-salesforce, avec un faux `sf` qui note la requête :
    - `test_chercher_echappe_l_apostrophe` ;
    - `test_chercher_texte_trop_court` ;
    - `test_impayes_exclut_payees` ;
    - `test_requetes_en_user_mode`.
  - Dans serveur-mcp-pme, avec un faux lanceur (comme les tests des outils déjà en place) :
    - `test_chercher_compte_rend_un_texte` ;
    - `test_impayes_client_sans_compte_refuse` ;
    - `test_salesforce_non_connecte_message_clair`.
- [ ] **Step 2 :** lancer les deux suites → échecs.
- [ ] **Step 3 :** écrire le code.
- [ ] **Step 4 :** `uv run pytest -q; echo rc=$?` dans les deux dépôts → rc=0. Essai réel du worker :

  ```bash
  echo '{"outil":"chercher_compte","texte":"Canuts"}' | ../agent-salesforce/.venv/bin/python workers/salesforce.py
  ```

  Résultat attendu : `{"ok": true…}` avec « Hôtel des Canuts ».
- [ ] **Step 5 :** un commit dans chaque dépôt :
  - `feat: lecture du CRM pour serveur-mcp-pme` ;
  - `feat: outils Salesforce en lecture (chercher_compte, impayes_client, demandes_client)`.

---

### Task 10: README, mesures, captures et test réel

**Files :**
- Modify : `README.md` (section « Étape C : Salesforce appelle les agents » et schéma mermaid mis à jour) et `tests/test_salesforce_reel.py`.
- Create : les captures `docs/captures/agents-fiche.png`, `reponse-decider.png`, `demande-terminee.png` et `agentforce.png` (si la tâche 8 a abouti), prises par Michael.

**Tests réels**
- `test_reponse_confirmee_en_vrai` (marqueur `salesforce`). Il pose une décision « Confirmer » sur une `Reponse_Client__c` de report, puis lance `appliquer_decisions`. Résultat attendu : « Appliquée ».
- `test_demande_agent_en_vrai` (marqueur `salesforce`, ignoré sans `PONT_URL`). Il crée une demande `verifier_factures` par l'API Apex REST, ou en appelant l'invocable par `sf apex run`, attend au plus 3 minutes, et vérifie « Terminée ».

**README**
- Ce que voit un recruteur, en 5 puces, avec les captures.
- La marche à suivre « Mettre le pont en ligne » (tâche 7).
- Les mesures réelles relevées à la tâche 7 :
  - le réveil ;
  - la durée et le coût de chaque action ;
  - les tests Python et Apex et la couverture.
- Les limites, honnêtement :
  - Render gratuit oublie l'espace : le premier appel rejoue la matinée, pour 0,15 $ environ ;
  - une seule demande à la fois ;
  - aucune vraie relance n'est envoyée.
- Le lien vers serveur-mcp-pme et ses outils Salesforce.

- [ ] **Step 1 :** écrire les deux tests réels, puis `uv run pytest -q -m salesforce; echo rc=$?` → rc=0, ou 1 ignoré sans `PONT_URL`.
- [ ] **Step 2 :** écrire le README.
  - Liste des captures à faire, donnée à Michael.
  - Chaque chiffre du README est relevé en vrai, rien n'est estimé.
- [ ] **Step 3 :** `uv run pytest -q; echo rc=$?` → rc=0. `sf apex run test` : tout vert.
- [ ] **Step 4 : commit** `docs: étape C dans le README (captures, mesures, mise en ligne)`.
