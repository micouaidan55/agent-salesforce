import { LightningElement, api, wire } from 'lwc';
import { NavigationMixin } from 'lightning/navigation';
import pour from '@salesforce/apex/ChronologieClient.pour';

const ICONES = {
    Email: 'standard:email',
    Facture: 'standard:contract',
    Relance: 'standard:approval',
    Réponse: 'standard:reply_text'
};

export default class ChronologieClient extends NavigationMixin(LightningElement) {
    @api recordId;

    @wire(pour, { compteId: '$recordId' })
    evenements;

    get lignes() {
        const donnees = this.evenements && this.evenements.data;
        return (donnees || []).map((e, i) => ({
            cle: e.ficheId + '-' + i,
            ficheId: e.ficheId,
            quand: e.quand,
            genre: e.genre,
            titre: e.titre,
            detail: e.detail,
            icone: ICONES[e.genre] || 'standard:record'
        }));
    }

    get chargement() {
        return this.evenements.data === undefined && this.evenements.error === undefined;
    }

    get vide() {
        return this.evenements.data !== undefined && this.evenements.data.length === 0;
    }

    get erreur() {
        return this.evenements.error !== undefined;
    }

    ouvrir(event) {
        event.preventDefault();
        this[NavigationMixin.Navigate]({
            type: 'standard__recordPage',
            attributes: { recordId: event.currentTarget.dataset.id, actionName: 'view' }
        });
    }
}
