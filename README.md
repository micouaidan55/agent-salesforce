# agent-salesforce

**Trois agents IA trient les emails, vérifient les factures et préparent les relances d'impayés. Ce pont écrit leur travail dans Salesforce, là où l'équipe commerciale et le service client travaillent vraiment.**

Projet de portfolio de Michael Aidan, pour la PME fictive **Atelier Lumière SAS** (luminaires, Lyon). Rien n'est jamais envoyé, payé ni transmis à un vrai client : les agents proposent, un humain valide.

> Trois étapes. A : les agents écrivent dans Salesforce. B : un humain décide dans Salesforce (Flow d'approbation, Apex, page Lightning) et le code applique sa décision. C : Salesforce appelle lui-même les agents, hébergés sur Render, depuis un bouton de la fiche client ou depuis Agentforce.

## Ce qu'on voit dans Salesforce

La fiche du client Hôtel des Canuts réunit ses factures, sa relance à valider et sa demande client, sur une seule page.

![Fiche du compte Hôtel des Canuts](docs/captures/compte-hotel-des-canuts.png)

Un prospect inconnu devient un Lead, un devis d'un client connu une Opportunity.

![Prospect Camille Fontaine créé depuis un email](docs/captures/prospect.png)

Un email suspect devient une demande « à vérifier », sans réponse proposée (ici, Galerie Nova). Un email *confirmé* comme fraude par un humain ne crée ni demande ni prospect, seulement une tâche « Email bloqué » : le code le fait, mais la démo mesurée n'en contient pas.

![Demande à vérifier de Galerie Nova](docs/captures/demande-a-verifier.png)

## Ce que fait l'étape A

Le pont rejoue la matinée de l'entreprise (boîte mail, factures, relances) et envoie les résultats dans Salesforce par l'API REST.

| Ce que produisent les agents | Ce qui apparaît dans Salesforce |
|---|---|
| Un client connu (agent-relances) | Un compte (Account) et son contact |
| Une réclamation, un rendez-vous, une demande d'information | Une demande client (Case) rattachée au compte, avec le brouillon de réponse et la case « à vérifier » |
| Une demande de devis d'un client connu | Une opportunité (Opportunity) sur son compte |
| Une demande de devis d'un inconnu | Un prospect (Lead) |
| Une facture émise (agent-factures) | Une facture (`Facture__c`, objet sur mesure) sur le compte du client, avec un statut de paiement calculé par formule |
| Une relance préparée (agent-relances) | Une relance à valider (`Relance__c`) : palier, ton, montant, texte, problèmes détectés |
| Une réponse du client à une relance | Une tâche (Task) sur la relance |
| Un client sans fiche | Une tâche « Compléter la fiche client » |
| Un email suspect (catégorie réclamation, rendez-vous, information ou devis) | Une demande (Case) marquée « à vérifier », sans brouillon de réponse |
| Un email confirmé comme fraude par un humain | Une tâche « Email bloqué », rien d'autre (absent de la démo mesurée) |

Choix de conception qui comptent :

- **Aucun doublon.** Chaque fiche porte l'identifiant de l'agent d'origine dans un champ externe `Id_Agent__c`. Renvoyer la matinée met les fiches à jour au lieu de les recréer (upsert par l'API composite, vérifié en vraie organisation).
- **Les agents restent la source de vérité** sur les montants. `Facture__c` est une copie en lecture seule.
- **Le contenu des emails est une donnée, jamais une consigne.** Un email suspect donne une demande marquée « à vérifier », sans réponse proposée.
- **Les métadonnées sont dans Git** (`force-app/`) : objets, champs, mises en page, onglets et ensemble d'autorisations `Pont_Agents` se déploient avec Salesforce CLI.
- **Les écritures contournent volontairement les règles de doublon** de Salesforce (en-tête `Sforce-Duplicate-Rule-Header`), pour que des fiches de démo proches ne bloquent pas le pont.

## Chiffres mesurés

Mesurés sur une vraie organisation Developer Edition (Agentforce), avec le jeu de démo figé (`demo/instantane/`), date de la démo fixée au 15/10/2026.

