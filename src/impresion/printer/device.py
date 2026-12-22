"""Adaptadores intercambiables. Único punto de envío físico del estudio."""

import os
import re
import subprocess
from dataclasses import asdict
from time import time
from typing import Any

from impresion.domain.profiles import SIZES as PAGES
from impresion.domain.profiles import Profile
from impresora import ipp
from impresora.config import load_config

Record = dict[str, Any]


def options(profile: Profile) -> dict[str, str]:
    return {
        "PageSize": profile.page,
        "media": profile.page,
        "InputSlot": profile.slot,
        "MediaType": profile.media,
        "Ink": "COLOR" if profile.color else "MONO",
        "print-color-mode": "color" if profile.color else "monochrome",
        "print-scaling": "none",
        "number-up": "1",
        "sides": "two-sided-long-edge" if profile.duplex else "one-sided",
        "Duplex": "DuplexNoTumble" if profile.duplex else "None",
        "outputorder": "normal",
        "Resolution": f"{profile.dpi}dpi",
    }


def command(*args: str, data: bytes | None = None) -> str:
    result = subprocess.run(args, input=data, capture_output=True, timeout=30, env={**os.environ, "LC_ALL": "C"})
    if result.returncode:
        raise ValueError(f"No se pudo usar {args[0]}. Comprueba CUPS y ambas colas.")
    return result.stdout.decode(errors="replace")


def jobs(uri: str, which: str) -> list[Record]:
    query = ipp._GET_COMPLETED.replace("which-jobs completed", "which-jobs " + which).replace(
        "job-id,job-state,time-at-completed", "job-id,job-name,job-state,job-media-sheets-completed,time-at-completed"
    )
    # Sin el nombre de quien pregunta, CUPS oculta el título de los trabajos.
    who = "  ATTR name requesting-user-name $user\n"
    query = query.replace("  ATTR keyword which-jobs", who + "  ATTR keyword which-jobs")
    return [j for j in ipp.run_ipptool(uri, query) if "job-id" in j]


SOURCES = {
    "RearPaperFeed": ("Alimentador posterior", ("rear", "rear-feed", "RearPaperFeed")),
    "Cassette2": ("Bandeja 2", ("tray-2", "main", "Cassette2")),
}
SIZES = {(21000, 29700): "A4", (21590, 27940): "Carta", (10160, 15240): "10 × 15 cm", (21590, 35560): "Oficio"}
KINDS = {"stationery": "papel normal", "plain": "papel normal"}
NEEDS = {"plain": "papel normal", "glossy": "fotográfico brillante", "matte": "fotográfico mate"}


def entries(slot: str, media: Any) -> list[tuple[Any, Any, str]]:
    """Papel que el panel de la Epson tiene registrado para una entrada física."""
    found = []
    for entry in media if isinstance(media, list) else [media]:
        if not isinstance(entry, dict) or entry.get("media-source") not in SOURCES[slot][1]:
            continue
        size = entry.get("media-size", {})
        if isinstance(size, dict):
            found.append((size.get("x-dimension"), size.get("y-dimension"), str(entry.get("media-type", ""))))
    return found


def photo_name(kind: str) -> str:
    if "gloss" in kind:
        return NEEDS["glossy"]
    return NEEDS["matte"] if "matte" in kind else kind or "sin tipo"


def paper_name(width: Any, height: Any, kind: str) -> str:
    size = SIZES.get((width, height)) or (
        f"{width / 100:g} × {height / 100:g} mm" if width and height else "Otro tamaño"
    )
    return f"{size} · {KINDS.get(kind) or photo_name(kind)}"


def paper_match(profile: Profile, media: Any) -> bool:
    size = (round(profile.width * 100), round(profile.height * 100))
    return any(
        (w, h) == size
        and (kind in KINDS if profile.kind == "plain" else ("gloss" if profile.kind == "glossy" else "matte") in kind)
        for w, h, kind in entries(profile.slot, media)
    )


