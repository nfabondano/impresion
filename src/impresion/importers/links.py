"""Enlaces públicos de mazos. Una entrada por sitio; cada una es independiente de las demás.

Solo se consultan direcciones construidas aquí a partir del identificador, nunca el enlace tal como llega.
Los sitios que bloquean lecturas automáticas no se fuerzan: se explica cómo exportar la lista.
"""

import html
import re
from collections.abc import Callable

import requests

from impresion.importers.decks import OUTSIDE, Deck, Line, read
from proxies.importers import archidekt, moxfield
from proxies.importers.base import USER_AGENT, InvalidInputError, UpstreamError

LINK = re.compile(r"^(?:https?://)?(?:[a-z0-9-]+\.)+[a-z]{2,}(?:/\S*)?$", re.I)
MAX_BYTES = 5_000_000


def fetch(http: requests.Session, site: str, url: str) -> requests.Response:
    try:
        r = http.get(url, headers={"User-Agent": USER_AGENT, "Accept": "*/*"}, timeout=30)
    except requests.RequestException as exc:
        raise UpstreamError(f"{site} no respondió. Revisa la conexión o pega la lista exportada.") from exc
    if r.status_code == 404:
        raise UpstreamError(f"{site} no tiene ese mazo, o es privado. Hazlo público o pega la lista.", 404)
    if r.status_code != 200:
        raise UpstreamError(f"{site} no permitió leer el mazo ({r.status_code}). Exporta la lista y pégala aquí.")
    if len(r.content) > MAX_BYTES:
        raise UpstreamError(f"La respuesta de {site} es demasiado grande.")
    return r


def plain_list(http: requests.Session, site: str, url: str) -> Deck:
    r = fetch(http, site, url)
    if "html" in r.headers.get("Content-Type", "").lower():
        raise UpstreamError(f"{site} no entregó la lista. El mazo puede ser privado: expórtalo y pégalo aquí.")
    try:
        text = r.content.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = r.content.decode("latin-1")
    return read(text)


def from_archidekt(key: str, http: requests.Session) -> Deck:
    data = archidekt.fetch_deck(int(key), http)
    kinds = {c["name"].lower(): c for c in data.get("categories") or []}
    deck = Deck("Archidekt", title=data.get("name") or "")
    for n, entry in enumerate(data.get("cards") or [], 1):
        if entry.get("deletedAt"):
            continue
        card, categories = entry["card"], entry.get("categories") or []
        out = any(
            c.lower() in OUTSIDE
            or (c.lower() != "sideboard" and not kinds.get(c.lower(), {}).get("includedInDeck", True))
            for c in categories
        )
        label = str(entry.get("label") or "").rsplit(",", 1)[0].strip()
        section = "Sideboard" if any(c.lower() == "sideboard" for c in categories) else ""
        deck.lines.append(
            Line(
                int(entry["quantity"]),
                card["oracleCard"]["name"],
                id=card.get("uid") or "",
                categories=categories,
                section=section,
                label=label,
                outside=out,
                n=n,
            )
        )
    first = [name for name, c in kinds.items() if c.get("isPremier")]
    deck.lines.sort(key=lambda x: not any(c.lower() in first for c in x.categories))
    return deck


def from_moxfield(key: str, http: requests.Session) -> Deck:
    data = moxfield.fetch_deck(key, http)
    every = moxfield.MoxfieldInput(ref=key, include_maybeboard=True, include_sideboard=True)
    deck = Deck("Moxfield", title=data.get("name") or "")
    titles = {
        "commanders": "Commander",
        "companions": "Companion",
        "sideboard": "Sideboard",
        "maybeboard": "Maybeboard",
    }
    for n, (board, entry) in enumerate(moxfield.deck_entries(data, every), 1):
        card = entry["card"]
        section = titles.get(board, "")
        deck.lines.append(
            Line(
                int(entry["quantity"]),
                card.get("name") or "",
                str(card.get("set") or "").lower(),
                str(card.get("cn") or ""),
                card.get("scryfall_id") or "",
                section=section,
                categories=[section] if section else [],
                outside=board == "maybeboard",
                n=n,
            )
        )
    return deck


def from_edhrec(key: str, http: requests.Session) -> Deck:
    url = f"https://json.edhrec.com/pages/average-decks/{key}.json"
    data = fetch(http, "EDHREC", url).json()
    deck = Deck("EDHREC", title=str(data.get("header") or key.replace("-", " ").title()))
    source = data.get("deck") or {}
    groups = [("Commander", source.get("commander_v2") or []), *(source.get("cards") or {}).items()]
    for section, cards in groups:
        for name, qty in cards:
            deck.lines.append(Line(int(qty), name, section=section, categories=[section], n=len(deck.lines) + 1))
    if not deck.lines:
        raise UpstreamError("EDHREC cambió su formato. Usa su botón de copiar lista y pégala aquí.")
    return deck


