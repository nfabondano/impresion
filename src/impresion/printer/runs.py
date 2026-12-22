"""Registrar la intención ANTES de lp. Nunca reenviar automáticamente si falta el acuse."""

from subprocess import SubprocessError
from time import time
from uuid import uuid4

from impresion.domain.profiles import Profile
from impresion.domain.studio import version
from impresion.layout.cards import intersects, render
from impresion.pricing.costs import Rates
from impresion.printer.device import Cups, Record, Simulator, tray
from impresion.printer.direct import Direct
from impresion.storage.archive import Archive
from impresora.ipp import IppError
from proxies.store import ImageStore, ProjectRepo

Device = Cups | Simulator | Direct
UNCERTAIN = {"Revisar", "Cancelada", "Incompleta"}
ERRORS = (ValueError, OSError, SubprocessError, IppError)


def inspect(device: Device, profile: Profile) -> Record:
    try:
        return device.inspect(profile)
    except ERRORS:
        return dict(
            ready=False,
            paper=False,
            registered=False,
            tray=tray(profile, []),
            simulated=device.simulated,
            direct=isinstance(device, Direct),
            message="Sin conexión con la impresora. Comprueba que esté encendida y en la misma red.",
            markers=[],
            rotation="",
        )


class Queue:
    def __init__(self, db: Archive, device: Device, repo: ProjectRepo, store: ImageStore) -> None:
        self.db, self.device, self.repo, self.store = db, device, repo, store

    def current(self) -> Record | None:
        return next(
            (
                r
                for r in self.db.all("run")
                if r["state"] not in ("Terminada", "Confirmada", "Cerrada") and r["simulated"] == self.device.simulated
            ),
            None,
        )

    def save(self, r: Record) -> Record:
        r["updated"] = time()
        return self.db.save("run", r["id"], r)

    def inspect(self, profile: Profile) -> Record:
        """Estado de la impresora. El papel ya confirmado no se vuelve a preguntar mientras el panel no cambie."""
        info = inspect(self.device, profile)
        tray = info["tray"]
        known = self.db.get("settings", "paper-" + profile.slot, {})
        info["confirmed"] = not info["paper"] and known == dict(needs=tray["needs"], panel=tray["panel"])
        info["paper"] = info["paper"] or info["confirmed"]
        return info

    def remember(self, profile: Profile) -> None:
        tray = inspect(self.device, profile)["tray"]
        if not tray["match"]:
            self.db.save("settings", "paper-" + profile.slot, dict(needs=tray["needs"], panel=tray["panel"]))

    def guard(self, profile: Profile, confirmed: bool) -> None:
        info = self.inspect(profile)
        if not info["ready"]:
            raise ValueError(info["message"])
        if not info["paper"] and not confirmed:
            tray = info["tray"]
            raise ValueError(f"Confirma que hay {tray['needs']} en {tray['name']} antes de imprimir.")

    def start(self, key: str, approved: bool, checked: bool = False, repeat: str | None = None) -> Record:
        with self.db.lock:
            snap = self.db.get("snapshot", key)
            if not approved:
                raise ValueError("Confirma la impresión en la vista previa.")
            previous = [
                r for r in self.db.all("run") if r["snapshot"] == key and r["simulated"] == self.device.simulated
            ]
            if previous and repeat != previous[0]["id"]:
                return previous[0]
            if self.current():
                raise ValueError("Hay una tirada activa. Abre el historial.")
            if repeat and (not previous or repeat != previous[0]["id"]):
                raise ValueError("Tirada de referencia inválida.")
            if snap.get("replacement"):
                parent = self.db.get("run", snap["replacement"][0])
                if parent["simulated"] != self.device.simulated:
                    raise ValueError("La hoja pertenece a otro modo de impresión.")
            if snap.get("replacement") and previous:
                raise ValueError("Destino ya utilizado. Revisa la hoja.")
            profile = Profile(**snap["profile"])
            if snap.get("project") and not repeat:
                p = self.repo.load(snap["project"])
                current = version(self.db, p, snap.get("back"), snap.get("paper", "glossy"), snap.get("side"))
                if current != snap["revision"]:
                    raise ValueError("Cambió el proyecto o la calibración. Actualiza la vista previa.")
            if (snap.get("review") or snap.get("replacement")) and not checked:
                raise ValueError("Revisa las esquinas y la orientación antes de imprimir.")
            self.guard(profile, checked)
            if checked:
                self.remember(profile)
            for sheet in snap["sheets"]:
                self.db.read(snap, sheet["n"])
            if snap.get("replacement"):
                target = snap["replacement"]
                if any(
                    r.get("target") == target and r["simulated"] == self.device.simulated for r in self.db.all("run")
                ):
                    raise ValueError("Ya se usó este destino.")
            r = dict(
                id=uuid4().hex,
                snapshot=key,
                title=snap["title"],
                profile=snap["profile"],
                created=time(),
                checked=checked,
                simulated=self.device.simulated,
                state="En curso",
                paused=False,
                rates=self.db.get("settings", "rates", Rates().model_dump()),
                target=snap.get("replacement"),
                sheets=[dict(n=s["n"], state="Preparada", attempts=[], pages=s["pages"]) for s in snap["sheets"]],
            )
            return self.save(r)

    def tick(self) -> None:
        with self.db.lock:
            r = self.current()
            if r is None:
                return
            sheet = next((s for s in r["sheets"] if s["state"] != "Terminada"), None)
            if not sheet:
                r["state"] = "Terminada"
                self.save(r)
                return
            state = sheet["state"]
            profile = Profile(**r["profile"])
            if state == "Revisar" and self.settled(profile, sheet):
                state = sheet["state"]
            if state in UNCERTAIN or (r["paused"] and state == "Preparada"):
                return
            if state == "Preparada":
                try:
                    self.guard(profile, r["checked"])
                    data = self.db.read(self.db.get("snapshot", r["snapshot"]), sheet["n"])
                except ERRORS as exc:
                    r["state"] = str(exc)
                    self.save(r)
                    return
                idx = len(sheet["attempts"]) + 1
                a = dict(
                    n=sheet["n"],
                    index=idx,
                    title=f"IMP-{r['id'][:12]}-{sheet['n']}-{idx}",
                    cups=None,
                    epson=[],
                    started=time(),
                    polls=0,
                    progress=time(),
                )
                sheet["attempts"].append(a)
                sheet["state"] = "Enviando"
                r["state"] = "En curso"
                self.save(r)
                try:
                    a["cups"] = self.device.submit(profile, a["title"], data)
                    sheet["state"] = "Enviada"
                except ERRORS:
                    sheet["state"] = "Revisar"
            else:
                a = sheet["attempts"][-1]
                a["polls"] += 1
                try:
                    status, ids, copies = self.device.poll(profile, a)
                    if set(ids) - set(a["epson"]) or copies > a.get("copies", 0):
                        a["progress"] = time()
                    a["epson"] = sorted(set(a["epson"] + ids))
                    a["copies"] = max(a.get("copies", 0), copies)
                    if status == "Imprimiendo" and time() - a["progress"] > 420:
                        status = "Sin avance"
                    sheet["state"] = status
                    if status == "Terminada":
                        a["ended"] = time()
                except ERRORS:
                    sheet["state"] = "Sin comunicación"
            a["state"] = sheet["state"]
            if sheet["state"] in UNCERTAIN:
                r["state"] = "Requiere revisión"
            elif all(s["state"] == "Terminada" for s in r["sheets"]):
                r["state"] = "Terminada"
            else:
                r["state"] = "Pausada" if r["paused"] else "En curso"
            self.save(r)

    def settled(self, profile: Profile, sheet: Record) -> bool:
        """Una hoja en duda se cierra sola si la impresora confirma después que la terminó. Nunca se reenvía."""
        try:
            state, ids, _ = self.device.poll(profile, sheet["attempts"][-1])
        except ERRORS:
            return False
        if state != "Terminada" or not ids:
            return False
        sheet["state"] = "Enviada"  # el paso normal registra el final con sus datos
        return True

    def change(self, key: str, action: str, n: int | None = None, decision: str | None = None) -> Record:
        with self.db.lock:
            r = self.db.get("run", key)
            if r["simulated"] != self.device.simulated:
                raise ValueError("Abre el modo original de esta tirada.")
            active = self.current()
            if active and active["id"] != key:
                raise ValueError("Otra tirada activa.")
            if action in ("pause", "resume"):
                if not active:
                    raise ValueError("La tirada ya terminó.")
                r["paused"] = action == "pause"
                r["state"] = "Pausada" if r["paused"] else "En curso"
            elif action == "confirm" and r["state"] == "Terminada":
                r["state"] = "Confirmada"
                self.db.forget(r["snapshot"])
            elif action == "close":
                if any(s["state"] not in UNCERTAIN | {"Terminada", "Preparada"} for s in r["sheets"]):
                    raise ValueError("Espera a que termine la hoja activa.")
                r["state"] = "Cerrada"
                self.db.forget(r["snapshot"])
            elif action == "recover" and n and 1 <= n <= len(r["sheets"]):
                s = r["sheets"][n - 1]
                if s["state"] == "Terminada" and decision == "incomplete" and r["state"] != "Confirmada":
                    s["state"] = "Incompleta"
                    r["state"] = "Requiere revisión"
                elif s["state"] in UNCERTAIN | {"Sin comunicación", "Sin avance"} and decision in ("retry", "accept"):
                    profile = Profile(**r["profile"])
                    self.guard(profile, r["checked"])
                    a = s["attempts"][-1]
                    try:
                        state, ids, _ = self.device.poll(profile, a)
                    except ERRORS as exc:
                        raise ValueError("No hay comunicación. Comprueba el panel antes de continuar.") from exc
                    a["epson"] = sorted(set(a["epson"] + ids))
                    if state in ("Imprimiendo", "Esperando papel", "Sin avance"):
                        raise ValueError("Hay un intento activo. Espera antes de repetir.")
                    s["state"] = "Preparada" if decision == "retry" else "Terminada"
                    r["state"] = "Pausada" if r["paused"] else "En curso"
                else:
                    raise ValueError("No se puede repetir una hoja activa.")
            else:
                raise ValueError("Acción no disponible.")
            return self.save(r)

    def replace(self, key: str, n: int, source: int, dest: int, origin: int | None = None) -> Record:
        with self.db.lock:
            r = self.db.get("run", key)
            snap = self.db.get("snapshot", r["snapshot"])
            if (
                r["simulated"] != self.device.simulated
                or snap.get("replacement")
                or r["state"] not in ("Terminada", "Confirmada")
            ):
                raise ValueError("Selecciona una tirada original terminada.")
            if not 1 <= n <= len(snap["sheets"]) or not 1 <= (origin or n) <= len(snap["sheets"]):
                raise ValueError("Hoja desconocida.")
            slots = snap["sheets"][n - 1]["slots"]
            originals = snap["sheets"][(origin or n) - 1]["slots"]
            if not 0 <= dest < len(slots) or not 0 <= source < len(originals):
                raise ValueError("Casilla desconocida.")
            item = originals[source]
            target = slots[dest]
            if "sha" not in item or item["card"] != target["card"]:
                raise ValueError("Formato incompatible.")
            for s in slots:
                if "sha" in s and intersects(s, target):
                    raise ValueError("Se superpone con " + s["name"])
            slot = dict(item, **target)
            profile = Profile(**snap["profile"])
            data = render(self.store, profile, [slot], cut=False)
            return self.db.snapshot(
                profile, "Reposición · " + item["name"], [(data, [slot])], [], replacement=[key, n, dest], before=slots
            )
