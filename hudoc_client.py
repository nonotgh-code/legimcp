"""
Client pour HUDOC, la base de jurisprudence de la Cour européenne des droits de
l'homme (Conseil de l'Europe, distinct de l'UE). Aucune authentification.

HUDOC ne publie pas d'API : ces adresses sont celles qu'utilise son site web et
peuvent changer. Réutilisation : usage privé ou d'information, avec la mention
« © ECHR-CEDH » (https://www.echr.coe.int/copyright-and-disclaimer).
"""

import re
from datetime import date

import httpx

HUDOC_SEARCH_URL = "https://hudoc.echr.coe.int/app/query/results"
HUDOC_BODY_URL = "https://hudoc.echr.coe.int/app/conversion/docx/html/body"
CHAMPS = "itemid,docname,appno,ecli,importance,languageisocode,respondent,kpdate"
LANGUES = {"fr": "FRE", "en": "ENG"}
MOTS_VIDES = {"le", "la", "les", "de", "des", "du", "au", "aux", "en", "et", "ou", "un", "une",
              "à", "the", "of", "and", "to", "in"}


class HudocAPIError(Exception):
    """Erreur lors d'un appel à HUDOC."""


def _termes(query: str) -> list[str]:
    phrases = re.findall(r'"([^"]+)"', query)
    reste = re.sub(r'"[^"]+"', " ", query)
    mots = [m for m in re.findall(r"[^\W_]+", reste) if len(m) > 1 and m.lower() not in MOTS_VIDES]
    return phrases + mots


def construire_requete(query: str = "", langue: str = "fr", depuis: str = "") -> str:
    parties = [
        "contentsitename:ECHR",
        "(NOT (doctype=PR))",  # sans les communiqués de presse
        '(documentcollectionid2:"JUDGMENTS" OR documentcollectionid2:"DECISIONS")',
    ]
    if langue in LANGUES:
        parties.append(f'(languageisocode:"{LANGUES[langue]}")')
    if depuis:
        try:
            jour = date.fromisoformat(depuis.strip()).isoformat()
        except ValueError:
            raise HudocAPIError(f"Date invalide (format attendu AAAA-MM-JJ) : {depuis!r}")
        parties.append(f'(kpdate>="{jour}T00:00:00.0Z")')
    parties += [f'("{t}")' for t in _termes(query)]
    return " AND ".join(parties)


async def _get(url: str, params: dict) -> httpx.Response:
    async with httpx.AsyncClient(timeout=60.0, follow_redirects=True) as client:
        try:
            resp = await client.get(url, params=params)
            resp.raise_for_status()
            return resp
        except httpx.HTTPStatusError as e:
            raise HudocAPIError(f"Erreur HUDOC ({e.response.status_code}) : {e.response.text[:400]}")
        except httpx.RequestError as e:
            raise HudocAPIError(f"Erreur réseau HUDOC : {str(e) or type(e).__name__}")


async def _chercher(requete: str, tri: str, start: int, length: int) -> dict:
    params = {"query": requete, "select": CHAMPS, "sort": tri, "start": start, "length": length}
    resp = await _get(HUDOC_SEARCH_URL, params)
    try:
        return resp.json()
    except ValueError:
        raise HudocAPIError(f"Réponse HUDOC illisible : {resp.text[:300]}")


async def search_decisions(query: str, start: int = 0, length: int = 10, langue: str = "fr") -> dict:
    if not _termes(query):
        raise HudocAPIError("Indiquez au moins un mot significatif.")
    return await _chercher(construire_requete(query, langue), "", start, length)


async def get_recent(depuis: str, query: str = "", length: int = 20, langue: str = "fr") -> dict:
    return await _chercher(construire_requete(query, langue, depuis), "kpdate Descending", 0, length)


async def get_body_html(itemid: str) -> str:
    itemid = itemid.strip()
    if not re.fullmatch(r"\d{3}-\d+(-\d+)?", itemid):
        raise HudocAPIError(f"Identifiant HUDOC invalide : {itemid!r} (exemple : 001-210884)")
    resp = await _get(HUDOC_BODY_URL, {"library": "ECHR", "id": itemid})
    if not resp.text.strip():
        raise HudocAPIError(f"Aucun texte disponible pour {itemid}.")
    return resp.text
