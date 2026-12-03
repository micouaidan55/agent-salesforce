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

    // Filet de sécurité : si le travail s'arrête sans réussir (limite dépassée, erreur non prévue),
    // une demande restée « En attente » passe en « Erreur ». Un travail réussi n'y touche pas :
    // le pont écrit lui-même la suite.
    public class Cloture implements Finalizer {
        private final Id demandeId;

        public Cloture(Id demandeId) {
            this.demandeId = demandeId;
        }

        public void execute(FinalizerContext contexte) {
            if (contexte.getResult() == ParentJobResult.SUCCESS) {
                return;
            }
            List<Demande_Agent__c> encore = [SELECT Id FROM Demande_Agent__c
                                             WHERE Id = :demandeId AND Statut__c = 'En attente'];
            if (encore.isEmpty()) {
                return;
            }
            Exception cause = contexte.getException();
            String detail = cause == null ? '' : ' (' + cause.getMessage() + ')';
            update new Demande_Agent__c(Id = demandeId, Statut__c = 'Erreur',
                Message__c = (ECHEC + detail).left(MESSAGE_MAX));
        }
    }

    public void execute(QueueableContext contexte) {
        System.attachFinalizer(new Cloture(demandeId));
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
        } catch (Exception e) {
            // Toute autre panne : la demande ne reste pas « En attente » pour toujours.
            clore(ECHEC + ' (' + e.getMessage() + ')');
        }
    }

    // Comme le Finalizer : seule une demande encore « En attente » est close. Après un délai dépassé, le pont
    // a pu recevoir la demande et déjà écrire « En cours » ou « Terminée » : on n'écrase jamais sa suite.
    private void clore(String message) {
        List<Demande_Agent__c> encore = [SELECT Id FROM Demande_Agent__c
                                         WHERE Id = :demandeId AND Statut__c = 'En attente' FOR UPDATE];
        if (encore.isEmpty()) {
            return;
        }
        update new Demande_Agent__c(Id = demandeId, Statut__c = 'Erreur', Message__c = message.left(MESSAGE_MAX));
    }
}
