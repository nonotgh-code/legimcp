"""
Client pour EUR-Lex et la jurisprudence de la CJUE via Cellar, le référentiel
de l'Office des publications de l'UE. Aucune inscription n'est nécessaire.

- SPARQL : métadonnées, recherche par titre, liens entre textes, nouveautés.
- REST (négociation de contenu) : texte intégral.

La recherche dans le CONTENU des textes passe par eurlex_ws_client.py
(webservice SOAP, sur inscription).
"""

import re
from datetime import date

import httpx

SPARQL_ENDPOINT = "https://publications.europa.eu/webapi/rdf/sparql"
CELLAR_RESOURCE = "http://publications.europa.eu/resource/celex/"

# Codes de langue Cellar (ISO 639-3)
LANGUES = {"fr": "FRA", "en": "ENG"}

PREFIXES = """PREFIX cdm: <http://publications.europa.eu/ontology/cdm#>
PREFIX xsd: <http://www.w3.org/2001/XMLSchema#>
"""

# Propriétés CDM -> libellé (sens : texte consulté -> autre texte, et inverse)
RELATIONS = {
    "resource_legal_amends_resource_legal": ("modifie", "est modifié par"),
    "resource_legal_repeals_resource_legal": ("abroge", "est abrogé par"),
    "resource_legal_corrects_resource_legal": ("rectifie", "est rectifié par"),
    "resource_legal_based_on_resource_legal": ("a pour base juridique", "sert de base juridique à"),
    "act_consolidated_consolidates_resource_legal": ("consolide", "version consolidée"),
    "case-law_interpretes_resource_legal": ("interprète", "est interprété par"),
    "work_cites_work": ("cite", "est cité par"),
}

MOTS_VIDES = {"le", "la", "les", "de", "des", "du", "au", "aux", "en", "et", "ou", "un", "une",
              "sur", "par", "pour", "dans", "the", "of", "and", "on", "in", "to"}


class EurlexAPIError(Exception):
    """Erreur lors d'un appel à Cellar."""


def valider_celex(celex: str) -> str:
    celex = celex.strip().upper()
    if not re.fullmatch(r"[0-9CE][0-9A-Z()\-]{5,40}", celex):
        raise EurlexAPIError(f"Numéro CELEX invalide : {celex!r}")
    return celex


def valider_date(valeur: str) -> str:
    try:
        return date.fromisoformat(valeur.strip()).isoformat()
    except ValueError:
        raise EurlexAPIError(f"Date invalide (format attendu AAAA-MM-JJ) : {valeur!r}")


def _langue(lang: str) -> str:
    code = LANGUES.get(lang, "FRA")
    return f"<http://publications.europa.eu/resource/authority/language/{code}>"


async def _sparql_query(query: str) -> dict:
    headers = {"Accept": "application/sparql-results+json"}
    async with httpx.AsyncClient(timeout=60.0, follow_redirects=True) as client:
        try:
            resp = await client.get(SPARQL_ENDPOINT, params={"query": PREFIXES + query}, headers=headers)
            resp.raise_for_status()
            return resp.json()
        except httpx.HTTPStatusError as e:
            raise EurlexAPIError(f"Erreur SPARQL Cellar ({e.response.status_code}) : {e.response.text[:400]}")
        except httpx.RequestError as e:
            raise EurlexAPIError(f"Erreur réseau Cellar : {str(e) or type(e).__name__}")


def _expression_titre(keyword: str) -> str:
    """Expression pour l'index plein texte de Virtuoso : 'mot1' AND 'mot2'."""
    mots = [m for m in re.findall(r"[^\W_]+", keyword) if len(m) > 1 and m.lower() not in MOTS_VIDES]
    if not mots:
        raise EurlexAPIError("Indiquez au moins un mot significatif.")
    return " AND ".join(f"'{m}'" for m in mots)


def requete_titre(keyword: str, secteur: str, limit: int, lang: str) -> str:
    return f"""SELECT DISTINCT ?celex ?title ?date WHERE {{
  ?work cdm:resource_legal_id_celex ?celex .
  ?exp cdm:expression_belongs_to_work ?work ;
       cdm:expression_uses_language {_langue(lang)} ;
       cdm:expression_title ?title .
  ?title bif:contains "{_expression_titre(keyword)}" .
  OPTIONAL {{ ?work cdm:work_date_document ?date . }}
  FILTER(STRSTARTS(STR(?celex), "{secteur}"))
}}
ORDER BY DESC(?date)
LIMIT {int(limit)}"""


