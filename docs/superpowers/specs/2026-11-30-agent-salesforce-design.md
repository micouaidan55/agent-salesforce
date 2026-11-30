# Agents IA branchés sur Salesforce — conception

Date : 30/11/2026. Projet de portfolio de Michael Aidan. Nom de travail : `agent-salesforce`.

## 1. Intention

Michael veut pouvoir écrire « Salesforce » sur son CV de façon crédible, avec un projet concret à montrer. Il vise
deux publics à la fois :

- **les cabinets et intégrateurs Salesforce** : ils doivent voir qu'il sait construire **dans** la plateforme
  (objets, automatisations, Apex, Agentforce, métadonnées versionnées) ;
- **les entreprises qui recrutent un profil IA ou chef de produit** : elles doivent voir qu'il sait **brancher** des
  agents IA sur l'outil où les équipes travaillent déjà.

Le projet prolonge la suite d'agents existante (agent-emails, agent-factures, agent-relances, serveur-mcp-pme) pour
la même PME fictive, **Atelier Lumière SAS**. Il raconte la même histoire, celle d'un ancien gestionnaire de centres
de santé qui automatise l'administratif, mais là où une équipe commerciale et un service client travaillent vraiment :
dans Salesforce.

## 2. Ce qu'on voit se passer (la chaîne complète)

1. **Un email arrive.** agent-emails le trie. Selon la catégorie :
   - une réclamation, une demande de rendez-vous ou d'information d'un client connu devient une **demande client
     (Case)** rattachée à son compte ;
   - une demande de devis ou un message d'un inconnu devient un **prospect (Lead)** ;
   - un email jugé frauduleux ne crée **rien** dans Salesforce, sauf une alerte visible (voir § 6) ;
   - la réponse proposée par l'agent est attachée à la fiche, au statut « brouillon à valider ».
2. **Une facture est vérifiée.** Une facture validée par un humain dans agent-factures apparaît sur le **compte du
   client** dans Salesforce (objet sur mesure `Facture__c`), avec son statut de paiement et les anomalies trouvées.
3. **Une facture n'est pas payée.** agent-relances prépare la relance (palier, ton, montant vérifié par le code).
   Elle apparaît dans Salesforce comme une **relance à valider** (`Relance__c`) sur la fiche du client.
4. **Un humain valide dans Salesforce.** Une automatisation demande l'approbation avant toute relance. Une fois
   approuvée, la décision redescend vers agent-relances (statut « validée »). **Rien n'est jamais vraiment envoyé**,
   comme dans le reste de la suite.
5. **La fiche client raconte tout** : emails reçus, factures, relances, réponses du client, sur une seule page.

## 3. Objectifs, non-objectifs, anti-objectifs

**Objectifs**
- Une vraie organisation Salesforce (Developer Edition, gratuite) où la chaîne du § 2 tourne de bout en bout.
- Une démo présentable **à la fin de chaque étape** (A, B, C), pour que chaque étape puisse aller sur le CV.
- Le savoir-faire Salesforce visible : objets et champs sur mesure, Flow d'approbation, page Lightning de la fiche
  client, Apex avec tests, Agentforce ou action appelée depuis Salesforce, métadonnées dans Git (Salesforce CLI).
- Le même niveau d'exigence que le reste de la suite : tests automatisés sans clé d'API, chiffres mesurés, README
  avec captures et GIF, textes CV / LinkedIn / Malt.

**Non-objectifs**
- Envoyer de vrais emails ou de vraies relances.
- Des données réelles de clients.
- Une fonction payante de Salesforce, un package publié sur l'AppExchange, une organisation de production.
- Remplacer les applications Streamlit existantes : elles restent utilisables telles quelles.