def from_deckstats(key: str, http: requests.Session) -> Deck:
    owner, number = key.split("/")
    url = f"https://deckstats.net/api.php?action=get_deck&id_type=saved&owner_id={owner}&id={number}&response_type=list"
    data = fetch(http, "Deckstats", url).json()
    if not data.get("success") or not data.get("list"):
        raise UpstreamError("Deckstats no tiene ese mazo, o es privado. Expórtalo y pégalo aquí.", 404)
    return read(html.unescape(data["list"]))


def download(site: str, url: str) -> Callable[[str, requests.Session], Deck]:
    return lambda key, http: plain_list(http, site, url.format(key))


Reader = Callable[[str, requests.Session], Deck]
# sitio, patrón con el identificador, lector
SITES: list[tuple[str, str, Reader]] = [
    ("Archidekt", r"archidekt\.com/(?:api/)?decks/(\d+)", from_archidekt),
    ("Moxfield", r"moxfield\.com/decks/([\w-]+)", from_moxfield),
    (
        "MTGGoldfish",
        r"mtggoldfish\.com/deck/(?:download/|visual/|arena_download/)?(\d+)",
        download("MTGGoldfish", "https://www.mtggoldfish.com/deck/download/{}"),
    ),
    ("MTGTop8", r"mtgtop8\.com/\S*[?&]d=(\d+)", download("MTGTop8", "https://www.mtgtop8.com/mtgo?d={}")),
    ("EDHREC", r"edhrec\.com/average-decks/([a-z0-9-]+(?:/[a-z0-9-]+)?)", from_edhrec),
    (
        "CubeCobra",
        r"cubecobra\.com/cube/(?:overview|list|playtest|analysis|about|api/cubelist|download/\w+)/([\w-]+)",
        download("CubeCobra", "https://cubecobra.com/cube/api/cubelist/{}"),
    ),
    (
        "AetherHub",
        r"aetherhub\.com/deck/(?:public/|\w+/)?(?:[\w%-]*?-)?(\d+)(?:[/?#]|$)",
        download("AetherHub", "https://aetherhub.com/Deck/MtgoDeckExport/{}"),
    ),
    ("Deckstats", r"deckstats\.net/decks/(\d+/\d+)", from_deckstats),
]
PASTE = "Exporta la lista en esa página y pégala o suelta aquí el archivo."
BLOCKED = {
    "tappedout.net": f"TappedOut no permite leer mazos desde otras aplicaciones. {PASTE}",
    "scryfall.com": f"Scryfall no permite leer sus mazos desde otras aplicaciones. {PASTE}",
    "mtgdecks.net": f"MTGDecks no permite leer mazos desde otras aplicaciones. {PASTE}",
    "manabox.app": "ManaBox no publica listas legibles por enlace. Usa Exportar → CSV en ManaBox y suelta el archivo.",
    "archidekt.com": "Ese enlace de Archidekt no es de un mazo. Abre el mazo y copia su dirección.",
    "moxfield.com": "Ese enlace de Moxfield no es de un mazo. Abre el mazo y copia su dirección.",
    "mtggoldfish.com": f"Abre un mazo concreto de MTGGoldfish, no el arquetipo, y copia su dirección. {PASTE}",
    "mtgtop8.com": "Abre un mazo concreto de MTGTop8 y copia su dirección: debe incluir «d=» y un número.",
    "edhrec.com": "De EDHREC se lee el mazo promedio. Abre «Average Deck» y copia esa dirección.",
    "cubecobra.com": "Abre la lista del cubo en CubeCobra y copia esa dirección.",
    "aetherhub.com": f"Abre un mazo concreto de AetherHub y copia su dirección. {PASTE}",
    "deckstats.net": f"Abre un mazo concreto de Deckstats y copia su dirección. {PASTE}",
}


def is_link(text: str) -> bool:
    return bool(LINK.match(text.strip()))


def read_link(url: str, http: requests.Session) -> Deck | None:
    """Mazo del enlace, o None si no es de un sitio de mazos y puede ser una imagen."""
    url = url.strip()
    clean = re.sub(r"^https?://", "", url, flags=re.I)
    host = clean.split("/")[0].split(":")[0].lower()
    for name, pattern, reader in SITES:
        if found := re.match(r"(?:www\.|m\.)?" + pattern, clean, re.I):
            deck = reader(found[1].lower() if name == "EDHREC" else found[1], http)
            deck.kind = name
            return deck
    for site, message in BLOCKED.items():
        if (host == site or host.endswith("." + site)) and not host.startswith(("cards.", "c1.")):
            raise InvalidInputError(message)
    return None
