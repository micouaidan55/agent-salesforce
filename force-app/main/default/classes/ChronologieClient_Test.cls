@IsTest
private class ChronologieClient_Test {

    private static Account compte(String nom) {
        Account a = new Account(Name = nom);
        insert a;
        return a;
    }

    @IsTest
    static void cinqEvenementsDansLOrdreDecroissant() {
        Account a = compte('Client chronologie');
        Datetime maintenant = Datetime.now();
        Case c = new Case(AccountId = a.Id, Subject = 'Question de prix', Date_Reception__c = maintenant.addDays(-8));
        insert c;
        Opportunity o = new Opportunity(AccountId = a.Id, Name = 'Devis lustre', StageName = 'Prospecting',
            CloseDate = Date.today().addDays(30), Date_Reception__c = maintenant.addDays(-6));
        insert o;
        Facture__c f = new Facture__c(Compte__c = a.Id, Name = 'F-TEST-1', Montant_HT__c = 100, TVA__c = 20,
            Montant_TTC__c = 120, Date_Emission__c = Date.today().addDays(-10), Echeance__c = Date.today().addDays(-2));
        insert f;
        Relance__c r = new Relance__c(Compte__c = a.Id, Name = 'R-TEST-1', Statut__c = 'À valider',
            Montant_Total__c = 120, Date_Preparation__c = Date.today().addDays(-3));
        insert r;
        Reponse_Client__c reponse = new Reponse_Client__c(Compte__c = a.Id, Relance__c = r.Id,
            Name = 'Re: relance, je paie lundi', Intention__c = 'Date de paiement promise',
            Statut__c = 'À décider', Date_Reception__c = maintenant.addDays(-1));
        insert reponse;
        // Une ancienne tâche « Réponse du client » n'est plus lue comme une réponse.
        insert new List<Task>{
            new Task(WhatId = r.Id, Subject = 'Réponse du client : je paie lundi', Status = 'Not Started'),
            new Task(WhatId = r.Id, Subject = 'Appeler le fournisseur', Status = 'Not Started')
        };

        List<ChronologieClient.Evenement> liste = ChronologieClient.pour(a.Id);

        System.assertEquals(5, liste.size(), 'Case, opportunité, facture, relance et réponse (les tâches ne comptent pas)');
        for (Integer i = 1; i < liste.size(); i++) {
            System.assert(liste[i - 1].quand >= liste[i].quand, 'Du plus récent au plus ancien');
        }
        Set<String> genres = new Set<String>();
        for (ChronologieClient.Evenement e : liste) {
            genres.add(e.genre);
        }
        System.assertEquals(new Set<String>{ 'Email', 'Facture', 'Relance', 'Réponse' }, genres);
        System.assertEquals('Réponse', liste[0].genre);
        System.assertEquals(reponse.Id, liste[0].ficheId);
        System.assertEquals('Re: relance, je paie lundi', liste[0].titre);
        System.assertEquals('Date de paiement promise — À décider', liste[0].detail);
        System.assertEquals('Facture', liste[4].genre);
        System.assert(liste[4].detail.contains('120'), 'Le montant TTC est affiché');
        System.assert(liste[4].detail.contains('En retard'), 'Le statut de paiement est affiché');
        System.assertEquals(f.Id, liste[4].ficheId);
        System.assertEquals('Relance', liste[1].genre);
        System.assert(liste[1].detail.contains('À valider'));
    }

    @IsTest
    static void compteSansRienDonneUneListeVide() {
        Account a = compte('Client vide');
        System.assertEquals(0, ChronologieClient.pour(a.Id).size());
    }

    @IsTest
    static void caseSansDateDeReceptionPrendCreatedDate() {
        Account a = compte('Client sans date');
        Case c = new Case(AccountId = a.Id, Subject = 'Sans date');
        insert c;
        Datetime creation = [SELECT CreatedDate FROM Case WHERE Id = :c.Id].CreatedDate;
        List<ChronologieClient.Evenement> liste = ChronologieClient.pour(a.Id);
        System.assertEquals(1, liste.size());
        System.assertEquals(creation, liste[0].quand);
        System.assertEquals('Email', liste[0].genre);
    }

    @IsTest
    static void maximumDeDeuxCentsEvenements() {
        Account a = compte('Client volumineux');
        List<Case> cases = new List<Case>();
        for (Integer i = 0; i < 205; i++) {
            cases.add(new Case(AccountId = a.Id, Subject = 'Case ' + i));
        }
        insert cases;
        System.assertEquals(200, ChronologieClient.pour(a.Id).size());
    }

    @IsTest
    static void utilisateurRestreintVoitLaChronologieSansLesFactures() {
        Profile profil = [SELECT Id FROM Profile WHERE Name IN ('Standard User', 'Utilisateur standard') LIMIT 1];
        Account a = compte('Client restreint');
        insert new Facture__c(Compte__c = a.Id, Name = 'F-TEST-R', Montant_HT__c = 100, TVA__c = 20,
            Montant_TTC__c = 120, Date_Emission__c = Date.today(), Echeance__c = Date.today().addDays(10));
        User u = new User(Alias = 'restr', Email = 'restreint@exemple.test', LastName = 'Restreint',
            Username = 'restreint' + System.currentTimeMillis() + '@exemple.test', ProfileId = profil.Id,
            TimeZoneSidKey = 'Europe/Paris', LocaleSidKey = 'fr_FR', EmailEncodingKey = 'UTF-8',
            LanguageLocaleKey = 'fr');
        // Droit de lire les dates de réception, mais aucun droit sur Facture__c.
        System.runAs(new User(Id = UserInfo.getUserId())) {
            insert u;
            PermissionSet ps = new PermissionSet(Name = 'Test_Chronologie', Label = 'Test chronologie');
            insert ps;
            insert new List<FieldPermissions>{
                new FieldPermissions(ParentId = ps.Id, SobjectType = 'Case', Field = 'Case.Date_Reception__c', PermissionsRead = true, PermissionsEdit = false),
                new FieldPermissions(ParentId = ps.Id, SobjectType = 'Opportunity', Field = 'Opportunity.Date_Reception__c', PermissionsRead = true, PermissionsEdit = false)
            };
            insert new PermissionSetAssignment(AssigneeId = u.Id, PermissionSetId = ps.Id);
        }
        System.assertEquals(1, ChronologieClient.pour(a.Id).size(), 'L\'administrateur voit la facture');
        System.runAs(u) {
            Account b = compte('Client du restreint');
            insert new Case(AccountId = b.Id, Subject = 'Visible');
            List<ChronologieClient.Evenement> liste = ChronologieClient.pour(b.Id);
            System.assertEquals(1, liste.size(), 'Les emails restent visibles');
            System.assertEquals('Email', liste[0].genre);
            System.assertEquals(0, ChronologieClient.pour(a.Id).size(), 'Sans droit, aucune facture et aucune erreur');
        }
    }

    @IsTest
    static void detailsSansNullNiMontantVide() {
        Account a = compte('Client details');
        insert new Case(AccountId = a.Id, Subject = 'Détail');
        Relance__c r = new Relance__c(Compte__c = a.Id, Name = 'R-TEST-N');
        insert r;
        for (ChronologieClient.Evenement e : ChronologieClient.pour(a.Id)) {
            System.assert(e.detail == null || !e.detail.contains('null'), e.detail);
        }
    }
}
