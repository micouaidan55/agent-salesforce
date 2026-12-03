// Appelle le pont pour une demande. Le pont répond 202 tout de suite et écrit lui-même la suite
// (« En cours », puis « Terminée » ou « Erreur »). Tout autre résultat clôt la demande en « Erreur » :
// aucune demande ne reste « En attente » pour toujours.
public with sharing class AgentPontAppel implements Queueable, Database.AllowsCallouts {

    public static final String ECHEC =
        'L\'agent n\'a pas répondu (le service se réveille peut-être) : réessayez dans une minute.';
    public static final String COMPTE_INCONNU =
        'Ce compte n\'a pas été créé par le pont : aucun agent ne le connaît.';
    // Le maximum autorisé par Apex : Render peut mettre 30 à 60 s à se réveiller.
    public static final Integer DELAI_MS = 120000;
    private static final Integer MESSAGE_MAX = 32000;

    private final Id demandeId;

    public AgentPontAppel(Id demandeId) {
        this.demandeId = demandeId;
    }

    public void execute(QueueableContext contexte) {
        List<Demande_Agent__c> trouvees = [SELECT Id, Action__c, Compte__c, Compte__r.Id_Agent__c
                                           FROM Demande_Agent__c WHERE Id = :demandeId];
        if (trouvees.isEmpty()) {
            return; // demande supprimée entre-temps
        }
        Demande_Agent__c demande = trouvees[0];
        String compte = null;
        if (demande.Compte__c != null) {
            compte = demande.Compte__r.Id_Agent__c;
            if (String.isBlank(compte)) {
                clore(COMPTE_INCONNU);
                return;
            }
        }

        Map<String, Object> corps = new Map<String, Object>{
            'demande_id' => String.valueOf(demande.Id),
            'action' => demande.Action__c,
            'compte' => compte
        };
        HttpRequest requete = new HttpRequest();
        requete.setEndpoint('callout:Pont_Agents/taches');
        requete.setMethod('POST');
        requete.setHeader('Content-Type', 'application/json');
        requete.setTimeout(DELAI_MS);
        requete.setBody(JSON.serialize(corps));
        try {
            HttpResponse reponse = new Http().send(requete);
            if (reponse.getStatusCode() != 202) {
                clore(ECHEC + ' (code ' + reponse.getStatusCode() + ')');
            }
        } catch (CalloutException e) {
            clore(ECHEC + ' (' + e.getMessage() + ')');
        }
    }

    private void clore(String message) {
        update new Demande_Agent__c(Id = demandeId, Statut__c = 'Erreur', Message__c = message.left(MESSAGE_MAX));
    }
}
