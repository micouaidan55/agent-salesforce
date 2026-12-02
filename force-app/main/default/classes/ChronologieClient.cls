// Chaque requête s'exécute avec les droits de l'utilisateur (WITH USER_MODE).
// Choix : si l'utilisateur n'a pas accès à une source (objet ou champ), cette
// source est ignorée et la chronologie s'affiche sans elle, plutôt qu'une page en erreur.
public with sharing class ChronologieClient {

    private static final Integer MAXIMUM = 200;

    public class Evenement implements Comparable {
        @AuraEnabled public Datetime quand;
        @AuraEnabled public String genre;
        @AuraEnabled public String titre;
        @AuraEnabled public String detail;
        @AuraEnabled public Id ficheId;

        public Evenement(Datetime quand, String genre, String titre, String detail, Id ficheId) {
            this.quand = quand;
            this.genre = genre;
            this.titre = titre;
            this.detail = detail;
            this.ficheId = ficheId;
        }

        // Du plus récent au plus ancien.
        public Integer compareTo(Object autre) {
            Datetime autreDate = ((Evenement) autre).quand;
            if (quand == autreDate) {
                return 0;
            }
            return quand < autreDate ? 1 : -1;
        }
    }

    // Un Date devient un Datetime à minuit (fuseau de l'utilisateur).
    private static Datetime enDatetime(Date jour) {
        return Datetime.newInstance(jour, Time.newInstance(0, 0, 0, 0));
    }

    private static String montant(Decimal valeur) {
        return valeur == null ? 'montant inconnu' : valeur.setScale(2).format() + ' €';
    }

    // Assemble les morceaux non vides : jamais de « null » affiché.
    private static String detail(List<String> morceaux) {
        List<String> gardes = new List<String>();
        for (String m : morceaux) {
            if (String.isNotBlank(m)) {
                gardes.add(m);
            }
        }
        return String.join(gardes, ', ');
    }

    private static void ajouterEmails(Id compteId, List<Evenement> liste) {
        try {
            for (Case c : [SELECT Id, Subject, Status, Date_Reception__c, CreatedDate
                           FROM Case WHERE AccountId = :compteId WITH USER_MODE
                           ORDER BY CreatedDate DESC LIMIT :MAXIMUM]) {
                liste.add(new Evenement(c.Date_Reception__c != null ? c.Date_Reception__c : c.CreatedDate,
                    'Email', c.Subject, detail(new List<String>{ c.Status }), c.Id));
            }
        } catch (QueryException e) {
            // Pas d'accès aux requêtes : source ignorée.
        }
        try {
            for (Opportunity o : [SELECT Id, Name, StageName, Date_Reception__c, CreatedDate
                                  FROM Opportunity WHERE AccountId = :compteId WITH USER_MODE
                                  ORDER BY CreatedDate DESC LIMIT :MAXIMUM]) {
                liste.add(new Evenement(o.Date_Reception__c != null ? o.Date_Reception__c : o.CreatedDate,
                    'Email', o.Name, detail(new List<String>{ o.StageName }), o.Id));
            }
        } catch (QueryException e) {
            // Source ignorée.
        }
    }

    private static void ajouterFactures(Id compteId, List<Evenement> liste) {
        try {
            for (Facture__c f : [SELECT Id, Name, Montant_TTC__c, Statut_Paiement__c, Date_Emission__c, CreatedDate
                                 FROM Facture__c WHERE Compte__c = :compteId WITH USER_MODE
                                 ORDER BY CreatedDate DESC LIMIT :MAXIMUM]) {
                Datetime quand = f.Date_Emission__c != null ? enDatetime(f.Date_Emission__c) : f.CreatedDate;
                String ttc = f.Montant_TTC__c == null ? 'montant inconnu' : montant(f.Montant_TTC__c) + ' TTC';
                liste.add(new Evenement(quand, 'Facture', f.Name,
                    detail(new List<String>{ ttc, f.Statut_Paiement__c }), f.Id));
            }
        } catch (QueryException e) {
            // Pas d'accès aux factures : la chronologie s'affiche sans elles.
        }
    }

    private static void ajouterRelances(Id compteId, List<Evenement> liste) {
        List<Id> relanceIds = new List<Id>();
        try {
            for (Relance__c r : [SELECT Id, Name, Statut__c, Montant_Total__c, Date_Preparation__c, CreatedDate
                                 FROM Relance__c WHERE Compte__c = :compteId WITH USER_MODE
                                 ORDER BY CreatedDate DESC LIMIT :MAXIMUM]) {
                relanceIds.add(r.Id);
                Datetime quand = r.Date_Preparation__c != null ? enDatetime(r.Date_Preparation__c) : r.CreatedDate;
                liste.add(new Evenement(quand, 'Relance', r.Name,
                    detail(new List<String>{ r.Statut__c, montant(r.Montant_Total__c) }), r.Id));
            }
        } catch (QueryException e) {
            return;
        }
        if (relanceIds.isEmpty()) {
            return;
        }
        try {
            for (Task t : [SELECT Id, Subject, Description, CreatedDate
                           FROM Task
                           WHERE WhatId IN :relanceIds AND Subject LIKE 'Réponse du client%' WITH USER_MODE
                           ORDER BY CreatedDate DESC LIMIT :MAXIMUM]) {
                liste.add(new Evenement(t.CreatedDate, 'Réponse', t.Subject, t.Description, t.Id));
            }
        } catch (QueryException e) {
            // Source ignorée.
        }
    }

    @AuraEnabled(cacheable=true)
    public static List<Evenement> pour(Id compteId) {
        List<Evenement> liste = new List<Evenement>();
        ajouterEmails(compteId, liste);
        ajouterFactures(compteId, liste);
        ajouterRelances(compteId, liste);
        liste.sort();
        while (liste.size() > MAXIMUM) {
            liste.remove(liste.size() - 1);
        }
        return liste;
    }
}