**Anti-objectifs (échec même si ça marche)**
- Salesforce réduit à un simple écran d'affichage : un recruteur Salesforce n'y verrait aucun savoir-faire.
- Casser ou modifier le comportement des agents existants (leurs tests doivent rester verts).
- Une démo qui échoue devant un recruteur parce qu'un service gratuit dort (voir § 5).
- Un secret (clé Anthropic, identifiants Salesforce) dans le dépôt ou dans les métadonnées Salesforce.
- Un projet trop long qui n'aboutit jamais : s'arrêter proprement après l'étape B doit rester possible.

## 4. Contraintes et état actuel

- Les agents sont des **bibliothèques Python** avec une interface Streamlit, **sans API HTTP**. serveur-mcp-pme ne
  les importe pas directement : il lance un petit script par projet, chacun dans son propre environnement
  (`workers/`), et travaille dans un espace de démo (`espace_demo/`) remis à zéro, daté du 15/10/2026.
- La base SQLite d'agent-factures est **la seule source de vérité** sur les factures et les paiements. Les autres
  projets ne la modifient qu'après une validation humaine.
- Les relances portent une référence `[Réf. R-00042]` ; agent-emails sait déjà renvoyer les réponses vers
  agent-relances.
- Hébergement : Render gratuit, qui s'endort et met 30 à 60 s à se réveiller.
- Salesforce gratuit : Developer Edition. Une variante « Developer Edition avec Agentforce » existe ; **à vérifier
  au démarrage** (voir § 8).
- Michael ne connaît pas encore Salesforce : chaque étape doit s'accompagner d'explications simples, en français.

## 5. Approches envisagées

| Approche | Principe | Pour | Contre |
|---|---|---|---|
| 1. Les agents écrivent dans Salesforce | Les agents Python poussent leurs résultats par l'API | Rapide, réutilise tout | Salesforce passif, peu parlant pour un cabinet |
| 2. Salesforce pilote | Agentforce appelle les agents comme des actions | Très parlant pour un cabinet | Long avant la première démo ; appels qui échouent si Render dort |
| **3. Les deux sens, par étapes (choisie)** | A : les agents écrivent ; B : savoir-faire dans Salesforce ; C : Salesforce appelle les agents | Parle aux deux publics, démo à chaque étape, arrêt possible après B | Plus long au total |

**Choix de Michael : l'approche 3.**

## 6. La conception

### Deux dépôts

- **`agent-salesforce`** (Python, nouveau dépôt) : le **pont**. Il importe agent-emails, agent-factures et
  agent-relances **directement, dans un seul environnement Python** (tous trois utilisent `anthropic` 1.x) :
  un seul service à déployer sur Render à l'étape C. *Choix de conception, pas de Michael ; si une dépendance
  entre en conflit, repli sur le modèle `workers/` de serveur-mcp-pme.* Il lit les résultats des agents et les
  écrit dans Salesforce par l'API REST, puis lit dans Salesforce les décisions humaines et les reporte dans les
  agents.
- **Les métadonnées Salesforce** (objets, Flows, Apex, pages) vivent dans le même dépôt, dans un dossier
  `force-app/` au format Salesforce CLI (`sf project`). Un recruteur Salesforce doit pouvoir déployer
  l'organisation de démo à partir du dépôt.

### Qui possède quoi

- **Salesforce possède** : les comptes clients, les contacts, les prospects, les demandes client, et les
  **décisions humaines** prises dans Salesforce (relance approuvée ou refusée).
- **agent-factures reste la source de vérité** sur les montants, les factures et les paiements. `Facture__c` est
  une **copie en lecture seule** dans Salesforce ; on ne modifie jamais un montant dans Salesforce.
- Chaque fiche créée par le pont porte l'**identifiant de l'agent d'origine** (identifiant externe) : relancer le
  pont deux fois ne crée jamais de doublon (upsert).

### Données de démo et hébergement (choix de conception)

- Le pont travaille dans **son propre espace de démo**, sur le modèle de serveur-mcp-pme : une copie des bases et
  de la boîte d'Atelier Lumière, **à date fixe**, que l'on peut remettre à zéro. Les étapes A, B et C utilisent le
  même espace et le même code de remise à zéro, en local comme sur Render.
