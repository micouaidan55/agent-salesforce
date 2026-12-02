import { LightningElement, api, wire } from 'lwc';
import pour from '@salesforce/apex/ChronologieClient.pour';

const ICONES = {
    Email: 'standard:email',
    Facture: 'standard:contract',
    Relance: 'standard:reminder',
    Réponse: 'standard:reply_text'
};

export default class ChronologieClient extends LightningElement {
    @api recordId;

    @wire(pour, { compteId: '$recordId' })
    evenements;

    get lignes() {
        const donnees = this.evenements && this.evenements.data;
        return (donnees || []).map((e, i) => ({
            cle: e.ficheId + '-' + i,
            quand: e.quand,
            genre: e.genre,
            titre: e.titre,
            detail: e.detail,
            lien: '/' + e.ficheId,
            icone: ICONES[e.genre] || 'standard:record'
        }));
    }

    get vide() {
        return this.evenements.data !== undefined && this.evenements.data.length === 0;
    }

    get erreur() {
        return this.evenements.error !== undefined;
    }
}