def tray(profile: Profile, media: Any) -> Record:
    """Lo que pide el trabajo frente a lo que informa el panel, en palabras del usuario."""
    seen = entries(profile.slot, media)
    return dict(
        name=SOURCES[profile.slot][0],
        needs=f"{PAGES[profile.page][0]} · {NEEDS[profile.kind]}",
        panel=paper_name(*seen[0]) if seen else None,
        match=paper_match(profile, media),
    )


def rotation_soon() -> str:
    try:
        data = command("systemctl", "list-timers", "logrotate.timer", "--no-pager", "--no-legend")
        return data.strip().splitlines()[0][:65] if data.strip() else ""
    except OSError, ValueError, subprocess.TimeoutExpired:
        return ""


def blocker(status: Record, busy: bool) -> str:
    """Motivo por el que no se puede enviar una hoja. El papel registrado se confirma aparte."""
    reasons = " ".join(status["reasons"])
    if "jam" in reasons:
        return "Hay un atasco de papel. Retíralo y revisa el panel."
    if "media-empty" in reasons or "media-needed" in reasons:
        return "La impresora no tiene papel en la entrada."
    if "door-open" in reasons or "cover-open" in reasons:
        return "Hay una tapa abierta."
    if busy or status["state"] == "processing":
        return "La impresora está ocupada con otro trabajo."
    if status["state"] != "idle":
        return "La impresora está detenida. Revisa el panel."
    return ""


def cups_ready() -> bool:
    """Si este equipo tiene las colas de la L8180 que usa el estudio."""
    try:
        return "printer L8180wifi" in command("lpstat", "-p")
    except OSError, ValueError, subprocess.TimeoutExpired:
        return False


class Cups:
    simulated = False

    def uri(self, profile: Profile) -> str:
        uri = ipp.device_uri(profile.queue.split("/")[0]) or load_config().uri
        if not uri:
            raise ValueError("No se pudo identificar el destino IPP de la Epson.")
        return uri

    def inspect(self, profile: Profile) -> Record:
        queues = command("lpstat", "-p")
        if not re.search(rf"^printer {profile.queue.split('/')[0]} (?!disabled)", queues, re.M):
            raise ValueError("Cola no disponible. Comprueba la conexión y el destino.")
        caps = command("lpoptions", "-p", profile.queue, "-l")
        for k, v in options(profile).items():
            if k not in ("PageSize", "InputSlot", "MediaType", "Ink", "Duplex"):
                continue
            line = next((line for line in caps.splitlines() if line.split("/")[0].split(":")[0] == k), "")
            if v not in line.split(":")[-1].replace("*", "").split():
                raise ValueError(f"El controlador no admite {k}={v}.")
        pending = command("lpstat", "-W", "not-completed", "-o").splitlines()
        query = ipp._GET_PRINTER.format(attrs=",".join((*ipp.PRINTER_ATTRS, "media-col-ready")))
        groups = ipp.run_ipptool(self.uri(profile), query)
        status = asdict(ipp.printer_status_from(groups))
        media: Any = next((g["media-col-ready"] for g in groups if "media-col-ready" in g), [])
        busy = any(re.match(r"L8180(?:wifi|hq)?-\d+", j) for j in pending) or bool(
            jobs(self.uri(profile), "not-completed")
        )
        problem = blocker(status, busy)
        info = tray(profile, media)
        return dict(
            status,
            ready=not problem,
            paper=info["match"],
            registered=bool(media),
            tray=info,
            simulated=False,
            rotation=rotation_soon(),
            message=problem or "Disponible",
        )

    def submit(self, profile: Profile, title: str, data: bytes) -> int:
        args = ["lp", "-d", profile.queue, "-n", "1", "-t", title]
        for k, v in options(profile).items():
            args.extend(["-o", f"{k}={v}"])
        reply = command(*args, "-", data=data)
        match = re.search(r"\bL8180(?:wifi)?-(\d+)\b", reply)
        if not match:
            raise ValueError("Sin identificador CUPS. Verifica el panel.")
        return int(match[1])

    def poll(self, profile: Profile, attempt: Record) -> tuple[str, list[int], int]:
        uri = "ipp://localhost/printers/" + profile.queue.split("/")[0]
        title, number = attempt["title"], attempt.get("cups")
        local = [j for which in ("not-completed", "completed") for j in jobs(uri, which)]
        job = next((j for j in local if j["job-id"] == number or j.get("job-name") == title), {})
        device = self.uri(profile)
        printing = [j for j in jobs(device, "not-completed") if j.get("job-name") == title]
        done = [j for j in jobs(device, "completed") if j.get("job-name") == title]
        observed = [j["job-id"] for j in done + printing]
        state = verdict(job.get("job-state"), printing, done, attempt)
        if state == "Imprimiendo":
            reasons = ipp.printer_status(device).reasons
            if any("media-empty" in r or "media-needed" in r for r in reasons):
                state = "Esperando papel"
        return state, observed, job.get("job-media-sheets-completed", 0)