def requete_celex(celex: str, lang: str) -> str:
    return f"""SELECT DISTINCT ?celex ?title ?date WHERE {{
  ?work cdm:resource_legal_id_celex "{valider_celex(celex)}"^^xsd:string ;
        cdm:resource_legal_id_celex ?celex .
  ?exp cdm:expression_belongs_to_work ?work ;
       cdm:expression_uses_language {_langue(lang)} ;
       cdm:expression_title ?title .
  OPTIONAL {{ ?work cdm:work_date_document ?date . }}
}}
LIMIT 5"""


def requete_liens(celex: str, inverse: bool, citations: bool, limit: int = 100) -> str:
    props = [p for p in RELATIONS if citations or p != "work_cites_work"]
    valeurs = " ".join(f"cdm:{p}" for p in props)
    motif = "?autre ?p ?work ." if inverse else "?work ?p ?autre ."
    return f"""SELECT DISTINCT ?p ?celex WHERE {{
  ?work cdm:resource_legal_id_celex "{valider_celex(celex)}"^^xsd:string .
  VALUES ?p {{ {valeurs} }}
  {motif}
  ?autre cdm:resource_legal_id_celex ?celex .
}}
ORDER BY ?p DESC(?celex)
LIMIT {int(limit)}"""


def requete_nouveautes(depuis: str, secteur: str, limit: int, lang: str) -> str:
    return f"""SELECT DISTINCT ?celex ?title ?date WHERE {{
  ?work cdm:work_date_document ?date ;
        cdm:resource_legal_id_celex ?celex .
  FILTER(?date >= "{valider_date(depuis)}"^^xsd:date)
  FILTER(STRSTARTS(STR(?celex), "{secteur}"))
  ?exp cdm:expression_belongs_to_work ?work ;
       cdm:expression_uses_language {_langue(lang)} ;
       cdm:expression_title ?title .
}}
ORDER BY DESC(?date)
LIMIT {int(limit)}"""


async def search_legislation_by_title(keyword: str, limit: int = 10, lang: str = "fr") -> dict:
    return await _sparql_query(requete_titre(keyword, "3", limit, lang))


async def search_case_law_by_title(keyword: str, limit: int = 10, lang: str = "fr") -> dict:
    return await _sparql_query(requete_titre(keyword, "6", limit, lang))


async def get_by_celex(celex: str, lang: str = "fr") -> dict:
    return await _sparql_query(requete_celex(celex, lang))


async def get_relations(celex: str, citations: bool = False) -> list[tuple[str, str]]:
    """Retourne des couples (libellé de la relation, CELEX de l'autre texte)."""
    liens = []
    for inverse in (False, True):
        data = await _sparql_query(requete_liens(celex, inverse, citations))
        for b in data.get("results", {}).get("bindings", []):
            prop = b["p"]["value"].rsplit("#", 1)[-1]
            if prop in RELATIONS:
                liens.append((RELATIONS[prop][int(inverse)], b["celex"]["value"]))
    return liens


async def get_recent(depuis: str, jurisprudence: bool = False, limit: int = 20, lang: str = "fr") -> dict:
    return await _sparql_query(requete_nouveautes(depuis, "6" if jurisprudence else "3", limit, lang))


async def get_full_text_html(celex: str, lang: str = "fr") -> str:
    """Texte intégral (XHTML, ou HTML pour les actes anciens) via l'API REST de Cellar."""
    url = CELLAR_RESOURCE + valider_celex(celex)
    async with httpx.AsyncClient(timeout=60.0, follow_redirects=True) as client:
        dernier = "aucune réponse"
        for accept in ("application/xhtml+xml", "text/html"):
            headers = {"Accept": accept, "Accept-Language": LANGUES.get(lang, "FRA").lower()}
            try:
                resp = await client.get(url, headers=headers)
                if resp.status_code == 300:
                    # plusieurs fichiers (acte + annexes) : on les enchaîne
                    liens = list(dict.fromkeys(re.findall(r'href="(https?://publications\.europa\.eu/resource/[^"]+)"', resp.text)))
                    parties = []
                    for lien in liens[:20]:
                        partie = await client.get(lien, headers=headers)
                        partie.raise_for_status()
                        parties.append(partie.text)
                    if parties:
                        return "\n".join(parties)
                    dernier = "réponse 300 sans lien exploitable"
                elif resp.status_code == 200:
                    return resp.text
                else:
                    dernier = f"code {resp.status_code}"
            except httpx.HTTPError as e:
                dernier = str(e) or type(e).__name__
    raise EurlexAPIError(f"Texte intégral indisponible pour {celex} ({dernier}).")
