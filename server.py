"""
Serveur MCP "legimcp" — accès unifié à Légifrance, Judilibre (Cour de
cassation) et BOFiP (doctrine fiscale) depuis Claude.

Sources :
    - Légifrance (PISTE) : lois, codes, jurisprudence, conventions collectives
    - Judilibre (PISTE)  : décisions de la Cour de cassation et des cours d'appel
    - BOFiP (open data DGFiP, sans authentification) : doctrine fiscale

Variables d'environnement requises :
    PISTE_CLIENT_ID       — identifiant de votre application PISTE
    PISTE_CLIENT_SECRET   — secret de votre application PISTE

Variables optionnelles (voir .env.example) :
    PISTE_TOKEN_URL, LEGIFRANCE_BASE_URL, JUDILIBRE_BASE_URL
"""

import os
from typing import Optional
from dotenv import load_dotenv
from fastmcp import FastMCP
from starlette.requests import Request
from starlette.responses import PlainTextResponse

load_dotenv()  # charge un fichier .env local si présent ; ignoré si absent

import legifrance_client as legifrance
import judilibre_client as judilibre
import bofip_client as bofip
import eurlex_client as eurlex
import hudoc_client as hudoc
import eurlex_ws_client as eurlex_ws
from texte_utils import html_en_texte, extraire_article, paginer
import formatters as fmt

mcp = FastMCP(
    name="legimcp",
    instructions=(
        "Serveur MCP donnant accès à des sources juridiques françaises et européennes : "
        "Légifrance (lois, codes, jurisprudence, conventions collectives), "
        "Judilibre (décisions de la Cour de cassation et cours d'appel), "
        "le BOFiP (doctrine fiscale de la DGFiP), le droit de l'Union européenne "
        "(EUR-Lex, CJUE) et la jurisprudence de la Cour européenne des droits de l'homme."
    ),
)


# ═══════════════════════════ LÉGIFRANCE ═══════════════════════════

@mcp.tool()
async def rechercher_legifrance(
    query: str,
    fond: str = "LODA_DATE",
    page: int = 1,
    page_size: int = 10,
) -> str:
    """
    Recherche générale dans un fonds documentaire Légifrance.

    Args:
        query: termes de recherche.
        fond: fonds documentaire à interroger. Valeurs courantes :
            "LODA_DATE" (lois, décrets, arrêtés — défaut), "CODE_DATE"
            (articles de codes), "JORF" (Journal officiel), "JURI"
            (jurisprudence judiciaire), "CETAT" (jurisprudence
            administrative), "KALI" (conventions collectives).
        page: numéro de page (défaut 1).
        page_size: résultats par page (défaut 10, max 50).

    Exemples:
        - rechercher_legifrance("licenciement pour faute grave", fond="CODE_DATE")
        - rechercher_legifrance("RGPD traitement de données", fond="LODA_DATE")
    """
    page_size = max(1, min(page_size, 50))
    try:
        response = await legifrance.search(query, fond=fond, page_number=page, page_size=page_size)
        return fmt.format_legifrance_search_results(response, "rechercher_legifrance")
    except legifrance.LegifranceAPIError as e:
        return f"Erreur : {e}"


@mcp.tool()
async def get_article_legifrance(article_id: str) -> str:
    """
    Récupère le texte intégral d'un article via son identifiant Légifrance.

    Args:
        article_id: identifiant technique de l'article (ex: "LEGIARTI000006302199").
            Ces identifiants s'obtiennent via rechercher_legifrance() ou
            get_article_code().
    """
    try:
        response = await legifrance.consult_article(article_id)
        return fmt.format_legifrance_article(response)
    except legifrance.LegifranceAPIError as e:
        return f"Erreur : {e}"


@mcp.tool()
async def get_article_code(
    code_name: str,
    numero_article: str,
    date: Optional[str] = None,
) -> str:
    """
    Récupère un article de code par son numéro, sans passer par une recherche.

    Args:
        code_name: nom exact du code (ex: "Code civil", "Code du travail",
            "Code général des impôts", "Code pénal").
        numero_article: numéro de l'article (ex: "1240", "L. 1234-1").
        date: date de vigueur souhaitée (YYYY-MM-DD), sinon version actuelle.

    Exemple:
        - get_article_code("Code civil", "1240")
    """
    try:
        response = await legifrance.consult_code_article(code_name, numero_article, date=date)
        return fmt.format_legifrance_article(response)
    except legifrance.LegifranceAPIError as e:
        return f"Erreur : {e}"


# ═══════════════════════════ JUDILIBRE (COUR DE CASSATION) ═══════════════════════════