| | 1er passage (organisation vide) | 2e passage (sans nettoyage) |
|---|---|---|
| Fiches créées | 68 | 0 |
| Fiches mises à jour | 0 | 68 |
| Erreurs | 0 | 0 |
| Appels à l'API Salesforce | 78 | 78 |
| Durée | 181,6 s | 158,9 s |
| Coût Claude (agents) | 0,156 $ | 0,153 $ |

Fiches par objet, identiques après les deux passages : 11 comptes, 10 contacts, 5 demandes (Case), 1 prospect (Lead), 2 opportunités, 19 factures, 15 relances, 5 tâches.

- Le temps comprend les appels à Claude (tri des 18 emails de la boîte, préparation des relances, lecture des réponses) et les envois à Salesforce ; la part de chacun n'a pas été mesurée séparément.
- Les appels Salesforce sont comptés par le pont lui-même : chaque requête SOQL et chaque écriture (une par fiche ; une tâche, qui n'a pas d'identifiant externe, demande en plus des recherches).
- Le champ formule `Statut_Paiement__c` compare l'échéance à la vraie date du jour de Salesforce, pas à la date de la démo : une facture « à payer » le 15/10/2026 s'affiche « en retard » plus tard.

## Étape B : décider dans Salesforce

Deux mots de vocabulaire. Un **Flow** est un déroulé d'écrans et d'actions que l'on construit dans Salesforce sans écrire de code. **Apex** est le langage de programmation de Salesforce, utilisé ici pour la chronologie du client.

Le circuit :

1. L'agent prépare la relance, le pont l'écrit dans Salesforce avec le statut « À valider ».
2. Un humain ouvre la relance, lance l'action « Décider » (un Flow à écran) et choisit **Approuver**, **Reporter** ou **Annuler** (raison obligatoire). Il peut corriger le texte.
3. `appliquer-decisions` lit ces décisions et les rejoue dans agent-relances.

**Le code a le dernier mot.** Une relance approuvée n'est « Validée » qu'après le contrôle d'agent-relances (montants, facture déjà payée, etc.). Si le contrôle refuse, la relance passe en « Bloquée par le contrôle », la raison s'écrit en clair, la décision est vidée et un Flow crée la tâche « Relance bloquée par le contrôle : R-… ». Rien n'est jamais envoyé : une relance validée produit seulement un fichier `.eml` dans la boîte d'envoi de l'espace de démo. Les règles de validation Salesforce empêchent aussi d'annuler sans raison ou de valider sans approbation. La raison s'écrit en clair sur la fiche, par exemple « Montant absent : 5 235,60 € / Montant non prévu : 5 325,60 € ». Sur la fiche, tous les champs sont en lecture seule : on ne décide, et on ne corrige l'objet et le texte, que par le bouton « Décider ».

![Écran « Votre décision » du Flow](docs/captures/decider.png)