GRACE = 90  # segundos que un trabajo aceptado puede tardar en aparecer en la impresora


def verdict(sent: int | None, printing: list[Record], done: list[Record], attempt: Record) -> str:
    """Estado de una hoja según el equipo (`sent`) y la impresora. Solo una duda real pide mirar el papel."""
    if printing or sent in (3, 4, 5, 6):
        return "Imprimiendo"
    last = done[0].get("job-state") if done else None
    if sent in (7, 8) or last in (7, 8):
        return "Cancelada"
    if last == 9:
        return "Terminada"
    if sent == 9 and attempt.get("epson"):
        return "Terminada"  # se vio en la impresora y ya salió de su historial: la L8180 solo recuerda dos trabajos
    # El equipo entregó la hoja y la impresora aún no la muestra.
    return "Imprimiendo" if time() - attempt.get("started", 0) < GRACE else "Revisar"


class Simulator:
    simulated = True
    scenarios = (
        "normal",
        "desconexion",
        "reinicio",
        "papel",
        "cancelacion",
        "incompleta",
        "comunicacion",
        "sin_avance",
        "papel_distinto",
    )

    def __init__(self, scenario: str = "normal") -> None:
        self.scenario = scenario
        self.sent: list[str] = []

    def inspect(self, profile: Profile) -> Record:
        ready = self.scenario != "desconexion"
        media: list[Record] = []
        if self.scenario == "papel_distinto":
            media = [
                {"media-source": source, "media-type": "stationery", "media-size": {"x-dimension": w, "y-dimension": h}}
                for source, w, h in (("rear", 21590, 27940), ("main", 21000, 29700))
            ]
        info = tray(profile, media)
        if not media:
            info.update(panel=info["needs"], match=True)
        return dict(
            state="idle" if ready else "offline",
            message="Simulador" if ready else "Desconectada",
            ready=ready,
            paper=info["match"],
            registered=True,
            tray=info,
            simulated=True,
            markers=[],
            rotation="",
            scenario=self.scenario,
        )

    def submit(self, profile: Profile, title: str, data: bytes) -> int:
        self.sent.append(title)
        return len(self.sent)

    def poll(self, profile: Profile, attempt: Record) -> tuple[str, list[int], int]:
        step = attempt["polls"]
        first = attempt["n"] * 10 + attempt["index"]
        ids = [first]
        case = self.scenario if attempt["index"] == 1 else "normal"
        if case == "reinicio" and attempt["n"] == 4 and step >= 2:
            return ("Imprimiendo" if step == 2 else "Terminada"), [first, first + 1], 2
        if case in ("comunicacion", "desconexion"):
            raise OSError("Sin conexión")
        if case == "papel" and step <= 2:
            return "Esperando papel", ids, 0
        if case == "sin_avance":
            return "Sin avance", ids, 0
        if step == 1:
            return "Imprimiendo", ids, 0
        return {"cancelacion": "Cancelada", "incompleta": "Incompleta"}.get(case, "Terminada"), ids, 1