@mcp.tool()
async def rechercher_jurisprudence_cassation(
    query: str,
    page: int = 0,
    page_size: int = 10,
    juridiction: Optional[str] = None,
) -> str:
    """
    Recherche plein texte dans les décisions de la Cour de cassation
    (et des cours d'appel) via l'API Judilibre.

    Args:
        query: termes de recherche.
        page: numéro de page, base 0 (défaut 0).
        page_size: résultats par page (défaut 10, max 50).
        juridiction: filtre optionnel — "cc" (Cour de cassation),
            "ca" (cours d'appel), "tj" (tribunaux judiciaires).

    Exemples:
        - rechercher_jurisprudence_cassation("abus de droit fiscal")
        - rechercher_jurisprudence_cassation("clause de non-concurrence", juridiction="cc")
    """
    page_size = max(1, min(page_size, 50))
    try:
        response = await judilibre.search_decisions(
            query, page=page, page_size=page_size, jurisdiction=juridiction
        )
        return fmt.format_judilibre_search_results(response)
    except judilibre.JudilibreAPIError as e:
        return f"Erreur : {e}"


@mcp.tool()
async def get_decision_cassation(decision_id: str) -> str:
    """
    Récupère le texte intégral d'une décision via son identifiant Judilibre.

    Args:
        decision_id: identifiant Judilibre de la décision (obtenu via
            rechercher_jurisprudence_cassation()).
    """
    try:
        response = await judilibre.get_decision(decision_id)
        return fmt.format_judilibre_decision(response)
    except judilibre.JudilibreAPIError as e:
        return f"Erreur : {e}"


# ═══════════════════════════ BOFIP (DOCTRINE FISCALE) ═══════════════════════════

@mcp.tool()
async def rechercher_bofip(query: str, page: int = 1, page_size: int = 10) -> str:
    """
    Recherche plein texte dans le BOFiP (doctrine fiscale en vigueur).

    Args:
        query: termes de recherche (ex: "vérification de comptabilité",
            "régime mère-fille", "abus de droit fiscal").
        page: numéro de page (défaut 1).
        page_size: résultats par page (défaut 10, max 100).
    """
    if page < 1:
        return "Erreur : 'page' doit être >= 1."
    page_size = max(1, min(page_size, 100))
    try:
        response = await bofip.search_vigueur(
            where=bofip.build_search_clause(query),
            select="identifiant_juridique,titre,serie,division,debut_de_validite,permalien,contenu",
            limit=page_size,
            offset=(page - 1) * page_size,
            order_by="debut_de_validite DESC",
        )
        return fmt.format_bofip_search_results(response, page, page_size, "rechercher_bofip")
    except bofip.BofipAPIError as e:
        return f"Erreur : {e}"


@mcp.tool()
async def get_boi(identifiant_juridique: str) -> str:
    """
    Récupère le contenu intégral d'un BOI par son identifiant.

    Args:
        identifiant_juridique: identifiant au format BOI-XX-YY[-ZZ...]
            (ex: "BOI-CF-IOR-10").
    """
    try:
        identifiant = bofip.validate_boi_id(identifiant_juridique)
    except ValueError as e:
        return f"Erreur : {e}"

    try:
        response = await bofip.search_vigueur(
            where=f'identifiant_juridique="{identifiant}"',
            limit=1,
        )
        results = response.get("results", [])
        if not results:
            return f"Aucun BOI trouvé avec l'identifiant '{identifiant}'."
        return fmt.format_boi_full(results[0])
    except bofip.BofipAPIError as e:
        return f"Erreur : {e}"


@mcp.tool()
async def explorer_bofip(serie: Optional[str] = None) -> str:
    """
    Liste les séries du BOFiP, ou les BOI d'une série donnée.

    Args:
        serie: si absent, liste toutes les séries (CF, IR, IS, TVA...).
            Si fourni, liste les BOI de cette série (ex: "CF").
    """
    try:
        if not serie:
            response = await bofip.facets_vigueur("serie")
            return fmt.format_facet_results(response, "serie")

        serie_upper = serie.upper()
        response = await bofip.search_vigueur(
            refine=[f"serie:{serie_upper}"],
            select="identifiant_juridique,titre,debut_de_validite",
            limit=50,
            order_by="identifiant_juridique",
        )
        results = response.get("results", [])
        total = response.get("total_count", 0)
        if not results:
            return f"Aucun BOI trouvé pour la série '{serie_upper}'."
        lines = [f"BOI dans la série {serie_upper} — {total} document(s)\n{'=' * 50}"]
        for r in results:
            lines.append(f"\n{r.get('identifiant_juridique', '?')} — {r.get('titre', '')}")
        return "\n".join(lines)
    except bofip.BofipAPIError as e:
        return f"Erreur : {e}"


