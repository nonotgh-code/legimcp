"""
Client du webservice SOAP d'EUR-Lex : recherche dans le CONTENU des textes.

Inscription gratuite : https://eur-lex.europa.eu/protected/web-service-registration.html
Variables d'environnement : EURLEX_WS_USERNAME (identifiant EU Login) et
EURLEX_WS_PASSWORD (mot de passe du webservice, reçu par e-mail).

Jamais testé avec de vrais identifiants : le format de la requête vient de la
documentation, la lecture de la réponse est volontairement tolérante.
"""

import os
import re
import xml.etree.ElementTree as ET
from xml.sax.saxutils import escape

import httpx

WS_URL = "https://eur-lex.europa.eu/EURLexWebService"
_WSS = "http://docs.oasis-open.org/wss/2004/01/oasis-200401-wss-"


class EurlexWSError(Exception):
    pass


def requete_experte(query: str) -> str:
    """Transforme des mots-clés en requête experte ; laisse passer une requête déjà experte."""
    if re.search(r"(~|=|>=|<=)", query):
        return query
    phrases = re.findall(r'"([^"]+)"', query)
    reste = re.sub(r'"[^"]+"', " ", query)
    termes = phrases + [m for m in reste.split() if len(m) > 2]
    if not termes:
        raise EurlexWSError("Indiquez au moins un mot significatif.")
    return " AND ".join(f'TE ~ "{t}"' for t in termes)


def construire_enveloppe(user: str, password: str, expert: str, page: int, page_size: int, lang: str) -> str:
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<soap:Envelope xmlns:soap="http://www.w3.org/2003/05/soap-envelope" xmlns:sear="http://eur-lex.europa.eu/search">
  <soap:Header>
    <wsse:Security soap:mustUnderstand="true" xmlns:wsse="{_WSS}wssecurity-secext-1.0.xsd">
      <wsse:UsernameToken>
        <wsse:Username>{escape(user)}</wsse:Username>
        <wsse:Password Type="{_WSS}username-token-profile-1.0#PasswordText">{escape(password)}</wsse:Password>
      </wsse:UsernameToken>
    </wsse:Security>
  </soap:Header>
  <soap:Body>
    <sear:searchRequest>
      <sear:expertQuery>{escape(expert)}</sear:expertQuery>
      <sear:page>{int(page)}</sear:page>
      <sear:pageSize>{int(page_size)}</sear:pageSize>
      <sear:searchLanguage>{escape(lang)}</sear:searchLanguage>
    </sear:searchRequest>
  </soap:Body>
</soap:Envelope>"""


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def lire_reponse(xml: str, lang: str = "fr") -> str:
    try:
        racine = ET.fromstring(xml.encode())
    except ET.ParseError:
        return "Réponse illisible :\n" + xml[:2000]
    total = next((e.text for e in racine.iter() if _local(e.tag).lower() == "totalhits"), "?")
    lignes = []
    for res in (e for e in racine.iter() if _local(e.tag) == "result"):
        celex, titre = "", ""
        for el in res.iter():
            nom = _local(el.tag)
            if nom == "ID_CELEX" and not celex:
                celex = "".join(el.itertext()).strip()
            elif nom == "EXPRESSION_TITLE" and not titre:
                titre = " ".join("".join(el.itertext()).split())
        if celex or titre:
            lignes.append(f"\n- {titre or '(sans titre)'}\n  CELEX : {celex}\n"
                          f"  https://eur-lex.europa.eu/legal-content/{lang.upper()}/TXT/?uri=CELEX:{celex}")
    if not lignes:
        return f"Aucun résultat lisible (total annoncé : {total}). Début de la réponse :\n{xml[:2000]}"
    return f"Recherche plein texte EUR-Lex : {total} résultat(s)\n" + "".join(lignes)


async def rechercher(query: str, page: int = 1, page_size: int = 10, lang: str = "fr") -> str:
    user, password = os.environ.get("EURLEX_WS_USERNAME"), os.environ.get("EURLEX_WS_PASSWORD")
    if not user or not password:
        raise EurlexWSError(
            "Webservice non configuré : ajoutez EURLEX_WS_USERNAME et EURLEX_WS_PASSWORD "
            "(inscription : https://eur-lex.europa.eu/protected/web-service-registration.html)."
        )
    corps = construire_enveloppe(user, password, requete_experte(query), page, page_size, lang)
    async with httpx.AsyncClient(timeout=60.0) as client:
        try:
            resp = await client.post(WS_URL, content=corps.encode(),
                                     headers={"Content-Type": "application/soap+xml; charset=utf-8"})
        except httpx.RequestError as e:
            raise EurlexWSError(f"Erreur réseau EUR-Lex : {str(e) or type(e).__name__}")
    if resp.status_code != 200:
        faute = re.search(r"<(?:\w+:)?Text[^>]*>(.*?)</", resp.text, re.S)
        raise EurlexWSError(f"Erreur EUR-Lex ({resp.status_code}) : {faute.group(1) if faute else resp.text[:300]}")
    return lire_reponse(resp.text, lang)
