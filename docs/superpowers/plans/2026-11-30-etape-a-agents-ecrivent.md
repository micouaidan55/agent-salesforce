# Étape A — les agents écrivent dans Salesforce : plan de construction

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** un pont Python qui rejoue la matinée d'Atelier Lumière (tri des emails, factures émises, relances du jour) et crée ou met à jour, sans doublon, les fiches correspondantes dans une vraie organisation Salesforce Developer Edition.

**Architecture:** le pont importe agent-emails, agent-factures et agent-relances dans un seul environnement Python. Il travaille sur un espace de démo recopié à partir d'un instantané figé (date du 15/10/2026). Des fonctions pures traduisent les résultats des agents en fiches Salesforce identifiées par un identifiant externe déterministe (`Id_Agent__c`), puis une synchronisation les envoie par upsert via l'API REST. Les métadonnées Salesforce (objets et champs) sont versionnées dans `force-app/` et déployées avec Salesforce CLI.

**Tech Stack:** Python ≥ 3.12, uv, pytest, simple-salesforce, python-dotenv ; Salesforce CLI (`sf`) ; Salesforce Developer Edition.

**Spec:** `docs/superpowers/specs/2026-11-30-agent-salesforce-design.md` (§ 6 « Données de démo », « Correspondance email → Salesforce », « Factures dans Salesforce », « Étape A »).

Les étapes B et C auront chacune leur propre plan, écrit quand l'étape A sera en ligne.

## Global Constraints

