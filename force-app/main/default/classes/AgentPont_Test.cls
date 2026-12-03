@IsTest
private class AgentPont_Test {

    private static final String ECHEC =
        'L\'agent n\'a pas répondu (le service se réveille peut-être) : réessayez dans une minute.';

    // Faux pont : rend le code voulu, ou lève une CalloutException, et retient ce qu'il a reçu.
    private class FauxPont implements HttpCalloutMock {
        Integer code;
        Boolean leve = false;
        HttpRequest recue;
        List<String> corps = new List<String>();
        Integer appels = 0;

        FauxPont(Integer code) {
            this.code = code;
        }

        public HttpResponse respond(HttpRequest requete) {
            appels++;
            recue = requete;
            corps.add(requete.getBody());
            if (leve) {
                throw new CalloutException('Read timed out');
            }
            HttpResponse reponse = new HttpResponse();
            reponse.setStatusCode(code);
            reponse.setBody(code == 202 ? '{"acceptee": true}' : '{"detail": "panne"}');
            return reponse;
        }
    }

    private static Account compte(String idAgent) {
        Account a = new Account(Name = 'Hôtel des Canuts', Id_Agent__c = idAgent);
        insert a;
        return a;
    }

    private static Demande_Agent__c relire(Id demandeId) {
        return [SELECT Id, Compte__c, Action__c, Statut__c, Message__c
                FROM Demande_Agent__c WHERE Id = :demandeId];
    }

    private static AgentPont.Requete requete(Id compteId, String action) {
        AgentPont.Requete r = new AgentPont.Requete();
        r.compteId = compteId;
        r.action = action;
        return r;
    }

    @IsTest
    static void demander_cree_une_demande_en_attente() {
        Account a = compte('client:hotel des canuts');
        FauxPont pont = new FauxPont(202);
        Test.setMock(HttpCalloutMock.class, pont);

        Test.startTest();
        List<AgentPont.Resultat> resultats = AgentPont.demander(new List<AgentPont.Requete>{
            requete(a.Id, 'verifier_factures'), requete(null, 'synchroniser')
        });
        System.assertEquals(2, Limits.getQueueableJobs(), 'Un travail asynchrone par demande');
        Demande_Agent__c avant = relire(resultats[0].demandeId);
        System.assertEquals('En attente', avant.Statut__c);
        System.assertEquals('L\'agent se réveille (jusqu\'à une minute), puis travaille.', avant.Message__c);
        System.assertEquals(a.Id, avant.Compte__c);
        System.assertEquals('verifier_factures', avant.Action__c);
        Test.stopTest();

        System.assertEquals(2, resultats.size());
        System.assertEquals(avant.Message__c, resultats[0].message);
        System.assertNotEquals(null, resultats[1].demandeId);
        System.assertEquals(2, pont.appels);
        // La synchronisation part sans client : compte vaut null dans le JSON.
        Map<String, Object> corps;
        for (String texte : pont.corps) {
            Map<String, Object> lu = (Map<String, Object>) JSON.deserializeUntyped(texte);
            if (lu.get('action') == 'synchroniser') {
                corps = lu;
            }
        }
        System.assertNotEquals(null, corps, 'La synchronisation a été envoyée');
        System.assert(corps.containsKey('compte'), 'La clé compte est toujours envoyée');
        System.assertEquals(null, corps.get('compte'));
        System.assertEquals(String.valueOf(resultats[1].demandeId), corps.get('demande_id'));
    }

    @IsTest
    static void appel_202_laisse_la_demande_au_pont() {
        Account a = compte('client:hotel des canuts');
        FauxPont pont = new FauxPont(202);
        Test.setMock(HttpCalloutMock.class, pont);

        Test.startTest();
        Id demandeId = AgentPont.lancer(a.Id, 'preparer_relance');
        Test.stopTest();

        System.assertEquals(1, pont.appels);
        System.assertEquals('POST', pont.recue.getMethod());
        System.assertEquals('callout:Pont_Agents/taches', pont.recue.getEndpoint());
        System.assertEquals('application/json', pont.recue.getHeader('Content-Type'));
        Map<String, Object> corps = (Map<String, Object>) JSON.deserializeUntyped(pont.recue.getBody());
        System.assertEquals(String.valueOf(demandeId), corps.get('demande_id'));
        System.assertEquals('preparer_relance', corps.get('action'));
        System.assertEquals('client:hotel des canuts', corps.get('compte'));
        Demande_Agent__c apres = relire(demandeId);
        System.assertEquals('En attente', apres.Statut__c, 'Le pont écrit lui-même la suite');
    }

    @IsTest
    static void appel_500_passe_en_erreur() {
        Account a = compte('client:hotel des canuts');
        Test.setMock(HttpCalloutMock.class, new FauxPont(500));

        Test.startTest();
        Id demandeId = AgentPont.lancer(a.Id, 'lire_reponses');
        Test.stopTest();

        Demande_Agent__c apres = relire(demandeId);
        System.assertEquals('Erreur', apres.Statut__c);
        System.assertEquals(ECHEC + ' (code 500)', apres.Message__c);
    }

