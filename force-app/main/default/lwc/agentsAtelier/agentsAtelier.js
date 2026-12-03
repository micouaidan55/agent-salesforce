import { LightningElement, api, wire } from 'lwc';
import { ShowToastEvent } from 'lightning/platformShowToastEvent';
import { refreshApex } from '@salesforce/apex';
import lancer from '@salesforce/apex/AgentPont.lancer';
import dernieres from '@salesforce/apex/AgentPont.dernieres';

const INTERVALLE_MS = 5000;
const DUREE_MAX_MS = 5 * 60 * 1000;
const OUVERTS = ['En attente', 'En cours'];

const ACTIONS = {
    verifier_factures: 'Vérifier les factures',
    preparer_relance: 'Préparer la relance',
    lire_reponses: 'Lire les réponses',
    appliquer_decisions: 'Appliquer les décisions',
    synchroniser: 'Synchroniser'
};

const CLASSES_STATUT = {
    'En attente': 'slds-badge',
    'En cours': 'slds-badge',
    'Terminée': 'slds-badge slds-theme_success',
    'Erreur': 'slds-badge slds-theme_error'
};

export default class AgentsAtelier extends LightningElement {
    @api recordId;

    occupe = false;
    deconnecte = false;
    suiviArrete = false;
    // Début du suivi : l'ouverture de la page, puis chaque clic.
    dernierClic = Date.now();
    minuteur = null;
    resultat;

    connectedCallback() {
        this.deconnecte = false;
    }

    @wire(dernieres, { compteId: '$recordId' })
    reception(valeur) {
        this.resultat = valeur;
        this.ajusterMinuteur();
    }

    get demandes() {
        return (this.resultat && this.resultat.data) || [];
    }

    get lignes() {
        return this.demandes.map((d) => ({
            id: d.Id,
            numero: d.Name,
            action: ACTIONS[d.Action__c] || d.Action__c,
            statut: d.Statut__c,
            classeStatut: CLASSES_STATUT[d.Statut__c] || 'slds-badge',
            message: d.Message__c,
            cout: d.Cout_USD__c ? '$' + Number(d.Cout_USD__c).toFixed(4) : ''
        }));
    }

    // Une demande encore ouverte : le suivi automatique continue.
    get enAttente() {
        return this.demandes.some((d) => OUVERTS.includes(d.Statut__c));
    }

    // Le pont n'a pas encore pris la demande : Render se réveille peut-être.
    get seReveille() {
        return this.demandes.some((d) => d.Statut__c === 'En attente');
    }

    // Le pont a écrit « En cours » : il travaille déjà.
    get travaille() {
        return !this.seReveille && this.demandes.some((d) => d.Statut__c === 'En cours');
    }

    get vide() {
        return this.resultat && this.resultat.data !== undefined && this.demandes.length === 0;
    }

    get erreur() {
        return Boolean(this.resultat && this.resultat.error);
    }

    get boutonsInactifs() {
        return this.occupe;
    }

    async demander(event) {
        const action = event.currentTarget.dataset.action;
        this.occupe = true;
        try {
            await lancer({ compteId: this.recordId, action });
            this.dernierClic = Date.now();
            this.suiviArrete = false;
            await this.actualiser();
        } catch (e) {
            this.dispatchEvent(
                new ShowToastEvent({
                    title: 'La demande n\'a pas pu partir',
                    message: (e && e.body && e.body.message) || 'Erreur inconnue.',
                    variant: 'error'
                })
            );
        } finally {
            this.occupe = false;
        }
    }

    async actualiser() {
        if (this.resultat) {
            try {
                await refreshApex(this.resultat);
            } catch (e) {
                // le prochain passage réessaiera
            }
        }
        this.ajusterMinuteur();
    }

    ajusterMinuteur() {
        if (this.deconnecte) {
            return;
        }
        if (!this.enAttente) {
            this.suiviArrete = false;
        }
        if (this.enAttente && !this.minuteur) {
            if (Date.now() - this.dernierClic > DUREE_MAX_MS) {
                this.suiviArrete = true;
                return;
            }
            // eslint-disable-next-line @lwc/lwc/no-async-operation
            this.minuteur = setInterval(() => this.tic(), INTERVALLE_MS);
        } else if (!this.enAttente) {
            this.arreter();
        }
    }

    tic() {
        if (Date.now() - this.dernierClic > DUREE_MAX_MS) {
            this.arreter();
            this.suiviArrete = this.enAttente;
            return;
        }
        this.actualiser();
    }

    arreter() {
        if (this.minuteur) {
            clearInterval(this.minuteur);
            this.minuteur = null;
        }
    }

    disconnectedCallback() {
        this.deconnecte = true;
        if (this.minuteur) {
            clearInterval(this.minuteur);
            this.minuteur = null;
        }
    }
}