![Relance bloquée par le contrôle, avec son statut et la tâche créée pour l'humain](docs/captures/relance-bloquee.png)

La fiche d'un client affiche une chronologie (composant Lightning, Apex) qui mélange ses emails, factures et relances (et les réponses des clients quand il y en a). Un rapport « Impayés par client » donne le total dû : 11 factures, 21 685,90 € TTC.

![Fiche Hôtel des Canuts avec la chronologie](docs/captures/chronologie.png)

![Rapport Impayés par client](docs/captures/rapport-impayes.png)

La page Lightning du compte remplace la page standard de tous les comptes de l'organisation de démo. Pour revenir en arrière : retirer l'`actionOverride` View d'Account dans les métadonnées, ou, dans Setup, passer par Lightning App Builder.

Chiffres mesurés sur la vraie organisation :

| | |
|---|---|
| Tests Python | 205 (sans réseau ni clé) |
| Tests sur la vraie organisation | 3, tous passés |
| Tests Apex | 9 sur 9 ; couverture de l'organisation 94 %, `ChronologieClient` 95 % |
| `appliquer-decisions` (2 décisions) | 3 appels Salesforce, 0 $ de Claude : une relance « Validée » avec son eml, une « Bloquée par le contrôle » (montant faux dans le texte) |
| Resynchronisation ensuite | 0 fiche créée, 68 mises à jour, 0 erreur, 1 décision réappliquée, 79 appels, 155,6 s, 0,154 $ ; les statuts ne bougent pas, toujours 15 relances |

## Étape C : Salesforce appelle les agents

À l'étape B, il fallait lancer `appliquer-decisions` à la main. Désormais Salesforce appelle les agents lui-même : le pont est hébergé sur Render, et Salesforce le joint par un **identifiant nommé** (Named Credential) qui porte une clé partagée.

```mermaid
sequenceDiagram
    actor H as Humain
    participant SF as Salesforce
    participant P as Pont (Render)
    participant A as Agents de la suite
    H->>SF: bouton de la fiche, « Décider » ou Agentforce
    SF->>SF: Demande_Agent__c « En attente »
    SF->>P: POST /taches (Apex Queueable, clé X-Cle-Pont)
    P-->>SF: 202 : la demande est prise
    P->>SF: « En cours » (OAuth client credentials)
    P->>A: vérifier, préparer, lire, appliquer
    A-->>P: verdicts et brouillons
    P->>SF: résultats, statuts, « Terminée »
    SF-->>H: l'encart se met à jour tout seul
```

Ce qui s'ajoute dans Salesforce :

- **L'encart Agents** sur la fiche du client : trois boutons (« Vérifier les factures », « Préparer la relance », « Lire les réponses ») et les dernières demandes, qui passent seules de « En attente » à « En cours », puis « Terminée ».
- **Les réponses des clients** (`Reponse_Client__c`), avec leur propre bouton « Décider » : confirmer l'action proposée (un échéancier, une date promise…), l'écarter ou noter un accord pris par téléphone. Après la décision, le Flow lance lui-même l'agent qui l'applique : plus de commande à taper.
- **Les garde-fous restent** : une réponse jugée suspecte (un « nouveau RIB » envoyé en réponse à une relance) ne se décide pas, et l'agent applique la décision de l'humain, jamais la sienne.
- **Agentforce** : un sujet « Agents d'Atelier Lumière » (voir [docs/agentforce.md](docs/agentforce.md)). On écrit « Vérifie les factures de l'Hôtel des Canuts » : Agentforce retrouve le compte et lance la même demande que le bouton. Il refuse d'appliquer une décision lui-même et renvoie vers « Décider ».

![Fiche de l'Hôtel des Canuts : l'encart Agents et ses demandes terminées, à côté des factures et de la relance](docs/captures/agents-fiche.png)

![Agentforce lance la vérification des factures de l'Hôtel des Canuts, avec la trace de son raisonnement](docs/captures/agentforce.png)

![Agentforce refuse d'appliquer une décision et renvoie vers le bouton Décider](docs/captures/agentforce-refus.png)

![Une réponse suspecte ne se décide pas](docs/captures/reponse-suspecte.png)

![Après la décision, l'agent l'applique tout seul](docs/captures/reponse-decider.png)

Chiffres mesurés le 07/12/2026 sur la vraie organisation, pont hébergé sur l'offre gratuite de Render :

| Demande | Durée côté pont | Coût Claude | Résultat |
|---|---|---|---|
| Vérifier les factures, premier appel après un redémarrage | 171 s | 0,15 $ | espace de travail reconstruit (matinée rejouée, décisions réappliquées), puis 4 factures lues dont 1 en retard |
| Vérifier les factures, depuis Agentforce | 1,4 s | 0 $ | même verdict, déjà connu |
| Préparer la relance d'un client déjà relancé | 1 s | 0 $ | aucun doublon : la relance existante et la décision humaine sont gardées |
| Appliquer une décision (réponse ou relance) | 0,7 à 4,4 s | 0 $ | 4 appels Salesforce ; réponse « Appliquée », relance « Validée » avec son email prêt, non envoyé |

| | |
|---|---|
| Tests Python | 329 (sans réseau ni clé) |
| Tests Apex | 21 sur 21 ; couverture de l'organisation 95 % (`AgentPont` 95 %, `AgentPontAppel` 98 %) |

Les durées sont mesurées par le pont, du début à la fin du travail. Le réveil du service gratuit après une pause (jusqu'à une minute) s'y ajoute côté utilisateur. Sur cette offre, le disque est effacé à chaque redémarrage : le pont reconstruit alors son espace depuis la démo et rejoue les décisions déjà prises dans Salesforce, qui reste la référence.

## Installer

1. **Créer une organisation** Developer Edition gratuite (la variante Agentforce convient) sur [developer.salesforce.com](https://developer.salesforce.com/signup). Choisir la langue française et la devise **euro (EUR)** : les montants sont envoyés en euros.
2. **Installer Salesforce CLI et se connecter :**

   ```bash
   npm install --global @salesforce/cli
   sf org login web --alias atelier-lumiere
   ```

3. **Déployer les métadonnées, puis s'attribuer l'ensemble d'autorisations** (sans lui, les champs sont invisibles et les envois échouent) :

   ```bash
   sf project deploy start --target-org atelier-lumiere
   sf org assign permset --name Pont_Agents --target-org atelier-lumiere
   ```

   Pour que Salesforce puisse appeler le pont (bouton de la fiche client, Agentforce), **saisir la clé du pont** : Setup › Identifiants nommés › onglet *Identifiants externes* › **Pont Agents** › principal **Pont** › Modifier › *Paramètres d'authentification* › Ajouter : nom `Cle`, valeur = la même que la variable `PONT_CLE` du pont. Cette valeur n'est jamais dans le dépôt ; l'identifiant nommé l'envoie dans l'en-tête `X-Cle-Pont`.

4. **Installer le pont** (Python 3.12 et [uv](https://docs.astral.sh/uv/)) :

   ```bash
   uv sync
   cp .env.example .env   # puis renseigner ANTHROPIC_API_KEY
   ```

   Le fichier `.env` contient la clé Anthropic, l'alias de l'organisation (`SF_ALIAS`) et la date de la démo (`SF_DATE`). Aucun jeton Salesforce n'y figure : le pont le demande à Salesforce CLI à chaque lancement.

## Mettre le pont en ligne

Pour que le bouton de Salesforce joigne le pont, il faut l'héberger. Le fichier `render.yaml` décrit le service pour [Render](https://render.com) (offre gratuite). Le service tourne avec un seul processus : ne pas ajouter `--workers`, la règle « une tâche à la fois » en dépend. Quatre étapes, à faire soi-même : les secrets ne passent jamais par le dépôt.

1. **Créer l'application cliente externe « Pont Render » dans Salesforce.** Setup › Recherche rapide « clientes externes » › Gestionnaire d'applications clientes externes › Nouvelle application cliente externe. Activer OAuth, puis le flux *Client Credentials* (identifiants du client). Périmètres : `api` et `refresh_token`. Ensuite, onglet **Stratégies** › Modifier : cocher aussi le flux identifiants client, saisir comme utilisateur d'exécution son **nom d'utilisateur Salesforce complet** (le champ n'a pas de liste) et choisir « Assouplir les restrictions IP » (Render appelle depuis des adresses qui changent). Sans cette partie, Salesforce refuse la connexion du pont. Copier ensuite la clé client (`SF_CLIENT_ID`) et le secret client (`SF_CLIENT_SECRET`). Le My Domain (`SF_DOMAINE`) est l'adresse de l'organisation, du type `https://xxxx.develop.my.salesforce.com`.
2. **Créer le service sur Render.** New › Blueprint, choisir le dépôt public et la branche qui contient `render.yaml`. Render lit `render.yaml` et demande les cinq variables secrètes : `ANTHROPIC_API_KEY`, `PONT_CLE`, `SF_DOMAINE`, `SF_CLIENT_ID`, `SF_CLIENT_SECRET`. Pour `PONT_CLE`, générer une longue chaîne au hasard dans son terminal, puis la coller dans Render :

   ```bash
   openssl rand -hex 32
   ```

3. **Saisir la même clé dans Salesforce.** Dans Lightning Experience (pas Salesforce Classic, qui ne montre pas les identifiants externes) : Setup › Identifiants nommés › onglet *Identifiants externes* › **Pont Agents** › principal **Pont**. Ajouter un paramètre d'authentification nommé exactement `Cle`, avec la même valeur que `PONT_CLE`. Ce paramètre n'est pas dans les métadonnées du dépôt : sans lui, le pont répond `401`. Vérifier aussi que l'URL de l'identifiant nommé **Pont Agents** est celle du service Render.
4. **S'attribuer l'ensemble d'autorisations** `Pont_Agents`, si ce n'est pas déjà fait (voir « Installer »).

Pour vérifier : `https://<service>.onrender.com/sante` doit répondre `"ok": true`, avec `true` pour chacune des cinq variables (la page dit seulement si elles sont présentes, jamais leur valeur). Une demande sans clé doit recevoir `401`. La première demande après une pause de l'offre gratuite peut prendre jusqu'à une minute : le service se réveille. L'espace de travail est dans `/tmp` : il est reconstruit à chaque redémarrage, et les décisions déjà prises dans Salesforce ne bougent pas.

### Dépannage

- **La demande reste « En attente ».** Le pont l'a reçue mais n'a pas pu écrire dans Salesforce. Ouvrir `https://<service>.onrender.com/sante` : chaque variable doit valoir `true`. Lire ensuite le journal du service sur Render (onglet *Logs*). Vérifier `SF_DOMAINE` (l'adresse `https://….my.salesforce.com` de l'organisation), `SF_CLIENT_ID` et `SF_CLIENT_SECRET`, puis l'utilisateur d'exécution du flux *Client Credentials*, réglé dans l'onglet *Stratégies* de l'application : il doit exister et avoir l'ensemble d'autorisations `Pont_Agents`. Salesforce dit pourquoi il refuse : Setup › Historique des connexions, application « Pont Render ». « Missing Consumer Key Parameter » s'y est affiché avec un secret client mal recopié : le recopier avec le bouton *Copier*, puis l'enregistrer sur Render. Si `SF_CLIENT_ID` est saisi sans `SF_DOMAINE` ou sans `SF_CLIENT_SECRET`, le pont refuse la demande (`503`, « Pont mal configuré. ») et Salesforce la passe en « Erreur ».
- **La demande passe en « Erreur » avec le code 401.** La valeur du paramètre `Cle` dans Salesforce doit être exactement celle de `PONT_CLE` sur Render, sans espace en trop ni caractère oublié.

## Utiliser

```bash
uv run agent-salesforce synchroniser          # remet l'espace de démo à zéro, rejoue la matinée, écrit dans Salesforce
uv run agent-salesforce nettoyer-salesforce   # liste ce qui serait supprimé ; ajouter --oui pour confirmer (efface aussi les décisions prises dans Salesforce)
uv run agent-salesforce appliquer-decisions   # applique les décisions prises dans Salesforce, sans appel à Claude
uv run agent-salesforce reinitialiser         # remet l'espace de démo local à zéro, sans toucher à Salesforce
```

`nettoyer-salesforce` supprime aussi les décisions prises dans Salesforce (relances validées, bloquées, textes corrigés) : elles ne seront pas rejouées. `synchroniser` rejoue au contraire les décisions déjà prises dans Salesforce et ne réécrit jamais ce que l'humain possède (texte, statut, raison).

## Tests

```bash
uv run pytest -q                  # 329 tests, sans clé d'API ni organisation Salesforce
uv run pytest -m salesforce -q    # 3 tests d'intégration sur la vraie organisation (elle est nettoyée avant et après : les décisions prises dans Salesforce sont donc supprimées, elles ne seront pas rejouées)
```

## La suite

Ce pont prolonge une suite d'agents pour la même PME :

- [agent-emails](https://github.com/micouaidan55/agent-emails) : tri de la boîte mail, brouillons de réponse, détection de fraude ;
- [agent-factures](https://github.com/micouaidan55/agent-factures) : extraction et contrôle des factures ;
- [agent-relances](https://github.com/micouaidan55/agent-relances) : relances d'impayés, avec montants vérifiés par le code ;
- [serveur-mcp-pme](https://github.com/micouaidan55/serveur-mcp-pme) : la suite exposée à Claude Desktop par un serveur MCP.