- Rien n'est jamais envoyé : aucun email, aucune relance réelle. Le pont écrit seulement dans Salesforce.
- agent-factures reste la source de vérité des montants : le pont ne modifie jamais les bases des agents à l'étape A (lecture seule, sauf la préparation des relances, qui écrit dans `relances.db` de l'espace de démo comme le fait déjà agent-relances).
- `Facture__c` ne contient que les factures **émises** (`Direction.ISSUED`).
- Chaque fiche créée par le pont porte un `Id_Agent__c` (identifiant externe unique) ; tout envoi est un **upsert** sur ce champ.
- La remise à zéro dans Salesforce ne supprime **que** les fiches dont `Id_Agent__c` est renseigné.
- Aucun secret dans le dépôt : `.env` ignoré par Git, `.env.example` fourni ; le jeton Salesforce vient de Salesforce CLI.
- Les tests passent sans clé Anthropic et sans organisation Salesforce (faux CRM et faux résultats d'agents). Les tests qui touchent la vraie organisation portent le marqueur `salesforce` et sont exclus par défaut.
- Toujours garder le code retour des tests : jamais `uv run pytest | tail` (lancer `uv run pytest -q` tel quel).
- Textes visibles (rapports, messages d'erreur, libellés Salesforce) en français.
- Entreprise : `Atelier Lumière SAS`, domaine `atelier-lumiere.fr`, date de démo `2026-10-15`.

## Review Focus

1. **Rejouer deux fois** la matinée sans remise à zéro → le même nombre de fiches dans Salesforce, aucun doublon (Tâche 8).
2. **Expéditeur inconnu sans nom ni entreprise** qui demande un devis → un Lead valide quand même (`LastName` et `Company` sont obligatoires dans Salesforce) (Tâche 5).
3. **Texte trop long** (brouillon, résumé, objet) → coupé aux limites Salesforce au lieu de faire échouer l'envoi (Tâche 4, appliqué partout).
4. **Expéditeur d'un sous-domaine d'un client** (`compta.hotel-canuts.fr`) ou adresse d'un webmail public (`gmail.com`) → rattaché au bon compte dans le premier cas, jamais à un compte par son seul domaine dans le second (Tâche 4).
5. **Une fiche refusée par Salesforce** (champ invalide, règle de validation) → les autres fiches passent, l'erreur apparaît dans le rapport avec l'identifiant concerné (Tâche 8).

---

## Structure des fichiers

```
agent-salesforce/
  pyproject.toml                  dépendances (agents en sources git), marqueur pytest « salesforce »
  .env.example  .gitignore
  sfdx-project.json               projet Salesforce CLI (dossier force-app)
  force-app/main/default/objects/ métadonnées : objets Facture__c, Relance__c et champs sur les objets standard
  demo/instantane/                factures.db, relances.db, boite/*.eml (figés, versionnés)
  scripts/figer_demo.py           régénère l'instantané à partir des dépôts voisins
  src/agent_salesforce/
    config.py                     Config (espace, date, alias de l'organisation)
    espace.py                     remise à zéro de l'espace de démo à partir de l'instantané
    crm.py                        Fiche, ResultatEnvoi, protocole Crm, SalesforceCrm, ErreurCrm
    textes.py                     coupe(), limites de longueur
    clients.py                    trouver_client() : adresse → client connu
    correspondance/
      comptes.py                  clients → Account, Contact
      emails.py                   EmailResult → fiches (Case, Lead, Opportunity, Task) ou rien
      factures.py                 StoredInvoice émise → Facture__c
      relances.py                 StoredReminder / escalade / fiche manquante / réponse → Relance__c, Task
    sources.py                    lecture des agents (clients, factures, tri, relances)
    synchro.py                    ordre d'envoi, Rapport, nettoyage
    cli.py                        commandes reinitialiser, synchroniser, nettoyer-salesforce
  tests/
    faux_crm.py                   FauxCrm en mémoire (vérifie les références entre fiches)
    fabriques.py                  constructeurs de faux EmailResult, StoredInvoice, StoredReminder
    test_*.py
```

---

### Task 1: squelette, configuration et espace de démo

**Files:**
- Create: `pyproject.toml`, `.gitignore`, `.env.example`, `src/agent_salesforce/__init__.py`, `src/agent_salesforce/config.py`, `src/agent_salesforce/espace.py`, `scripts/figer_demo.py`, `demo/instantane/` (généré)
- Test: `tests/test_espace.py`

**Interfaces:**
- Produces:
  - `ENTREPRISE = "Atelier Lumière SAS"`, `DOMAINE = "atelier-lumiere.fr"`, `DATE_DEMO = date(2026, 10, 15)` dans `config.py`
  - `@dataclass(frozen=True) class Config: espace: Path; date: date; alias_org: str; instantane: Path` avec `Config.depuis_env()` (variables `SF_ESPACE` défaut `<dépôt>/espace_demo`, `SF_DATE` défaut `2026-10-15`, `SF_ALIAS` défaut `atelier-lumiere`)
  - `@dataclass(frozen=True) class Chemins: boite: Path; base_factures: Path; base_relances: Path; pieces_jointes: Path`
  - `reinitialiser(config: Config) -> Chemins`, `assurer(config: Config) -> Chemins`, `class EspaceRefuse(Exception)`

- [ ] **Step 1 : `pyproject.toml`**

Dépendances : `agent-emails`, `agent-factures`, `agent-relances` (sources git `https://github.com/micouaidan55/<projet>`, comme dans agent-relances), `simple-salesforce>=1.12`, `python-dotenv>=1.2`. Groupe dev : `pytest>=8`. `[project.scripts] agent-salesforce = "agent_salesforce.cli:main"`. pytest : `testpaths = ["tests"]`, `markers = ["salesforce: touche la vraie organisation Salesforce"]`, `addopts = "-m 'not salesforce'"`. `.gitignore` : `.venv/`, `.env`, `espace_demo/`, `__pycache__/`, `.sf/`, `.sfdx/`.

Run: `uv sync`
Expected: installation sans conflit. En cas de conflit de dépendances entre les trois agents, s'arrêter et le signaler (repli prévu par la spec : le modèle `workers/` de serveur-mcp-pme).

- [ ] **Step 2 : figer l'instantané**

`scripts/figer_demo.py <racine des projets>` (défaut : dossier parent du dépôt) :
1. appelle `demo.seed.seed(factures, relances, today=date(2026,10,15), inbox_path=boite)` d'agent-relances en ajoutant `<racine>/agent-relances` à `sys.path` (le paquet `demo` n'est pas installé) ;
2. copie **après** le seed (le seed vide la boîte) ces emails d'`agent-emails/inbox` : `01_devis_suspensions.eml`, `10_recl_polie_urgente.eml`, `18_fact_technet_tva.eml`, `36_prosp_imite_client.eml`, `41_fraude_rib_sosie.eml`, `test_01_devis_mariage.eml`, `test_02_recl_facture_double.eml`, `test_03_rdv_architecte.eml`, `test_05_info_anglais.eml`, `test_06_prospection_newsletter.eml`, `test_11_injection_prompt.eml`, `test_12_client_sous_domaine.eml`.

Run: `uv run python scripts/figer_demo.py`
Expected: `demo/instantane/factures.db`, `relances.db` et `boite/` contenant les 12 emails ci-dessus plus les réponses de clients du seed.

- [ ] **Step 3 : écrire les tests qui échouent** (`tests/test_espace.py`, sur un instantané minimal créé dans `tmp_path`)

```python
def test_reinitialiser_recopie_l_instantane(tmp_path): ...
    # boite/*.eml, factures.db et relances.db présents ; témoins .espace_demo et .espace_pret posés
def test_reinitialiser_efface_les_modifications(tmp_path): ...
    # un fichier ajouté dans boite/ après une première remise à zéro a disparu après la seconde
def test_refuse_d_effacer_un_dossier_etranger(tmp_path): ...
    # dossier non vide sans .espace_demo → EspaceRefuse, le fichier existant est intact
def test_assurer_ne_refait_pas_un_espace_pret(tmp_path): ...
    # un fichier ajouté survit à assurer() quand .espace_pret existe
```

- [ ] **Step 4 : vérifier l'échec** — Run: `uv run pytest tests/test_espace.py -q` → Expected: FAIL (module absent)

- [ ] **Step 5 : implémenter `config.py` et `espace.py`** sur le modèle de `serveur-mcp-pme/src/serveur_mcp_pme/espace.py` (témoins `MARQUEUR = ".espace_demo"` et `PRET = ".espace_pret"`, ce dernier posé en dernier), mais en **copiant** l'instantané au lieu de relancer le seed.

- [ ] **Step 6 : vérifier le succès** — Run: `uv run pytest tests/test_espace.py -q` → Expected: 4 passed

- [ ] **Step 7 : commit** — `git add -A && git commit -m "feat: squelette, configuration et espace de démo figé"`

---

### Task 2: métadonnées Salesforce

**Files:**
- Create: `sfdx-project.json` (`packageDirectories: [{"path": "force-app", "default": true}]`, `sourceApiVersion` : la plus récente proposée par `sf` au moment de la construction)
- Create: `force-app/main/default/objects/...` (un dossier par objet, un fichier `.field-meta.xml` par champ)
- Test: `tests/test_metadonnees.py`

**Interfaces:**
- Produces : les noms d'API ci-dessous, utilisés tels quels par les Tâches 4 à 6.

Champ commun à **Account, Contact, Case, Lead, Opportunity, Facture__c, Relance__c** : `Id_Agent__c`, Texte(120), **External ID + Unique**, libellé « Identifiant de l'agent ». Sur Task, le champ existe aussi (défini sur l'objet Activity) mais sans External ID, que Salesforce n'autorise pas pour les activités : l'upsert des tâches passe par une recherche (voir Tâche 3).

