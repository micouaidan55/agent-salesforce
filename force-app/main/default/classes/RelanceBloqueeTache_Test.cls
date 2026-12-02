@IsTest
private class RelanceBloqueeTache_Test {

    private static Relance__c relance() {
        Account a = new Account(Name = 'Client flow');
        insert a;
        Relance__c r = new Relance__c(Compte__c = a.Id, Name = 'R-TEST-F', Statut__c = 'À valider');
        insert r;
        return r;
    }

    private static List<Task> taches(Id relanceId) {
        return [SELECT Subject, Description, Status, WhatId, OwnerId FROM Task WHERE WhatId = :relanceId];
    }

    @IsTest
    static void bloquerCreeUneTache() {
        Relance__c r = relance();
        r.Statut__c = 'Bloquée par le contrôle';
        r.Raison_Controle__c = 'Le montant ne correspond pas à la facture';
        Test.startTest();
        update r;
        Test.stopTest();
        List<Task> liste = taches(r.Id);
        System.assertEquals(1, liste.size());
        System.assertEquals('Relance bloquée par le contrôle : R-TEST-F', liste[0].Subject);
        System.assertEquals('Le montant ne correspond pas à la facture', liste[0].Description);
        System.assertEquals('Not Started', liste[0].Status);
        System.assertEquals(r.Id, liste[0].WhatId);
        System.assertEquals([SELECT OwnerId FROM Relance__c WHERE Id = :r.Id].OwnerId, liste[0].OwnerId);
    }

    @IsTest
    static void deuxiemeMiseAJourNeCreePasUneAutreTache() {
        Relance__c r = relance();
        r.Statut__c = 'Bloquée par le contrôle';
        r.Raison_Controle__c = 'Première raison';
        update r;
        r.Raison_Controle__c = 'Raison corrigée';
        update r;
        System.assertEquals(1, taches(r.Id).size());
    }

    @IsTest
    static void autreStatutNeCreeAucuneTache() {
        Relance__c r = relance();
        r.Statut__c = 'Reportée';
        update r;
        System.assertEquals(0, taches(r.Id).size());
    }
}