- **Salesforce garde les décisions humaines durablement** ; l'espace de démo, lui, peut être effacé (Render
  gratuit perd son disque au redémarrage). Au réveil, le pont reconstruit l'espace de démo, puis **réapplique
  les décisions lues dans Salesforce**. Les identifiants externes sont déterministes (tirés des numéros de
  facture, des références `R-` et des identifiants de message), donc ils restent les mêmes d'une reconstruction
  à l'autre.
- « Rejouer la matinée sans doublon » veut dire : remise à zéro de l'espace, passage du pont, et aucun doublon
  dans Salesforce grâce à l'upsert sur ces identifiants.
- Une commande « remettre la démo à zéro » efface aussi, dans Salesforce, les fiches créées par le pont (jamais
  les autres), pour qu'un recruteur puisse rejouer la démo depuis le début.

### Correspondance email → Salesforce (choix de conception)

| Ce qu'a décidé agent-emails | Dans Salesforce |
|---|---|
| Réclamation, rendez-vous, information d'un expéditeur connu (contact d'un compte) | Case sur le compte, réponse proposée en brouillon |
| Les mêmes catégories, expéditeur inconnu | Case sans compte, à rattacher par un humain |
| Demande de devis | Lead si l'expéditeur est inconnu ; sinon opportunité ou tâche sur le compte existant |
| Prospection (démarchage reçu) | **Rien** : ce n'est ni un client ni un prospect |
| Facture jointe | Rien au tri ; la facture n'arrive dans Salesforce qu'après validation dans agent-factures |
| Réponse à une relance (référence `R-`) | Ajoutée à la chronologie de la relance concernée |
| Statut `suspect` | Case marqué « à vérifier », sans réponse proposée |
| Statut `fraude` | Aucun Case ni Lead ; une tâche « email bloqué » pour un humain |

### Factures dans Salesforce (choix de conception)

`Facture__c` ne contient que les **factures émises aux clients** (`direction = emise`) : c'est ce qui intéresse un
CRM et les relances. Les factures reçues des fournisseurs restent dans agent-factures.

### Étape A — les agents écrivent dans Salesforce

- Le pont crée les comptes et contacts d'Atelier Lumière à partir des données de démo de la suite.
- Après un tri d'emails : création des Cases et des Leads, rattachés au bon compte quand l'expéditeur est connu.
- Factures validées → `Facture__c` ; relances préparées → `Relance__c` (statut « À valider »).
- Fraude : aucun Case ni Lead ; une fiche d'alerte simple ou une tâche « email bloqué » pour un humain.
- Démo de fin d'étape : un script rejoue la matinée d'Atelier Lumière et l'on voit les fiches apparaître.

### Étape B — le savoir-faire Salesforce

- Objets et champs sur mesure (`Facture__c`, `Relance__c`), listes et rapports simples (impayés par client,
  relances en attente).
- **Flow d'approbation** : aucune relance ne passe à « Validée » sans l'accord d'un humain. L'humain peut
  **corriger l'objet et le texte** dans Salesforce avant d'approuver. Trois décisions possibles, qui
  correspondent aux statuts existants d'agent-relances : **Approuver** (`validee`), **Reporter** (`reportee`),
  **Annuler** (`annulee`, avec une raison). *Choix de conception.*
- Le pont lit les décisions et les applique par `validate_reminder` d'agent-relances, qui **recontrôle tout**
  (montants, texte corrigé, facture payée entre-temps, email du client manquant). Si le contrôle refuse une
  relance approuvée, elle passe dans Salesforce au statut **« Bloquée par le contrôle »** avec la raison en clair,
  et revient à l'humain. Le code a toujours le dernier mot sur ce qui doit être exact, comme dans le reste de la
  suite.