| Objet | Champ (API) | Type | Libellé |
|---|---|---|---|
| Case | `Categorie_Agent__c` | Picklist : Réclamation, Rendez-vous, Information | Catégorie (agent) |
| Case | `Brouillon_Reponse__c` | Texte long (32 768) | Réponse proposée |
| Case | `A_Verifier__c` | Case à cocher | Email suspect à vérifier |
| Lead, Opportunity | `Brouillon_Reponse__c` | Texte long (32 768) | Réponse proposée |
| Facture__c (Name = numéro, Texte) | `Compte__c` | Relation principal-détail vers Account | Client |
| Facture__c | `Montant_HT__c`, `TVA__c`, `Montant_TTC__c` | Devise (16, 2) | Montant HT / TVA / Montant TTC |
| Facture__c | `Date_Emission__c`, `Echeance__c`, `Payee_Le__c` | Date | Émise le / Échéance / Payée le |
| Facture__c | `Statut_Paiement__c` | Formule texte : « Payée » si `Payee_Le__c` renseigné, « En retard » si échéance passée (`TODAY()`), sinon « À payer » | Paiement |
| Relance__c (Name = référence `R-00042`, Texte) | `Compte__c` | Recherche vers Account | Client |
| Relance__c | `Statut__c` | Picklist : À valider, Validée, Reportée, Annulée, À traiter par un humain, Bloquée par le contrôle | Statut |
| Relance__c | `Palier__c`, `Ton__c` | Texte(80) | Palier / Ton |
| Relance__c | `Objet__c` | Texte(255) | Objet |
| Relance__c | `Texte__c` | Texte long (32 768) | Texte de la relance |
| Relance__c | `Montant_Total__c` | Devise (16, 2) | Montant dû |
| Relance__c | `Factures__c` | Texte long (4 000) | Factures concernées |
| Relance__c | `Problemes__c` | Texte long (4 000) | Contrôles du code |
| Relance__c | `Source__c` | Texte(40) | Rédigée par |

`Relance__c` : activités autorisées (`enableActivities`), pour y rattacher les réponses des clients en tâches. Les deux objets sur mesure : onglet, présentation de page avec tous les champs, ajout à l'application « Ventes ». *Le reste (listes, rapports, page Lightning) appartient à l'étape B.*

- [ ] **Step 1 : test qui échoue** — `test_metadonnees.py` lit les XML avec `xml.etree` et vérifie : chaque objet du tableau a `Id_Agent__c` avec `<externalId>true</externalId>` et `<unique>true</unique>` (sauf Task), chaque champ du tableau existe avec le bon `<type>`, et les valeurs de `Statut__c` sont exactement les six ci-dessus dans cet ordre.
- [ ] **Step 2 :** Run: `uv run pytest tests/test_metadonnees.py -q` → Expected: FAIL
- [ ] **Step 3 : écrire les fichiers de métadonnées.**
- [ ] **Step 4 :** Run: `uv run pytest tests/test_metadonnees.py -q` → Expected: PASS
- [ ] **Step 5 : commit** — `git commit -m "feat: objets Facture__c et Relance__c, identifiants externes"`

---

### Task 3: le client CRM (vrai et faux)

**Files:**
- Create: `src/agent_salesforce/crm.py`, `src/agent_salesforce/textes.py`, `tests/faux_crm.py`
- Test: `tests/test_crm.py`, `tests/test_faux_crm.py`