    @IsTest
    static void exception_passe_en_erreur() {
        Account a = compte('client:hotel des canuts');
        FauxPont pont = new FauxPont(202);
        pont.leve = true;
        Test.setMock(HttpCalloutMock.class, pont);

        Test.startTest();
        Id demandeId = AgentPont.lancer(a.Id, 'appliquer_decisions');
        Test.stopTest();

        Demande_Agent__c apres = relire(demandeId);
        System.assertEquals('Erreur', apres.Statut__c);
        System.assertEquals(ECHEC + ' (Read timed out)', apres.Message__c);
    }

    // Le pont a reçu la demande et l'a déjà terminée, mais sa réponse arrive après le délai.
    private class PontLentMaisFini implements HttpCalloutMock {
        public HttpResponse respond(HttpRequest requete) {
            Map<String, Object> corps = (Map<String, Object>) JSON.deserializeUntyped(requete.getBody());
            update new Demande_Agent__c(Id = (Id) corps.get('demande_id'), Statut__c = 'Terminée',
                Message__c = 'Fait par le pont.');
            throw new CalloutException('Read timed out');
        }
    }

    @IsTest
    static void delai_depasse_n_ecrase_pas_une_demande_terminee() {
        Account a = compte('client:hotel des canuts');
        Test.setMock(HttpCalloutMock.class, new PontLentMaisFini());

        Test.startTest();
        Id demandeId = AgentPont.lancer(a.Id, 'preparer_relance');
        Test.stopTest();

        Demande_Agent__c apres = relire(demandeId);
        System.assertEquals('Terminée', apres.Statut__c, 'La suite écrite par le pont est gardée');
        System.assertEquals('Fait par le pont.', apres.Message__c);
    }

    @IsTest
    static void compte_sans_id_agent_erreur_sans_appel() {
        Account a = compte(null);
        FauxPont pont = new FauxPont(202);
        Test.setMock(HttpCalloutMock.class, pont);

        Test.startTest();
        Id demandeId = AgentPont.lancer(a.Id, 'verifier_factures');
        Test.stopTest();

        System.assertEquals(0, pont.appels, 'Aucun appel pour un compte inconnu du pont');
        Demande_Agent__c apres = relire(demandeId);
        System.assertEquals('Erreur', apres.Statut__c);
        System.assertEquals('Ce compte n\'a pas été créé par le pont : aucun agent ne le connaît.', apres.Message__c);
    }

    @IsTest
    static void action_inconnue_refusee() {
        Account a = compte('client:hotel des canuts');
        FauxPont pont = new FauxPont(202);
        Test.setMock(HttpCalloutMock.class, pont);

        Test.startTest();
        String erreur;
        try {
            AgentPont.lancer(a.Id, 'tout_effacer');
        } catch (AuraHandledException e) {
            erreur = e.getMessage();
        }
        String sansClient;
        try {
            AgentPont.lancer(null, 'verifier_factures');
        } catch (AuraHandledException e) {
            sansClient = e.getMessage();
        }
        List<AgentPont.Resultat> resultats = AgentPont.demander(new List<AgentPont.Requete>{
            requete(a.Id, 'tout_effacer'), requete(a.Id, null), requete(null, 'lire_reponses')
        });
        Test.stopTest();

        System.assertEquals('Action inconnue.', erreur);
        System.assertEquals('Cette action demande un client.', sansClient);
        System.assertEquals(3, resultats.size());
        System.assertEquals(null, resultats[0].demandeId);
        System.assertEquals('Action inconnue.', resultats[0].message);
        System.assertEquals('Action inconnue.', resultats[1].message);
        System.assertEquals(null, resultats[2].demandeId);
        System.assertEquals('Cette action demande un client.', resultats[2].message);
        System.assertEquals(0, [SELECT COUNT() FROM Demande_Agent__c], 'Aucune demande créée');
        System.assertEquals(0, pont.appels);
    }

    @IsTest
    static void dernieres_rend_cinq_au_plus() {
        Account a = compte('client:hotel des canuts');
        Account autre = new Account(Name = 'Autre client', Id_Agent__c = 'client:autre');
        insert autre;
        List<Demande_Agent__c> demandes = new List<Demande_Agent__c>();
        for (Integer i = 0; i < 7; i++) {
            demandes.add(new Demande_Agent__c(Compte__c = a.Id, Action__c = 'verifier_factures',
                Statut__c = 'Terminée'));
        }
        demandes.add(new Demande_Agent__c(Compte__c = autre.Id, Action__c = 'lire_reponses'));
        insert demandes;

        List<Demande_Agent__c> liste = AgentPont.dernieres(a.Id);

        System.assertEquals(5, liste.size());
        for (Integer i = 0; i < liste.size(); i++) {
            System.assertEquals(a.Id, liste[i].Compte__c);
            if (i > 0) {
                System.assert(liste[i - 1].Name > liste[i].Name, 'Les plus récentes d\'abord');
            }
        }
        System.assertEquals(demandes[6].Id, liste[0].Id);
        System.assertEquals(0, AgentPont.dernieres(null).size(), 'Sans client, rien');
    }

