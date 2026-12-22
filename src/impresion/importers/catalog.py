"""Consultas agrupadas, caché local de ediciones y pausa global al recibir 429."""

import json
import threading
import time
from collections.abc import Callable
from functools import partial
from typing import Any

from impresion.storage.archive import Archive
from proxies.scryfall import API, HEADERS, ScryfallClient, ScryfallError

ALIASES = {"the dead marshes": "Urborg, Tomb of Yawgmoth", "urborg": "Urborg, Tomb of Yawgmoth"}


class Catalog(ScryfallClient):
    def __init__(self, db: Archive, session: Any = None) -> None:
        super().__init__(session, intervals={"api": 0.13})
        self.db = db
        self.gate = threading.Lock()
        self.until = 0.0
        self.session.hooks["response"].append(self.check)

    def check(self, response: Any, *args: Any, **kwargs: Any) -> None:
        if response.status_code == 429:
            wait = response.headers.get("Retry-After", "")
            self.until = time.monotonic() + max(60, int(wait) if wait.isdigit() else 60)
            raise ScryfallError("Límite de consultas. Espera un minuto o usa tus archivos.")

    def _throttle(self, kind: str) -> None:
        with self.gate:
            if time.monotonic() < self.until:
                raise ScryfallError("Consultas en pausa por límite de Scryfall.")
            if kind == "collection":
                super()._throttle(kind)
            super()._throttle("image" if kind == "image" else "api")

    def cached(self, key: str, fn: Callable[[], Any]) -> Any:
        found = self.db.get("catalog", key, {})
        if found and time.time() - found["time"] < 86400:
            return found["data"]
        try:
            result = fn()
        except OSError:
            if found:
                return found["data"]
            raise ScryfallError("Sin conexión. Abre un proyecto guardado.") from None
        self.db.save("catalog", key, dict(time=time.time(), data=result))
        return result

    def card(self, scryfall_id: str) -> Any:
        return self.cached(scryfall_id, lambda: super(Catalog, self).card(scryfall_id))

    def collection(self, identifiers: list[dict[str, str]]) -> Any:
        return self.cached(
            json.dumps(identifiers, sort_keys=True), lambda: super(Catalog, self).collection(identifiers)
        )

    def autocomplete(self, q: str) -> Any:
        return self.cached("auto:" + q, lambda: super(Catalog, self).autocomplete(q))

    def prints(self, name: str, lang: str = "any") -> Any:
        """Ediciones por nombre exacto. Con un idioma concreto la consulta es mucho más corta."""
        query = f'!"{ALIASES.get(name.strip().lower(), name)}"' + (f" lang:{lang}" if lang != "any" else "")
        return self.cached("prints:" + query, lambda: self.search(query))

    def sets(self) -> Any:
        """{nombre de edición: código} para los CSV que solo traen el nombre."""

        def fetch() -> dict[str, str]:
            self._throttle("api")
            r = self.session.get(API + "/sets", headers=HEADERS, timeout=30)
            if r.status_code != 200:
                raise ScryfallError(f"Scryfall devolvió HTTP {r.status_code}")
            return {" ".join(s["name"].casefold().split()): s["code"] for s in r.json()["data"]}

        return self.cached("sets", fetch)

    def newest(self, names: list[str]) -> list[dict[str, Any]]:
        """La edición normal más reciente de cada carta: inglés, papel, alta resolución y marco corriente."""
        cards: list[dict[str, Any]] = []
        normal = "lang:en game:paper is:hires -is:promo -is:fullart -border:borderless -is:showcase -is:extendedart"
        for i in range(0, len(names), 12):
            batch = names[i : i + 12]
            exact = " or ".join('!"' + n.replace('"', "") + '"' for n in batch)
            query = f"({exact}) {normal} prefer:newest"
            cards += self.cached("newest:" + query, partial(self.search, query, unique="cards"))
        return cards

    def search(self, query: str, unique: str = "prints") -> list[dict[str, Any]]:
        params: dict[str, Any] = {
            "q": query,
            "unique": unique,
            "order": "released" if unique == "prints" else "name",
            "dir": "desc" if unique == "prints" else "asc",
            "include_extras": "true",
            "include_multilingual": "true",
        }
        cards: list[dict[str, Any]] = []
        while True:
            self._throttle("api")
            r = self.session.get(API + "/cards/search", headers=HEADERS, params=params, timeout=30)
            if r.status_code == 404:
                break
            if r.status_code != 200:
                raise ScryfallError(f"Scryfall devolvió HTTP {r.status_code}")
            page = r.json()
            cards.extend(page["data"])
            if not page.get("has_more"):
                break
            params["page"] = int(params.get("page", 1)) + 1
        return sorted(
            cards,
            key=lambda c: (c.get("lang") != "en", c.get("image_status") != "highres_scan", c.get("digital", False)),
        )
