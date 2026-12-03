// Salesforce demande un travail aux agents de la suite, par le pont hébergé sur Render.
// La demande est enregistrée tout de suite (« En attente »), puis un Queueable appelle le pont :
// l'utilisateur, ou Agentforce, n'attend jamais le réveil du service.
public with sharing class AgentPont {

    public static final String REVEIL = 'L\'agent se réveille (jusqu\'à une minute), puis travaille.';
    public static final String INCONNUE = 'Action inconnue.';
    public static final String SANS_CLIENT = 'Cette action demande un client.';
    public static final String INTROUVABLE = 'Ce client est introuvable.';
    public static final String TROP = 'Trop de demandes à la fois : réessayez dans une minute.';

    // Les cinq actions que le pont connaît ; les trois premières portent sur un client.
    public static final Set<String> ACTIONS = new Set<String>{
        'verifier_factures', 'preparer_relance', 'lire_reponses', 'appliquer_decisions', 'synchroniser'
    };
    public static final Set<String> AVEC_CLIENT = new Set<String>{
        'verifier_factures', 'preparer_relance', 'lire_reponses'
    };

    public class Requete {
        @InvocableVariable(label='Client' description='Le compte concerné (obligatoire pour vérifier les factures, préparer la relance et lire les réponses)' required=false)
        public Id compteId;
        @InvocableVariable(label='Action' description='verifier_factures, preparer_relance, lire_reponses, appliquer_decisions ou synchroniser' required=true)
        public String action;
    }

    public class Resultat {
        @InvocableVariable(label='Demande' description='La demande créée (vide si elle a été refusée)')
        public Id demandeId;
        @InvocableVariable(label='Message' description='Ce qui se passe maintenant')
        public String message;

        Resultat(Id demandeId, String message) {
            this.demandeId = demandeId;
            this.message = message;
        }
    }

    // null si la requête est acceptable, sinon la raison du refus.
    private static String refus(Id compteId, String action) {
        if (action == null || !ACTIONS.contains(action)) {
            return INCONNUE;
        }
        if (compteId == null && AVEC_CLIENT.contains(action)) {
            return SANS_CLIENT;
        }
        // Un identifiant d'un autre objet ferait échouer tout le lot à l'insertion.
        if (compteId != null && compteId.getSObjectType() != Account.SObjectType) {
            return INTROUVABLE;
        }
        return null;
    }

    @InvocableMethod(label='Demander à l\'agent' description='Demande un travail aux agents de la suite (asynchrone)')
    public static List<Resultat> demander(List<Requete> requetes) {
        List<Resultat> resultats = new List<Resultat>();
        List<Demande_Agent__c> demandes = new List<Demande_Agent__c>();
        List<Integer> places = new List<Integer>();
        for (Requete r : requetes) {
            String raison = refus(r.compteId, r.action);
            if (raison != null) {
                resultats.add(new Resultat(null, raison));
                continue;
            }
            demandes.add(new Demande_Agent__c(Compte__c = r.compteId, Action__c = r.action,
                Statut__c = 'En attente', Message__c = REVEIL));
            places.add(resultats.size());
            resultats.add(null);
        }
        if (demandes.isEmpty()) {
            return resultats;
        }
        insert as user demandes;

        List<Demande_Agent__c> enTrop = new List<Demande_Agent__c>();
        for (Integer i = 0; i < demandes.size(); i++) {
            Demande_Agent__c d = demandes[i];
            if (Limits.getQueueableJobs() < Limits.getLimitQueueableJobs()) {
                System.enqueueJob(new AgentPontAppel(d.Id));
                resultats[places[i]] = new Resultat(d.Id, REVEIL);
            } else {
                // Au-delà de la limite d'Apex, la demande est close tout de suite : jamais « En attente » pour toujours.
                enTrop.add(new Demande_Agent__c(Id = d.Id, Statut__c = 'Erreur', Message__c = TROP));
                resultats[places[i]] = new Resultat(d.Id, TROP);
            }
        }
        if (!enTrop.isEmpty()) {
            update as user enTrop;
        }
        return resultats;
    }

    // Pour le composant de la fiche client.
    @AuraEnabled
    public static Id lancer(Id compteId, String action) {
        String raison = refus(compteId, action);
        if (raison != null) {
            AuraHandledException e = new AuraHandledException(raison);
            e.setMessage(raison);
            throw e;
        }
        Requete r = new Requete();
        r.compteId = compteId;
        r.action = action;
        Resultat resultat = demander(new List<Requete>{ r })[0];
        if (resultat.message == TROP) {
            AuraHandledException e = new AuraHandledException(TROP);
            e.setMessage(TROP);
            throw e;
        }
        return resultat.demandeId;
    }

    // Les 5 dernières demandes du client, les plus récentes d'abord.
    @AuraEnabled(cacheable=true)
    public static List<Demande_Agent__c> dernieres(Id compteId) {
        if (compteId == null) {
            return new List<Demande_Agent__c>();
        }
        return [SELECT Id, Name, Compte__c, Action__c, Statut__c, Message__c, Cout_USD__c, Duree_S__c, CreatedDate
                FROM Demande_Agent__c WHERE Compte__c = :compteId WITH USER_MODE
                ORDER BY CreatedDate DESC, Name DESC LIMIT 5];
    }
}
