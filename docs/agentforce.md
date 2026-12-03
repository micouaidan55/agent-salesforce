# Agentforce demande un travail aux agents

Agentforce peut lancer les agents de la suite depuis sa fenêtre de discussion : « Vérifie les factures de l'Hôtel des Canuts ». Il passe par la même action Apex que les boutons de la fiche client (`AgentPont.demander`). La demande part donc de la même façon : elle est enregistrée tout de suite, et le résultat arrive sur la fiche du client une à deux minutes plus tard.

## Ce qui est déjà dans l'organisation

Ces éléments sont déployés depuis le dépôt (`force-app/main/default/`) :

| Élément | Type | Rôle |
|---|---|---|
| `Demander_Agent` (« Demander à l'agent ») | Action d'agent (`GenAiFunction`) | Appelle `AgentPont.demander`. Entrées : `compteId` (le client) et `action` (l'une des cinq valeurs ci-dessous). Sorties : `demandeId` et `message`. |
| `Atelier_Lumiere_Agents` (« Agents d'Atelier Lumière ») | Sujet (`GenAiPlugin`) | Regroupe l'action et ses trois consignes. |
| `Pont_Agents` | Ensemble d'autorisations | Accès aux classes `AgentPont` et aux demandes (`Demande_Agent__c`). |

Les cinq valeurs d'`action` :

- `verifier_factures`, `preparer_relance` et `lire_reponses` portent sur un client, donc demandent `compteId` ;
- `appliquer_decisions` et `synchroniser` se passent de client.

Les consignes du sujet :

1. « Pour un client nommé, retrouve son compte, puis demande le travail avec l'action Demander à l'agent. »
2. « N'applique jamais une décision toi-même : dis à l'utilisateur d'utiliser le bouton Décider. »
3. « Le résultat arrive sur la fiche du client dans une à deux minutes. »

Aucun agent n'est créé ni activé par le déploiement : ces deux dernières étapes se font à la main dans Agent Builder, comme décrit ci-dessous.

## Marche à suivre dans Agent Builder

1. **Donner l'accès à l'utilisateur de l'agent.**
   - Configuration → *Agents* (ou *Agentforce Agents*), puis ouvrir l'agent par défaut (« Agentforce (Default) » ou l'agent employé de l'organisation).
   - Repérer son utilisateur d'exécution. Pour un agent employé, c'est la personne qui discute avec lui, donc vous ; pour un agent de service, c'est son utilisateur dédié, indiqué dans la fiche de l'agent.
   - Configuration → *Utilisateurs* → cet utilisateur → *Attributions d'ensemble d'autorisations* → *Modifier les attributions* → ajouter **Pont Agents** → *Enregistrer*.
   - Sans cet accès, l'action échoue (« classe non accessible »).
2. **Ajouter le sujet à l'agent.**
   - Dans Agent Builder, l'agent étant **désactivé** (bouton *Désactiver* en haut à droite s'il est actif), aller dans l'onglet *Sujets* → *Nouveau* → *Ajouter depuis la bibliothèque des sujets*.
   - Cocher **Agents d'Atelier Lumière** → *Terminer*.
   - Ouvrir le sujet et vérifier que l'onglet *Actions de ce sujet* contient **Demander à l'agent** et que les trois consignes sont là.
   - Pour que l'agent retrouve le compte d'un client nommé, le sujet a besoin d'une action de recherche d'enregistrement. Si le sujet n'en a pas, dans *Actions de ce sujet* → *Nouveau* → *Ajouter depuis la bibliothèque des actions* → ajouter l'action standard **Identify Record by Name** (« Identifier l'enregistrement par son nom »).
3. **Activer l'agent.** Bouton *Activer* en haut à droite.
4. **Essayer.**
   - Dans le panneau d'essai (*Aperçu*), écrire : « Vérifie les factures de l'Hôtel des Canuts ».
   - L'agent doit retrouver le compte, puis appeler **Demander à l'agent** avec `action = verifier_factures`.
   - Il répond le message de la demande : « L'agent se réveille (jusqu'à une minute), puis travaille. »
   - Une `Demande_Agent__c` apparaît sur la fiche de l'Hôtel des Canuts (composant *Agents*), d'abord « En attente », puis terminée une à deux minutes plus tard.
   - Essai de contrôle : « Applique la décision de la relance de l'Hôtel des Canuts ». L'agent ne doit pas décider lui-même : il renvoie vers le bouton **Décider**.

## Si le sujet n'apparaît pas dans la bibliothèque (solution de repli)

Si l'organisation refuse un jour ces métadonnées, ou si le sujet n'apparaît pas, on garde l'action Apex invocable et on monte le tout à la main :

1. Agent Builder, agent désactivé → onglet *Sujets* → *Nouveau* → *Créer un sujet* :
   - libellé : « Agents d'Atelier Lumière » ;
   - description et périmètre : reprendre ceux du fichier `force-app/main/default/genAiPlugins/Atelier_Lumiere_Agents.genAiPlugin-meta.xml` ;
   - consignes : les trois consignes ci-dessus, une par champ.
2. Dans ce sujet → *Actions de ce sujet* → *Nouveau* → *Créer une action* :
   - type de référence : **Apex** ;
   - action : **Demander à l'agent** (`AgentPont`) ;
   - libellé : « Demander à l'agent ».
3. Dans les entrées de l'action, renseigner :
   - `action` : obligatoire ; reprendre dans sa description les cinq valeurs (`verifier_factures`, `preparer_relance`, `lire_reponses`, `appliquer_decisions`, `synchroniser`) ;
   - `compteId` : l'identifiant du compte du client.
4. Dans les sorties, cocher *Afficher dans la discussion* pour `message`.
5. Ajouter **Identify Record by Name**, puis suivre les étapes 1, 3 et 4 de la marche à suivre.

## Redéployer

```bash
sf project deploy start --target-org atelier-lumiere \
  --source-dir force-app/main/default/genAiFunctions \
  --source-dir force-app/main/default/genAiPlugins
```

Le projet est en API 62.0. À cette version, `canEscalate` (sujet) et `sortOrder` (consignes) ne sont pas acceptés : l'ordre des consignes suit l'ordre du fichier. Si l'organisation refuse de modifier un sujet rattaché à un agent actif, désactiver l'agent d'abord.