    @IsTest
    static void trop_de_demandes_a_la_fois() {
        Account a = compte('client:hotel des canuts');
        Test.setMock(HttpCalloutMock.class, new FauxPont(202));
        List<AgentPont.Requete> requetes = new List<AgentPont.Requete>();
        for (Integer i = 0; i < Limits.getLimitQueueableJobs() + 1; i++) {
            requetes.add(requete(a.Id, 'verifier_factures'));
        }

        Test.startTest();
        List<AgentPont.Resultat> resultats = AgentPont.demander(requetes);
        Test.stopTest();

        AgentPont.Resultat dernier = resultats[resultats.size() - 1];
        System.assertEquals('Trop de demandes à la fois : réessayez dans une minute.', dernier.message);
        System.assertEquals('Erreur', relire(dernier.demandeId).Statut__c);
    }

    @IsTest
    static void exception_inattendue_passe_en_erreur() {
        Account a = compte('client:hotel des canuts');
        Test.setMock(HttpCalloutMock.class, new MockPanne());

        Test.startTest();
        Id demandeId = AgentPont.lancer(a.Id, 'verifier_factures');
        Test.stopTest();

        Demande_Agent__c apres = relire(demandeId);
        System.assertEquals('Erreur', apres.Statut__c);
        System.assertEquals(ECHEC + ' (panne imprévue)', apres.Message__c);
    }

    private class MockPanne implements HttpCalloutMock {
        public HttpResponse respond(HttpRequest requete) {
            throw new MathException('panne imprévue');
        }
    }

    private class FauxContexte implements FinalizerContext {
        ParentJobResult resultat;
        Exception cause;
        FauxContexte(ParentJobResult resultat, Exception cause) {
            this.resultat = resultat;
            this.cause = cause;
        }
        public Id getAsyncApexJobId() { return null; }
        public String getRequestId() { return 'test'; }
        public ParentJobResult getResult() { return resultat; }
        public Exception getException() { return cause; }
    }

    @IsTest
    static void finalizer_clot_la_demande_restee_en_attente() {
        Account a = compte('client:hotel des canuts');
        Demande_Agent__c d = new Demande_Agent__c(Compte__c = a.Id, Action__c = 'verifier_factures',
            Statut__c = 'En attente', Message__c = AgentPont.REVEIL);
        insert d;
        Demande_Agent__c deja = new Demande_Agent__c(Compte__c = a.Id, Action__c = 'verifier_factures',
            Statut__c = 'En cours', Message__c = 'x');
        insert deja;

        // Réussi : on ne touche à rien (le pont écrit la suite).
        new AgentPontAppel.Cloture(d.Id).execute(new FauxContexte(ParentJobResult.SUCCESS, null));
        System.assertEquals('En attente', relire(d.Id).Statut__c);

        // Une demande déjà reprise par le pont reste intacte.
        new AgentPontAppel.Cloture(deja.Id).execute(
            new FauxContexte(ParentJobResult.UNHANDLED_EXCEPTION, new MathException('x')));
        System.assertEquals('En cours', relire(deja.Id).Statut__c);

        // Échec : la demande en attente passe en erreur, avec la cause.
        new AgentPontAppel.Cloture(d.Id).execute(
            new FauxContexte(ParentJobResult.UNHANDLED_EXCEPTION, new MathException('limite')));
        Demande_Agent__c apres = relire(d.Id);
        System.assertEquals('Erreur', apres.Statut__c);
        System.assertEquals(ECHEC + ' (limite)', apres.Message__c);
    }

    @IsTest
    static void compte_qui_nest_pas_un_compte_refuse() {
        Account a = compte('client:hotel des canuts');
        Contact c = new Contact(LastName = 'Durand', AccountId = a.Id);
        insert c;
        Test.setMock(HttpCalloutMock.class, new FauxPont(202));

        Test.startTest();
        List<AgentPont.Resultat> resultats = AgentPont.demander(new List<AgentPont.Requete>{
            requete(c.Id, 'verifier_factures'), requete(a.Id, 'verifier_factures')});
        Test.stopTest();

        System.assertEquals('Ce client est introuvable.', resultats[0].message);
        System.assertEquals(null, resultats[0].demandeId);
        System.assertNotEquals(null, resultats[1].demandeId, 'Le reste du lot passe');
        System.assertEquals(1, [SELECT COUNT() FROM Demande_Agent__c]);
        try {
            AgentPont.lancer(c.Id, 'appliquer_decisions');
            System.assert(false, 'Un contact n\'est pas un client');
        } catch (AuraHandledException e) {
            System.assertEquals('Ce client est introuvable.', e.getMessage());
        }
    }
}