# ═══════════════════════════ EUR-LEX (LÉGISLATION UE) ═══════════════════════════

@mcp.tool()
async def rechercher_legislation_ue(query: str, page_size: int = 10) -> str:
    """
    Recherche des actes législatifs de l'Union européenne (règlements,
    directives, décisions) par mot-clé du TITRE.

    Args:
        query: mot ou expression recherché dans le titre (ex: "protection
            des données", "marché intérieur", "consommateurs").
        page_size: nombre de résultats (défaut 10, max 50).

    Note importante : cette recherche porte sur le TITRE des textes, pas
    sur leur contenu intégral (le point d'accès public utilisé ne permet
    pas la recherche plein texte). Pour un texte dont vous connaissez déjà
    le numéro CELEX, utilisez get_texte_ue() directement.

    Exemple:
        - rechercher_legislation_ue("protection des données")
    """
    page_size = max(1, min(page_size, 50))
    try:
        response = await eurlex.search_legislation_by_title(query, limit=page_size)
        return fmt.format_eurlex_results(response, "EUR-Lex (législation UE)")
    except eurlex.EurlexAPIError as e:
        return f"Erreur : {e}"


@mcp.tool()
async def get_texte_ue(celex: str) -> str:
    """
    Récupère le titre, la date et le lien officiel d'un texte UE via son
    numéro CELEX.

    Args:
        celex: numéro CELEX du texte (ex: "32016R0679" pour le RGPD).

    Exemple:
        - get_texte_ue("32016R0679")
    """
    try:
        response = await eurlex.get_by_celex(celex)
        return fmt.format_eurlex_results(response, f"EUR-Lex — {celex}")
    except eurlex.EurlexAPIError as e:
        return f"Erreur : {e}"


# ═══════════════════════════ CJUE (JURISPRUDENCE UE) ═══════════════════════════

@mcp.tool()
async def rechercher_jurisprudence_cjue(query: str, page_size: int = 10) -> str:
    """
    Recherche des arrêts de la Cour de justice de l'Union européenne (CJUE)
    par mot-clé du TITRE (souvent les noms des parties au litige).

    Args:
        query: mot-clé ou nom de partie (ex: "Google Spain", "Schrems").
        page_size: nombre de résultats (défaut 10, max 50).

    Note : comme pour rechercher_legislation_ue(), cette recherche porte
    sur le titre, pas sur le texte intégral de l'arrêt.

    Exemple:
        - rechercher_jurisprudence_cjue("Schrems")
    """
    page_size = max(1, min(page_size, 50))
    try:
        response = await eurlex.search_case_law_by_title(query, limit=page_size)
        return fmt.format_eurlex_results(response, "CJUE (jurisprudence)")
    except eurlex.EurlexAPIError as e:
        return f"Erreur : {e}"


@mcp.tool()
async def get_arret_cjue(celex: str) -> str:
    """
    Récupère le titre, la date et le lien officiel d'un arrêt CJUE via son
    numéro CELEX (les numéros d'arrêts CJUE commencent typiquement par "6").

    Args:
        celex: numéro CELEX de l'arrêt (ex: "62019CJ0311").
    """
    try:
        response = await eurlex.get_by_celex(celex)
        return fmt.format_eurlex_results(response, f"CJUE — {celex}")
    except eurlex.EurlexAPIError as e:
        return f"Erreur : {e}"


# ═══════════════════════════ CEDH (HUDOC) ═══════════════════════════

@mcp.tool()
async def rechercher_cedh(query: str, page_size: int = 10, langue: str = "fr") -> str:
    """
    Recherche plein texte dans les arrêts et décisions de la Cour
    européenne des droits de l'homme (CEDH) via HUDOC.

    Args:
        query: mots-clés ; mettre les expressions exactes entre guillemets.
        page_size: nombre de résultats (défaut 10, max 50).
        langue: "fr" (défaut), "en", ou "" pour toutes les langues.

    Exemple:
        - rechercher_cedh("droit au respect de la vie privée")
    """
    page_size = max(1, min(page_size, 50))
    try:
        response = await hudoc.search_decisions(query, start=0, length=page_size, langue=langue)
        return fmt.format_hudoc_results(response)
    except hudoc.HudocAPIError as e:
        return f"Erreur : {e}"


# ═══════════════════════════ TEXTE INTÉGRAL, LIENS, VEILLE ═══════════════════════════