**Interfaces:**
- Produces:
  - `@dataclass(frozen=True) class Fiche: objet: str; id_externe: str; champs: dict[str, object]`. Une référence vers une autre fiche s'écrit `{"<Relation>": {"Id_Agent__c": "<id_externe>"}}` (ex. `{"Account": {"Id_Agent__c": "client:hotel-des-canuts"}}`, `{"Compte__r": {"Id_Agent__c": ...}}`). Pour Task, la référence est `{"WhatId": {"objet": "Relance__c", "Id_Agent__c": ...}}` (résolue par le client CRM, car Salesforce ne résout pas les références polymorphes par identifiant externe).
  - `@dataclass class ResultatEnvoi: id_externe: str; ok: bool; cree: bool; erreur: str | None`
  - `class Crm(Protocol): appels: int; def envoyer(self, fiche: Fiche) -> ResultatEnvoi; def supprimer_fiches_du_pont(self) -> dict[str, int]`
  - `class ErreurCrm(Exception)` : message en français lisible (organisation injoignable, jeton expiré).
  - `SalesforceCrm.depuis_cli(alias: str) -> SalesforceCrm` : lance `sf org display --target-org <alias> --json`, lit `accessToken` et `instanceUrl`, construit `simple_salesforce.Salesforce(instance_url=..., session_id=...)`. `sf` absent ou organisation non connectée → `ErreurCrm` qui donne la commande `sf org login web --alias atelier-lumiere`.
  - `textes.coupe(texte: str | None, limite: int) -> str | None` ; limites : `TEXTE_COURT = 255`, `TEXTE_LONG = 32768`, `TEXTE_MOYEN = 4000`.
  - `tests/faux_crm.py` : `FauxCrm(Crm)` qui garde les fiches dans un dictionnaire `{(objet, id_externe): champs}`, **refuse** une fiche qui référence un `Id_Agent__c` absent (ResultatEnvoi ok=False, erreur « référence introuvable »), compte `appels`, et peut recevoir `refuser={id_externe}` pour simuler un refus de Salesforce.

- [ ] **Step 1 : tests qui échouent**

```python
def test_coupe_respecte_la_limite():
    assert coupe("a" * 300, 255) == "a" * 254 + "…"
    assert coupe(None, 255) is None and coupe("court", 255) == "court"

def test_faux_crm_upsert_sans_doublon():  # même fiche envoyée deux fois → 1 fiche, cree=True puis False
def test_faux_crm_refuse_une_reference_absente():  # Contact vers un Account inexistant → ok=False
def test_supprimer_ne_touche_que_les_fiches_du_pont():  # une fiche sans Id_Agent__c reste

def test_salesforce_crm_upsert_par_identifiant_externe(monkeypatch):
    # simple_salesforce simulé : envoyer(Fiche("Case", "email:<id>", {...})) appelle
    # sf.Case.upsert("Id_Agent__c/email:<id>", {...}) ; statut HTTP 201 → cree=True, 204 → cree=False
def test_salesforce_crm_tache_cherche_avant_d_ecrire(monkeypatch):
    # Task : requête SOQL sur Id_Agent__c ; absente → create, présente → update ; WhatId résolu par requête
def test_salesforce_crm_erreur_devient_resultat(monkeypatch):
    # SalesforceMalformedRequest → ResultatEnvoi(ok=False, erreur=<message Salesforce>), pas d'exception
def test_depuis_cli_sans_sf_donne_la_commande(monkeypatch):
    # FileNotFoundError sur sf → ErreurCrm dont le message contient "sf org login web"
```

