"""Synchronisation de la matinée : lecture des agents, fiches dans l'ordre sûr, envoi, rapport."""

import time
from collections import Counter
from dataclasses import dataclass, field
from datetime import date

from agent_emails.models import EmailResult
from agent_factures.storage.repository import StoredInvoice
from agent_relances.models import Client, client_key
from agent_relances.storage.repository import StoredReminder

from agent_salesforce import sources
from agent_salesforce.config import Config
from agent_salesforce.correspondance.comptes import fiches_compte
from agent_salesforce.correspondance.emails import fiches_email
from agent_salesforce.correspondance.factures import fiche_facture
from agent_salesforce.correspondance.relances import fiche_fiche_manquante, fiche_reponse, fiche_relance
from agent_salesforce.crm import Crm, Fiche
from agent_salesforce.espace import reinitialiser
from agent_salesforce.textes import TEXTE_COURT, coupe


@dataclass
class Rapport:
    crees: Counter[str] = field(default_factory=Counter)
    mis_a_jour: Counter[str] = field(default_factory=Counter)
    erreurs: list[tuple[str, str]] = field(default_factory=list)
    appels: int = 0
    secondes: float = 0.0
    cout_usd: float = 0.0

    def texte(self) -> str:
        lignes = []
        for objet in sorted(set(self.crees) | set(self.mis_a_jour)):
            lignes.append(f"{objet} : {self.crees[objet]} créée(s), {self.mis_a_jour[objet]} mise(s) à jour")
        lignes.append(f"Appels Salesforce : {self.appels}")
        lignes.append(f"Durée : {self.secondes:.1f} s")
        lignes.append(f"Coût des agents : {self.cout_usd:.3f} $")
        if self.erreurs:
            lignes.append("Erreurs :")
            lignes.extend(f"{id_externe} : {message}" for id_externe, message in self.erreurs)
        else:
            lignes.append("Aucune erreur.")
        return "\n".join(lignes)


@dataclass
class Matinee:
    clients: list[Client]
    factures: list[StoredInvoice]
    emails: list[EmailResult]
    relances: list[StoredReminder]
    fiches_manquantes: list[str]
    reponses: list[dict]
    cout_usd: float = 0.0


def _compte_minimal(cle: str, nom: str) -> Fiche:
    return Fiche("Account", f"client:{cle}",
                 {"Name": coupe(nom.strip(), TEXTE_COURT), "Type": "Customer - Direct"})


def fiches_de_la_matinee(m: Matinee, aujourd_hui: date) -> list[Fiche]:
    """Fiches dans l'ordre où elles se référencent ; un doublon (même objet et identifiant) n'est gardé qu'une fois."""
    factures = [f for f in (fiche_facture(s) for s in m.factures) if f is not None]
    connus = {c.key for c in m.clients}
    inconnus: dict[str, str] = {}
    for s in m.factures:
        nom = (s.invoice.customer or "").strip()
        if nom and client_key(nom) not in connus:
            inconnus.setdefault(client_key(nom), nom)
    for r in m.relances:
        if r.client_key not in connus:
            inconnus.setdefault(r.client_key, r.client_name)
    for nom in m.fiches_manquantes:
        if nom.strip() and client_key(nom) not in connus:
            inconnus.setdefault(client_key(nom), nom)

    fiches: list[Fiche] = []
    for client in m.clients:
        fiches.extend(fiches_compte(client))
    fiches.extend(_compte_minimal(cle, nom) for cle, nom in inconnus.items())
    fiches.extend(factures)
    fiches.extend(fiche_relance(r) for r in m.relances)
    fiches.extend(fiche_fiche_manquante(nom) for nom in m.fiches_manquantes)
    for resultat in m.emails:
        fiches.extend(fiches_email(resultat, m.clients, aujourd_hui))
    fiches.extend(f for f in (fiche_reponse(r) for r in m.reponses) if f is not None)

    vues: set[tuple[str, str]] = set()
    uniques = []
    for fiche in fiches:
        cle = (fiche.objet, fiche.id_externe)
        if cle not in vues:
            vues.add(cle)
            uniques.append(fiche)
    return uniques


def envoyer(fiches: list[Fiche], crm: Crm) -> Rapport:
    """Envoie chaque fiche ; un refus est noté et l'envoi continue (une session expirée, ErreurCrm, remonte)."""
    rapport = Rapport()
    for fiche in fiches:
        resultat = crm.envoyer(fiche)
        if not resultat.ok:
            rapport.erreurs.append((resultat.id_externe, resultat.erreur or "erreur inconnue"))
        elif resultat.cree:
            rapport.crees[fiche.objet] += 1
        else:
            rapport.mis_a_jour[fiche.objet] += 1
    return rapport


def synchroniser(config: Config, crm: Crm, api) -> Rapport:
    """Rejoue la matinée : l'espace de démo est toujours remis à zéro avant de lire les agents.

    Sans cette remise à zéro, agent-relances recréerait ses relances en attente sous de
    nouveaux numéros R-, donc de nouvelles Relance__c à chaque passage.
    """
    debut = time.perf_counter()
    chemins = reinitialiser(config)
    aujourd_hui = config.date
    clients = sources.lire_clients(chemins)
    factures = sources.lire_factures_emises(chemins)
    emails, cout_tri = sources.trier_boite(chemins, aujourd_hui, api)
    relances, manquants, cout_relances = sources.preparer_relances(chemins, aujourd_hui, api)
    reponses, cout_reponses = sources.lire_reponses(chemins, aujourd_hui, api)
    cout = cout_tri + cout_relances + cout_reponses
    matinee = Matinee(clients, factures, emails, relances, manquants, reponses, cout)
    rapport = envoyer(fiches_de_la_matinee(matinee, aujourd_hui), crm)
    rapport.appels = crm.appels
    rapport.secondes = time.perf_counter() - debut
    rapport.cout_usd = cout
    return rapport