@mcp.tool()
async def get_texte_integral_ue(celex: str, article: str = "", debut: int = 0, langue: str = "fr") -> str:
    """
    Texte intégral d'un acte de l'UE ou d'un arrêt de la CJUE.

    Args:
        celex: numéro CELEX (ex: "32016R0679", "62019CJ0311").
        article: numéro d'article pour ne lire que celui-ci (ex: "17").
        debut: position de départ pour lire la suite d'un texte long.
        langue: "fr" (défaut) ou "en".
    """
    try:
        texte = html_en_texte(await eurlex.get_full_text_html(celex, langue))
    except eurlex.EurlexAPIError as e:
        return f"Erreur : {e}"
    if article:
        extrait = extraire_article(texte, article)
        if extrait is None:
            return f"Article {article} introuvable dans {celex}. Rappelez l'outil sans 'article'."
        return paginer(extrait, debut)
    return paginer(texte, debut)


@mcp.tool()
async def get_liens_ue(celex: str, inclure_citations: bool = False) -> str:
    """
    Liens d'un texte de l'UE : modifications, abrogations, rectificatifs, bases
    juridiques, versions consolidées, arrêts interprétatifs.

    Args:
        celex: numéro CELEX.
        inclure_citations: ajouter les textes cités et citants (liste longue).
    """
    try:
        liens = await eurlex.get_relations(celex, inclure_citations)
    except eurlex.EurlexAPIError as e:
        return f"Erreur : {e}"
    return fmt.format_liens_ue(celex, liens)


@mcp.tool()
async def nouveautes_ue(depuis: str, jurisprudence: bool = False, page_size: int = 20) -> str:
    """
    Veille UE : textes (ou arrêts CJUE) datés à partir d'un jour donné.

    Args:
        depuis: date AAAA-MM-JJ.
        jurisprudence: True pour la CJUE, False pour la législation.
        page_size: nombre de résultats (défaut 20, max 100).
    """
    try:
        response = await eurlex.get_recent(depuis, jurisprudence, max(1, min(page_size, 100)))
    except eurlex.EurlexAPIError as e:
        return f"Erreur : {e}"
    return fmt.format_eurlex_results(response, "nouveautés UE")


@mcp.tool()
async def rechercher_texte_integral_ue(query: str, page: int = 1, page_size: int = 10, langue: str = "fr") -> str:
    """
    Recherche dans le CONTENU des textes de l'UE (webservice EUR-Lex, identifiants requis).

    Args:
        query: mots-clés (expressions exactes entre guillemets) ou requête experte
            EUR-Lex, ex: TI ~ "intelligence artificielle" AND DD >= 01/01/2024
        page: numéro de page.
        page_size: résultats par page (défaut 10, max 100).
        langue: "fr" (défaut) ou "en".
    """
    try:
        return await eurlex_ws.rechercher(query, max(1, page), max(1, min(page_size, 100)), langue)
    except eurlex_ws.EurlexWSError as e:
        return f"Erreur : {e}"


@mcp.tool()
async def get_arret_cedh(itemid: str, debut: int = 0) -> str:
    """
    Texte intégral d'un arrêt ou d'une décision CEDH.

    Args:
        itemid: identifiant HUDOC (ex: "001-210884"), donné par rechercher_cedh().
        debut: position de départ pour lire la suite d'un texte long.
    """
    try:
        html = await hudoc.get_body_html(itemid)
    except hudoc.HudocAPIError as e:
        return f"Erreur : {e}"
    return paginer(html_en_texte(html), debut) + "\n\n© ECHR-CEDH (source : HUDOC)"


@mcp.tool()
async def nouveautes_cedh(depuis: str, query: str = "", page_size: int = 20, langue: str = "fr") -> str:
    """
    Veille CEDH : arrêts et décisions rendus à partir d'un jour donné.

    Args:
        depuis: date AAAA-MM-JJ.
        query: mots-clés facultatifs pour filtrer.
        page_size: nombre de résultats (défaut 20, max 50).
        langue: "fr" (défaut), "en", ou "" pour toutes les langues.
    """
    try:
        response = await hudoc.get_recent(depuis, query, max(1, min(page_size, 50)), langue)
    except hudoc.HudocAPIError as e:
        return f"Erreur : {e}"
    return fmt.format_hudoc_results(response)


# ═══════════════════════════ POINT D'ENTRÉE ═══════════════════════════

def chemin_mcp() -> str:
    """Chemin du serveur : /mcp, ou /<secret>/mcp si MCP_PATH_SECRET est défini."""
    secret = os.environ.get("MCP_PATH_SECRET", "").strip().strip("/")
    if not secret:
        return "/mcp"
    if len(secret) < 24:
        raise SystemExit("MCP_PATH_SECRET trop court : 24 caractères au minimum.")
    return f"/{secret}/mcp"


@mcp.custom_route("/", methods=["GET"])
async def sante(request: Request) -> PlainTextResponse:
    return PlainTextResponse("ok")


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 8000))
    mcp.run(transport="http", host="0.0.0.0", port=port, path=chemin_mcp())