- **Page Lightning de la fiche client** : chronologie emails / factures / relances / réponses.
- **Réponses des clients aux relances** : à l'étape B, elles sont **affichées** dans la chronologie de la
  relance ; la décision se prend dans Salesforce à l'étape C (voir plus bas).
- Un peu d'Apex là où un Flow ne suffit pas, avec des tests Apex (au moins 75 % de couverture, comme l'exige
  Salesforce pour un déploiement).
- Démo de fin d'étape : validation d'une relance dans Salesforce, retour visible dans agent-relances.

### Étape C — Salesforce appelle les agents

- Le pont expose une petite **API HTTP** (FastAPI) : « vérifier cette facture », « préparer la relance de ce
  client », « relire la réponse de ce client ».
- Dans Salesforce : un bouton sur la fiche client et, si l'organisation le permet, un **agent Agentforce** dont
  les actions appellent cette API (Apex invocable + identifiants nommés, sans secret en clair).
- **Réveil de Render** : les appels depuis Salesforce sont asynchrones (le résultat arrive sur la fiche quand il est
  prêt) et la page prévient « l'agent se réveille » ; une démo ne doit jamais dépendre d'une réponse en moins de
  quelques secondes.
- **Décider des réponses des clients dans Salesforce** (choix de Michael) : chaque réponse lue par
  agent-relances devient une fiche sur mesure (`Reponse_Client__c`) rattachée à la relance, avec l'intention lue
  (paiement promis, contestation, demande d'échéancier…) et l'action proposée par le code (report, suspension,
  échéancier). Un second circuit d'approbation permet à l'humain de **confirmer** ou **écarter** l'action. Le pont
  applique la décision par les fonctions existantes d'agent-relances (`confirm_reply`, `dismiss_reply`,
  `record_agreement`), qui recontrôlent tout ; un refus du contrôle revient dans Salesforce avec la raison, comme
  pour les relances. Une réponse jugée frauduleuse n'est jamais proposée à la confirmation.
- serveur-mcp-pme gagne des outils Salesforce en lecture (chercher un compte, lister ses impayés et ses demandes),
  pour que Claude Desktop puisse aussi interroger le CRM.

### Mesures à publier (comme le reste de la suite)

- Fiches créées sans erreur ni doublon sur la matinée de démo rejouée plusieurs fois.
- Temps d'une synchronisation complète et nombre d'appels à l'API Salesforce.
- Coût par passage (les agents existants ont déjà leurs coûts mesurés).
- Couverture des tests Apex et nombre de tests Python.

### Livrables pour les recruteurs

- README avec captures de vrais écrans Salesforce et GIF de la chaîne complète.
- Lien vers la suite et vers serveur-mcp-pme dans les deux sens.
- Textes CV, LinkedIn et Malt (même format que `Textes_Serveur_MCP.md`).
- Conseil, hors code : préparer en parallèle une certification (*Salesforce AI Associate* pour aller vite,
  *Administrator* pour la plus demandée). Le projet sert d'entraînement.

## 7. Décisions de Michael

- Cible : les deux publics (cabinets Salesforce et postes IA / chef de produit).
- Scénario : la chaîne complète (email, facture, relance validée par un humain).
- Approche : les deux sens, par étapes A, B, C.
- Réponses des clients aux relances : décidées dans Salesforce, à l'étape C.

## 8. Laissé à la personne qui construit

- Le nom définitif du dépôt et du projet.
- Le choix exact entre Developer Edition et Developer Edition avec Agentforce, après vérification de ce qui est
  gratuit au moment du démarrage ; sans Agentforce, l'étape C se fait avec un bouton et une action Apex.
- La bibliothèque Python pour l'API Salesforce et la méthode d'authentification (avec une application connectée,
  sans secret dans le dépôt).
- Le détail des champs de `Facture__c` et `Relance__c`, à partir des modèles existants des agents.
- La forme exacte de l'alerte de fraude dans Salesforce.
