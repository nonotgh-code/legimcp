"""Utilitaires communs : HTML -> texte brut, découpage en pages."""

import re
from html.parser import HTMLParser

TAILLE_PAGE = 20000  # caractères renvoyés par appel


class _Extracteur(HTMLParser):
    BLOCS = {"p", "div", "tr", "li", "br", "h1", "h2", "h3", "h4", "h5", "table"}
    IGNORES = {"script", "style", "head"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.morceaux, self._ignore = [], 0

    def handle_starttag(self, tag, attrs):
        if tag in self.IGNORES:
            self._ignore += 1
        elif tag in self.BLOCS:
            self.morceaux.append("\n")

    def handle_endtag(self, tag):
        if tag in self.IGNORES:
            self._ignore = max(0, self._ignore - 1)
        elif tag in self.BLOCS:
            self.morceaux.append("\n")

    def handle_data(self, data):
        if not self._ignore:
            # les retours à la ligne du code source ne sont pas des paragraphes
            self.morceaux.append(re.sub(r"\s+", " ", data))


def html_en_texte(html: str) -> str:
    parser = _Extracteur()
    parser.feed(html)
    lignes = (re.sub(r"[ \t\xa0]+", " ", l).strip() for l in "".join(parser.morceaux).split("\n"))
    return "\n".join(l for l in lignes if l)


def extraire_article(texte: str, numero: str) -> str | None:
    """Isole un article d'un acte de l'UE (titres « Article 5 » / « Article premier »)."""
    numero = numero.strip().lower()
    if numero in ("1", "1er"):
        numero = r"(?:premier|1(?:er)?)"
    else:
        numero = re.escape(numero)
    debut = re.search(rf"(?im)^article\s+{numero}$", texte)
    if not debut:
        return None
    fin = re.compile(r"(?im)^(?:article\s+(?:premier|\d+(?:\s*(?:bis|ter|quater))?[a-z]?)|annexe(?:\s+[ivx]+)?)$")
    suivant = fin.search(texte, debut.end())
    return texte[debut.start(): suivant.start() if suivant else len(texte)].strip()


def paginer(texte: str, debut: int = 0) -> str:
    debut = max(0, debut)
    extrait = texte[debut: debut + TAILLE_PAGE]
    if not extrait:
        return f"Aucun texte à la position {debut} (longueur totale : {len(texte)})."
    suite = debut + len(extrait)
    if suite < len(texte):
        extrait += f"\n\n[... suite : rappelez l'outil avec debut={suite} (total {len(texte)} caractères)]"
    return extrait