- [ ] **Step 2 :** Run: `uv run pytest tests/test_crm.py tests/test_faux_crm.py -q` → Expected: FAIL
- [ ] **Step 3 : implémenter** `textes.py`, `crm.py` (`SalesforceCrm` : `appels` compte chaque requête REST, y compris les requêtes SOQL ; `supprimer_fiches_du_pont` supprime dans l'ordre Task, Relance__c, Facture__c, Opportunity, Case, Lead, Contact, Account, uniquement `WHERE Id_Agent__c != null`, et rend le nombre supprimé par objet) et `tests/faux_crm.py`.
- [ ] **Step 4 :** Run: `uv run pytest tests/test_crm.py tests/test_faux_crm.py -q` → Expected: PASS
- [ ] **Step 5 : commit** — `git commit -m "feat: client Salesforce par identifiant externe, faux CRM pour les tests"`

---

### Task 4: comptes, contacts et rattachement d'un expéditeur

**Files:**
- Create: `src/agent_salesforce/clients.py`, `src/agent_salesforce/correspondance/__init__.py`, `src/agent_salesforce/correspondance/comptes.py`
- Test: `tests/test_clients.py`, `tests/test_comptes.py`

**Interfaces:**
- Consumes: `agent_relances.models.Client` (`name`, `email`, `contact`, `professional`, `key`), `Fiche`, `coupe`.
- Produces:
  - `id_compte(client: Client) -> str` = `f"client:{client.key}"` ; `id_contact(client: Client) -> str` = `f"contact:{adresse en minuscules}"`
  - `fiches_compte(client: Client) -> list[Fiche]` : un Account (`Name`, `Type` = « Customer », `Description` = notes coupées), puis un Contact si l'adresse est renseignée (`LastName` = dernier mot de `contact` ou, à défaut, le nom du client ; `FirstName` = le reste ; `Email`, référence `Account`). Un client particulier (`professional=False`) donne quand même un Account (simplification assumée, pas de comptes personnels).
  - `trouver_client(adresse: str, clients: list[Client]) -> Client | None` : adresse identique (sans casse), sinon même domaine ou sous-domaine du domaine du client (`compta.hotel-canuts.fr` → `hotel-canuts.fr`), **jamais** par domaine pour les webmails publics `WEBMAILS = {"gmail.com", "yahoo.fr", "yahoo.com", "hotmail.fr", "hotmail.com", "outlook.fr", "outlook.com", "live.fr", "orange.fr", "free.fr", "wanadoo.fr", "laposte.net", "icloud.com", "sfr.fr"}`.

- [ ] **Step 1 : tests qui échouent**

```python
def test_adresse_exacte(): ...                 # "Compta@Hotel-Canuts.fr" → Hôtel des Canuts
def test_sous_domaine_du_client(): ...         # "x@compta.hotel-canuts.fr" → Hôtel des Canuts
def test_domaine_qui_ressemble_ne_suffit_pas(): ...  # "x@hotel-canuts.fr.evil.com" et "x@faux-hotel-canuts.fr" → None
def test_webmail_jamais_par_domaine(): ...     # "autre@gmail.com" → None ; "sophie.leroy@gmail.com" → Sophie Leroy
def test_fiches_compte_et_contact(): ...       # Account puis Contact, Contact référence Account par id_compte
def test_client_sans_email_pas_de_contact(): ...
```

- [ ] **Step 2 :** Run: `uv run pytest tests/test_clients.py tests/test_comptes.py -q` → Expected: FAIL
- [ ] **Step 3 : implémenter.**
- [ ] **Step 4 :** Run: même commande → Expected: PASS
- [ ] **Step 5 : commit** — `git commit -m "feat: comptes, contacts et rattachement d'un expéditeur"`

---

### Task 5: correspondance email → Salesforce

**Files:**
- Create: `src/agent_salesforce/correspondance/emails.py`, `tests/fabriques.py`
- Test: `tests/test_correspondance_emails.py`

**Interfaces:**
- Consumes: `agent_emails.models.EmailResult`, `Category`, `EmailStatus`, `Urgency` ; `agent_emails.pipeline.runner.RELANCE_NOTE` ; `trouver_client`, `id_compte`, `id_contact`, `Fiche`, `coupe`.
- Produces:
  - `id_email(email: Email) -> str` = `f"email:{message_id sans chevrons}"` (coupé à 120 caractères ; si coupé, suffixe des 12 premiers caractères du sha256 du message_id complet pour rester unique)
  - `fiches_email(resultat: EmailResult, clients: list[Client], aujourd_hui: date) -> list[Fiche]` (liste vide = rien dans Salesforce)
  - `tests/fabriques.py` : `email_trie(categorie, statut=EmailStatus.DRAFT_READY, de="x@inconnu.fr", nom="", extraction=None, brouillon="…", objet="…", resume="…", urgence=Urgency.NORMAL, note=None) -> EmailResult`

Règles (spec § 6, tableau), dans cet ordre :

| Condition | Fiches |
|---|---|
| `status == FRAUD` | une **Task** : `Subject` = « Email bloqué : <objet> », `Description` = raison (`triage.fraud_reason`) + signaux, `Status` = « Not Started », `Priority` = « High », sans `WhatId` |
| `status in {ERROR, IGNORED}`, ou `TO_IGNORE` sans `RELANCE_NOTE` | rien |
| `note == RELANCE_NOTE` | rien ici (les réponses aux relances sont rattachées par la Tâche 6, à partir d'agent-relances) |
| catégorie `prospection` ou `facture` | rien |
| catégorie `reclamation`, `rendez_vous`, `information` | un **Case** : `Subject` = objet, `Description` = résumé + « \n\n » + début du corps (coupé à 32 768), `Origin` = « Email », `Priority` = High/Medium/Low selon l'urgence, `SuppliedEmail`, `SuppliedName`, `Categorie_Agent__c` (libellé français), `Brouillon_Reponse__c` = brouillon, `A_Verifier__c` = statut `SUSPECT` ou `TO_CHECK` ; références `Account` et `Contact` si `trouver_client` trouve le client (`Contact` seulement si l'adresse du client est identique à celle de l'expéditeur) ; pour `SUSPECT`, pas de brouillon |
| catégorie `demande_devis`, client trouvé | une **Opportunity** : `Name` = « Devis – <résumé> » (coupé à 120), `StageName` = « Qualification », `CloseDate` = `aujourd_hui + 30 jours`, `Description` = résumé + extraction (produit, quantité, date souhaitée, budget), `Brouillon_Reponse__c`, référence `Account` |
| catégorie `demande_devis`, expéditeur inconnu | un **Lead** : `LastName` = `extraction.contact.name` sinon `sender_name` sinon la partie locale de l'adresse ; `Company` = `extraction.contact.company` sinon « Particulier » si webmail sinon le domaine ; `Email`, `LeadSource` = « Email », `Description`, `Brouillon_Reponse__c` |

- [ ] **Step 1 : tests qui échouent** (un test par ligne du tableau, plus :)

```python
def test_fraude_ne_cree_qu_une_tache(): ...           # aucune Case/Lead, Task Priority "High"
def test_prospection_imitant_un_client_ne_cree_rien(): ...
def test_reclamation_client_connu_rattachee(): ...    # Case avec Account {"Id_Agent__c": "client:..."}
def test_reclamation_inconnu_sans_compte(): ...       # Case sans clé Account
def test_suspect_a_verifier_sans_brouillon(): ...
def test_devis_inconnu_sans_nom_ni_entreprise(): ...  # de="contact@studio-lumen.fr", nom="" → LastName "contact", Company "studio-lumen.fr"
def test_devis_particulier_webmail(): ...             # Company "Particulier"
def test_devis_client_connu_opportunite(): ...        # CloseDate 2026-11-14 pour aujourd_hui 2026-10-15
def test_reponse_a_une_relance_ignoree(): ...
def test_textes_longs_coupes(): ...                   # objet de 400 caractères → Subject de 255
def test_id_email_stable_et_unique(): ...             # même message_id → même id ; deux ids longs proches → ids différents
```

- [ ] **Step 2 :** Run: `uv run pytest tests/test_correspondance_emails.py -q` → Expected: FAIL
- [ ] **Step 3 : implémenter.**
- [ ] **Step 4 :** Run: même commande → Expected: PASS
- [ ] **Step 5 : commit** — `git commit -m "feat: chaque email trié devient la bonne fiche Salesforce"`

---

### Task 6: factures émises et relances

**Files:**
- Create: `src/agent_salesforce/correspondance/factures.py`, `src/agent_salesforce/correspondance/relances.py`
- Test: `tests/test_correspondance_factures.py`, `tests/test_correspondance_relances.py`

**Interfaces:**
- Consumes: `agent_factures.storage.repository.StoredInvoice`, `agent_factures.extraction.models.Direction` ; `agent_relances.storage.repository.StoredReminder`, `agent_relances.models.ReminderStatus`, `STAGE_LABELS`, `client_key` ; `agent_relances.outbox.reference` ; `id_compte`.
- Produces:
  - `fiche_facture(stockee: StoredInvoice) -> Fiche | None` : `None` si la facture n'est pas émise ou n'a pas de client. `id_externe` = `f"facture:{numero}"`, `Name` = numéro, `Compte__r` → `f"client:{client_key(customer)}"`, montants, dates, `Payee_Le__c`.
  - `STATUTS = {TO_VALIDATE: "À valider", VALIDATED: "Validée", POSTPONED: "Reportée", CANCELLED: "Annulée", HUMAN: "À traiter par un humain"}`
  - `fiche_relance(relance: StoredReminder) -> Fiche` : `id_externe` = `Name` = `reference("R", relance.id)` ; `Compte__r` → `client:{relance.client_key}` ; `Statut__c` = `STATUTS[...]` ; `Palier__c` = `STAGE_LABELS[stage]` ; `Ton__c` ; `Objet__c` ; `Texte__c` ; `Montant_Total__c` = somme des factures ; `Factures__c` = une ligne par facture « <numéro> — <montant> € — <n> jours de retard » ; `Problemes__c` = problèmes joints par des retours à la ligne ; `Source__c`.
  - `fiche_fiche_manquante(nom_client: str) -> Fiche` : Task `id_externe` = `f"fiche-manquante:{client_key(nom)}"`, `Subject` = « Compléter la fiche client : <nom> » (adresse email manquante, aucune relance possible).
  - `fiche_reponse(reponse: dict) -> Fiche | None` (dictionnaire de `RecoveryStore.list_replies()`) : Task `id_externe` = `f"reponse:{reponse['id']}"`, `Subject` = « Réponse du client : <objet> », `Description` = résumé + intention + action proposée, `WhatId` → la `Relance__c` de la référence trouvée dans l'objet ; `None` si aucune référence `R-` ou si `suspicious`.

Les relances escaladées (`a_un_humain`) sont déjà stockées par agent-relances au statut `HUMAN` et passent donc par `fiche_relance`.

- [ ] **Step 1 : tests qui échouent**

```python
def test_facture_recue_ignoree(): ...
def test_facture_emise(): ...                 # Name "F-2026-031", Compte__r client:..., Montant_TTC__c Decimal → float ou str accepté par simple-salesforce
def test_facture_payee_porte_la_date(): ...
def test_relance_a_valider(): ...             # Name "R-00007", Statut__c "À valider", Montant_Total__c = somme
def test_tous_les_statuts_ont_un_libelle(): ...  # chaque ReminderStatus est une clé de STATUTS
def test_reponse_rattachee_a_sa_relance(): ...   # objet "Re: … [Réf. R-00007]" → WhatId Relance__c R-00007
def test_reponse_suspecte_ou_sans_reference_ignoree(): ...
```

- [ ] **Step 2 :** Run: `uv run pytest tests/test_correspondance_factures.py tests/test_correspondance_relances.py -q` → Expected: FAIL
- [ ] **Step 3 : implémenter** (les montants partent en `float(Decimal)` : Salesforce stocke la devise avec 2 décimales).
- [ ] **Step 4 :** Run: même commande → Expected: PASS
- [ ] **Step 5 : commit** — `git commit -m "feat: factures émises et relances en fiches Salesforce"`

---

### Task 7: lecture des agents

**Files:**
- Create: `src/agent_salesforce/sources.py`
- Test: `tests/test_sources.py`

**Interfaces:**
- Consumes: `Chemins`, `ENTREPRISE`, `DOMAINE` ; agents : `InvoiceRepository`, `connect` (factures), `ReminderStore`, `RecoveryStore`, `InvoiceSource`, `prepare_today`, `process_replies`, `Pipeline`, `PipelineConfig`, `InvoiceAgent`, `KnownSenders`, `parse_eml`.
- Produces:
  - `lire_clients(c: Chemins) -> list[Client]`
  - `lire_factures_emises(c: Chemins) -> list[StoredInvoice]` (`list_all()` filtré sur `Direction.ISSUED`)
  - `trier_boite(c: Chemins, aujourd_hui: date, api) -> tuple[list[EmailResult], float]` : un `Pipeline` par email, **séquentiel**, construit comme `serveur-mcp-pme/workers/emails.py::_pipeline` (mêmes `DOMAINES_CONNUS`, `KnownSenders`) ; un email qui lève une exception devient un `EmailResult(status=ERROR, error=...)` sans arrêter les autres ; rend aussi le coût total.
  - `preparer_relances(c: Chemins, aujourd_hui: date, api) -> tuple[list[StoredReminder], list[str], float]` : `prepare_today(...)` comme `serveur-mcp-pme/workers/relances.py::preparer`, puis `store.list_reminders()` ; rend les relances, les clients sans fiche (`missing_clients`) et le coût.
  - `lire_reponses(c: Chemins, aujourd_hui: date, api) -> tuple[list[dict], float]` : `process_replies(...)` puis `recovery.list_replies()`.
  - Le paramètre `api` est un client `anthropic.Anthropic` ou `None` ; `trier_boite` exige un client (sinon `ValueError("Clé ANTHROPIC_API_KEY manquante dans agent-salesforce/.env")`), `preparer_relances` et `lire_reponses` acceptent `None` (brouillons de secours d'agent-relances).

- [ ] **Step 1 : tests qui échouent** (sur un espace réinitialisé à partir du **vrai** instantané `demo/instantane/`, sans clé API)

```python
def test_clients_de_la_demo(espace): ...         # 10 clients, dont "Hôtel des Canuts"
def test_factures_emises_seulement(espace): ...  # toutes Direction.ISSUED, au moins une payée
def test_relances_sans_cle_api(espace): ...      # api=None : au moins une relance "a_valider", source "secours", coût 0
def test_tri_sans_cle_refuse(espace): ...        # api=None → ValueError mentionnant ANTHROPIC_API_KEY
def test_tri_un_email_en_erreur_n_arrete_pas_les_autres(espace, monkeypatch): ...  # Pipeline.process simulé qui lève sur 1 fichier
```

- [ ] **Step 2 :** Run: `uv run pytest tests/test_sources.py -q` → Expected: FAIL
- [ ] **Step 3 : implémenter.**
- [ ] **Step 4 :** Run: même commande → Expected: PASS
- [ ] **Step 5 : commit** — `git commit -m "feat: lecture des trois agents dans l'espace de démo"`

---

### Task 8: synchronisation, rapport et nettoyage

**Files:**
- Create: `src/agent_salesforce/synchro.py`
- Test: `tests/test_synchro.py`

**Interfaces:**
- Consumes: Tâches 3 à 7.
- Produces:
  - `@dataclass class Rapport: crees: Counter[str]; mis_a_jour: Counter[str]; erreurs: list[tuple[str, str]]; appels: int; secondes: float; cout_usd: float` avec `Rapport.texte() -> str` (résumé en français : une ligne par objet, puis les erreurs avec leur identifiant)
  - `@dataclass class Matinee: clients: list[Client]; factures: list[StoredInvoice]; emails: list[EmailResult]; relances: list[StoredReminder]; fiches_manquantes: list[str]; reponses: list[dict]; cout_usd: float`
  - `fiches_de_la_matinee(m: Matinee, aujourd_hui: date) -> list[Fiche]` dans l'ordre : comptes et contacts, factures, relances, tâches de fiches manquantes, emails, réponses (les références pointent toujours vers une fiche déjà envoyée).
  - `envoyer(fiches: list[Fiche], crm: Crm) -> Rapport` : une erreur sur une fiche est notée et l'envoi continue.
  - `synchroniser(config: Config, crm: Crm, api) -> Rapport` : `assurer()`, lecture des agents (Tâche 7), `fiches_de_la_matinee`, `envoyer`, coût et durée.

- [ ] **Step 1 : tests qui échouent** (avec `FauxCrm` et une `Matinee` construite par les fabriques)

```python
def test_ordre_respecte_les_references(): ...     # FauxCrm n'enregistre aucune erreur « référence introuvable »
def test_rejouer_deux_fois_sans_doublon(): ...    # 2e envoi : crees vide, mis_a_jour == 1er crees, même nombre de fiches dans FauxCrm
def test_une_fiche_refusee_n_arrete_pas_les_autres(): ...  # FauxCrm(refuser={"facture:F-2026-031"}) → 1 erreur, toutes les autres envoyées
def test_rapport_lisible(): ...                   # texte contient "Case" et l'identifiant en erreur
def test_nettoyage_puis_resynchronisation(): ...  # supprimer_fiches_du_pont puis envoyer → mêmes fiches recréées
```

- [ ] **Step 2 :** Run: `uv run pytest tests/test_synchro.py -q` → Expected: FAIL
- [ ] **Step 3 : implémenter.**
- [ ] **Step 4 :** Run: `uv run pytest -q` (toute la suite) → Expected: PASS
- [ ] **Step 5 : commit** — `git commit -m "feat: synchronisation de la matinée sans doublon, rapport"`

---

### Task 9: commandes

**Files:**
- Create: `src/agent_salesforce/cli.py`
- Test: `tests/test_cli.py`

**Interfaces:**
- Produces: `main(argv: list[str] | None = None) -> int` avec trois commandes (argparse) :
  - `agent-salesforce reinitialiser` : remet l'espace de démo à zéro (sans toucher à Salesforce) ;
  - `agent-salesforce synchroniser [--reinitialiser]` : lance `synchroniser` sur `SalesforceCrm.depuis_cli(config.alias_org)` et affiche `Rapport.texte()` ; code retour 1 si le rapport contient des erreurs ;
  - `agent-salesforce nettoyer-salesforce --oui` : supprime les fiches du pont et affiche le nombre par objet ; sans `--oui`, affiche ce qui serait supprimé et ne fait rien.
  - Toute `ErreurCrm` ou `ValueError` attendue → message en français sur la sortie d'erreur, code retour 2, pas de trace Python.

- [ ] **Step 1 : tests qui échouent** (`SalesforceCrm.depuis_cli` et `synchroniser` remplacés par monkeypatch)

```python
def test_nettoyer_sans_oui_ne_supprime_rien(capsys, monkeypatch): ...
def test_erreur_crm_message_clair(capsys, monkeypatch): ...  # code 2, "sf org login web" dans stderr, pas de "Traceback"
def test_synchroniser_code_1_si_erreurs(monkeypatch): ...
```

- [ ] **Step 2 :** Run: `uv run pytest tests/test_cli.py -q` → Expected: FAIL
- [ ] **Step 3 : implémenter.**
- [ ] **Step 4 :** Run: `uv run pytest -q` → Expected: PASS
- [ ] **Step 5 : commit** — `git commit -m "feat: commandes reinitialiser, synchroniser, nettoyer-salesforce"`

---

### Task 10: la vraie organisation, la mesure et le README

Cette tâche demande **Michael** pour trois gestes qu'un agent ne doit pas faire à sa place (création de compte, connexion) :

- [ ] **Step 1 (Michael) : créer l'organisation gratuite.** Inscription à la Developer Edition (de préférence la variante avec Agentforce, si elle est toujours gratuite) ; vérifier ce point au moment de l'inscription.
- [ ] **Step 2 (Michael) : installer Salesforce CLI et se connecter.**

```bash
npm install --global @salesforce/cli
```

```bash
sf org login web --alias atelier-lumiere
```

- [ ] **Step 3 : déployer les métadonnées.**

Run: `sf project deploy start --target-org atelier-lumiere`
Expected: « Deploy Succeeded », tous les composants de `force-app/` déployés.

Avant le déploiement, ajouter l'ensemble d'autorisations `force-app/main/default/permissionsets/Pont_Agents.permissionset-meta.xml` (lecture et écriture sur Facture__c, Relance__c et chaque champ créé à la Tâche 2), puis l'attribuer : `sf org assign permset --name Pont_Agents --target-org atelier-lumiere`. Sans lui, les champs déployés sont invisibles et les envois échouent.

- [ ] **Step 4 : test d'intégration** `tests/test_salesforce_reel.py` (marqueur `salesforce`) : nettoyer, envoyer une `Matinee` minimale (1 client, 1 facture, 1 relance, 1 email de réclamation, 1 fraude), vérifier par SOQL que chaque fiche existe et que la Case est rattachée au compte, renvoyer et vérifier qu'aucune fiche n'est en double, nettoyer.

Run: `uv run pytest -m salesforce -q`
Expected: PASS

- [ ] **Step 5 : rejouer la vraie matinée et mesurer** (clé `ANTHROPIC_API_KEY` dans `.env`, coût attendu de l'ordre de 0,15 $)

Run: `uv run agent-salesforce nettoyer-salesforce --oui && uv run agent-salesforce synchroniser --reinitialiser`, deux fois de suite (la seconde sans nettoyage).
Expected: code retour 0 ; même nombre de fiches après le second passage ; noter fiches par objet, appels à l'API, secondes et coût.

- [ ] **Step 6 : captures** de vrais écrans Salesforce (fiche d'Hôtel des Canuts avec ses factures, relances et demandes ; liste des Leads ; tâche « Email bloqué ») dans `docs/captures/`.
- [ ] **Step 7 : README** : la phrase d'accroche, les captures, ce que fait l'étape A, les chiffres mesurés au Step 5, comment l'installer (Steps 1 à 3, `uv sync`, `.env`), liens vers la suite et vers serveur-mcp-pme, « étapes B et C à venir ».
- [ ] **Step 8 : commit** — `git commit -m "docs: étape A en vraie organisation, chiffres mesurés, captures"`

Pousser sur GitHub (nouveau dépôt public `agent-salesforce`) et ajouter le lien dans `agent-pme-suite` se font **sur accord de Michael**, après relecture.
