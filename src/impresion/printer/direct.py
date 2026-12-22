"""Impresión por WiFi hablando IPP con la Epson. Sirve igual en Windows, Mac y Linux, sin controlador.

La impresora anuncia AirPrint e IPP: acepta PWG Raster a 360 ppp y elegir bandeja, papel y calidad en cada trabajo.
"""

import ipaddress
import re
import socket
import ssl
import warnings
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict
from hashlib import sha256
from typing import Any

import requests
from requests.adapters import HTTPAdapter
from requests.exceptions import SSLError
from urllib3.exceptions import InsecureRequestWarning

from impresion.domain.profiles import Profile
from impresion.printer import wire
from impresion.printer.device import Record, blocker, tray, verdict
from impresion.storage.archive import Archive
from impresora.ipp import printer_status_from

ASKED = [
    "printer-state", "printer-state-reasons", "printer-make-and-model", "printer-uuid", "printer-info",
    "marker-names", "marker-levels", "marker-colors", "media-col-ready", "document-format-supported",
]  # fmt: skip
SOURCES = {"RearPaperFeed": "rear", "Cassette2": "main"}
RASTER = "image/pwg-raster"
PORT = 631
SECURE: set[str] = set()  # impresoras que exigen conexión cifrada


class Pinned(HTTPAdapter):
    """Solo habla con la impresora que se conectó: exige la huella de su certificado."""

    def __init__(self, pin: str) -> None:
        self.pin = pin
        super().__init__()

    def init_poolmanager(self, *args: Any, **kwargs: Any) -> Any:
        return super().init_poolmanager(*args, assert_fingerprint=self.pin, **kwargs)


def fingerprint(host: str) -> str:
    """Huella del certificado que presenta la impresora, para reconocerla después."""
    context = ssl.create_default_context()
    context.check_hostname = False
    context.verify_mode = ssl.CERT_NONE
    with socket.create_connection((host, PORT), 5) as raw, context.wrap_socket(raw) as secure:
        return sha256(secure.getpeercert(True) or b"").hexdigest()


def web(pin: str | None = None) -> requests.Session:
    http = requests.Session()
    if pin:
        http.mount("https://", Pinned(pin))
    http.trust_env = False  # la impresora está en la red de casa: nunca pasar por un proxy
    return http


def call(
    host: str, body: bytes, data: bytes = b"", timeout: float = 8, pin: str | None = None
) -> tuple[int, list[Record]]:
    """`pin` es la huella guardada; vacía si la impresora se conectó sin cifrado. None: buscar o conectar."""
    target = f"[{host}]" if ":" in host else host
    headers = {"Content-Type": "application/ipp", "Accept": "application/ipp"}

    def post(scheme: str) -> requests.Response:
        with web(pin) as http, warnings.catch_warnings():
            # El certificado lo crea la propia impresora y ninguna autoridad lo firma. En su lugar se comprueba
            # la huella guardada al conectarla (`pin`).
            warnings.simplefilter("ignore", InsecureRequestWarning)
            return http.post(
                f"{scheme}://{target}:{PORT}/ipp/print",
                data=body + data,
                headers=headers,
                timeout=(4, timeout),
                allow_redirects=False,
                verify=False,
            )

    known = pin is None and host in SECURE
    reply = post("https" if pin or known else "http")
    if reply.status_code == 426 and pin is not None:
        raise SSLError("La impresora pide una conexión cifrada y no hay huella guardada.")
    if reply.status_code == 426 and not known:
        # La L8180 responde «426 Upgrade Required» sin cifrado, antes de atender la petición.
        SECURE.add(host)
        reply = post("https")
    if reply.status_code != 200:
        raise OSError(f"La impresora respondió {reply.status_code}.")
    return wire.decode(reply.content)


def uri(host: str) -> str:
    return f"ipp://{f'[{host}]' if ':' in host else host}:{PORT}/ipp/print"


def attributes(host: str, timeout: float = 8, pin: str | None = None) -> Record:
    body = wire.encode(wire.PRINTER, uri(host), [(wire.KEYWORD, "requested-attributes", ASKED)])
    status, groups = call(host, body, timeout=timeout, pin=pin)
    if status >= 0x100:
        raise OSError("La impresora no permitió consultar su estado.")
    out: Record = {}
    for group in groups[1:]:
        out |= group
    return out


def clean_host(text: str) -> str:
    """Dirección local escrita a mano: número, nombre `.local` o nombre sin puntos."""
    host = re.sub(r"^\w+://", "", text.strip()).split("/")[0].removesuffix(f":{PORT}").strip("[]").lower()
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        if re.fullmatch(r"[a-z0-9-]{1,63}(\.local)?", host) and not host.isdigit():
            return host
        raise ValueError("Escribe la dirección que muestra la pantalla de la impresora, con cuatro números.") from None
    if not address.is_private or address.is_unspecified:
        raise ValueError("Esa dirección no es de tu red. Mírala en la pantalla de la impresora.")
    return str(address)


def describe(host: str, timeout: float = 5, pin: str | None = None) -> Record:
    info = attributes(host, timeout, pin)
    formats = info.get("document-format-supported") or []
    return dict(
        host=host,
        name=str(info.get("printer-make-and-model") or info.get("printer-info") or "Impresora"),
        uuid=str(info.get("printer-uuid") or ""),
        ready=RASTER in (formats if isinstance(formats, list) else [formats]),
    )


def own_networks() -> list[ipaddress.IPv4Network]:
    """Redes privadas de este equipo, de 256 direcciones como máximo."""
    found = set()
    for target in ("10.255.255.255", "192.168.255.255", "172.31.255.255", "192.0.2.1"):
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
            try:
                probe.connect((target, 9))  # UDP: elige la interfaz, no envía nada
                found.add(probe.getsockname()[0])
            except OSError:
                continue
    addresses = [ipaddress.ip_address(a) for a in found]
    return [
        ipaddress.IPv4Network(f"{a}/24", strict=False)
        for a in addresses
        if isinstance(a, ipaddress.IPv4Address) and a.is_private and not a.is_loopback
    ]


def search() -> list[Record]:
    """Impresoras de la misma red que responden en el puerto IPP. Tarda unos segundos."""

    def probe(host: str) -> Record | None:
        try:
            with socket.create_connection((host, PORT), 0.7):
                pass
            return describe(host, 4)
        except OSError, ValueError:
            return None

    hosts = [str(h) for network in own_networks() for h in network.hosts()]
    with ThreadPoolExecutor(64) as pool:
        found = [p for p in pool.map(probe, hosts) if p]
    return sorted(found, key=lambda p: ("L8180" not in p["name"], p["name"], p["host"]))


def ticket(profile: Profile, kind: str) -> list[wire.Attribute]:
    """Opciones del trabajo. La hoja ya viene a tamaño real: no se escala.

    No se pide `printer-resolution`: la L8180 la rechaza (0x040E) con papel fotográfico. La declara el propio raster.
    """
    size = [
        (wire.INTEGER, "x-dimension", round(profile.width * 100)),
        (wire.INTEGER, "y-dimension", round(profile.height * 100)),
    ]
    media: list[wire.Attribute] = [(wire.BEGIN, "media-size", [size])]
    media += [(wire.INTEGER, f"media-{side}-margin", 300) for side in ("top", "left", "right", "bottom")]
    media += [(wire.KEYWORD, "media-type", kind), (wire.KEYWORD, "media-source", SOURCES[profile.slot])]
    return [
        (wire.INTEGER, "copies", 1),
        (wire.BEGIN, "media-col", [media]),
        (wire.ENUM, "print-quality", 5 if profile.media.endswith("HIGH") else 4),
        (wire.KEYWORD, "print-color-mode", "color" if profile.color else "monochrome"),
        (wire.KEYWORD, "print-scaling", "none"),
        (wire.KEYWORD, "sides", "two-sided-long-edge" if profile.duplex else "one-sided"),
    ]


class Direct:
    simulated = False

    def __init__(self, db: Archive) -> None:
        self.db = db

    @property
    def host(self) -> str:
        return str(self.db.get("settings", "printer", {}).get("host", ""))

    @property
    def pin(self) -> str:
        return str(self.db.get("settings", "printer", {}).get("pin", ""))

    def connect(self, text: str) -> Record:
        """Guardar la impresora elegida después de comprobar que responde. No imprime."""
        host = clean_host(text)
        try:
            found = describe(host)
            if host in SECURE:
                pin = fingerprint(host)
                found = describe(host, pin=pin) | dict(pin=pin)
        except OSError as exc:
            raise ValueError("Nadie responde en esa dirección. Comprueba que ambos estén en el mismo WiFi.") from exc
        if not found["ready"]:
            raise ValueError(f"{found['name']} no acepta impresión directa por red.")
        self.db.save("settings", "printer", found)
        return found

    def media_type(self, profile: Profile) -> str:
        return {"glossy": "photographic-glossy", "matte": "photographic-matte"}.get(profile.kind, "stationery")

    def inspect(self, profile: Profile) -> Record:
        base = dict(tray=tray(profile, []), simulated=False, rotation="", dpi=wire.DPI, direct=True)
        if not self.host:
            return base | dict(
                ready=False, paper=False, registered=False, markers=[], setup=True, message="Conecta la impresora"
            )
        try:
            info = attributes(self.host, pin=self.pin)
        except SSLError:
            message = "La impresora ya no se identifica igual. Si la restableciste o la cambiaste, conéctala otra vez."
            return base | dict(ready=False, paper=False, registered=False, markers=[], message=message)
        status = asdict(printer_status_from([info]))
        media = info.get("media-col-ready", [])
        seen = tray(profile, media)
        problem = blocker(status, bool(self.jobs("not-completed")))
        return base | dict(
            status,
            ready=not problem,
            paper=seen["match"],
            registered=bool(media),
            tray=seen,
            message=problem or "Disponible",
        )

    def jobs(self, which: str) -> list[Record]:
        """Trabajos de la impresora, también los enviados desde otros equipos."""
        names = ["job-id", "job-name", "job-state", "job-media-sheets-completed"]
        asked: list[wire.Attribute] = [
            (wire.NAME, "requesting-user-name", "impresion"),
            (wire.KEYWORD, "which-jobs", which),
            (wire.KEYWORD, "requested-attributes", names),
        ]
        status, groups = call(self.host, wire.encode(wire.JOBS, uri(self.host), asked), pin=self.pin)
        if status >= 0x100 and status != 0x406:
            raise OSError("La impresora no permitió consultar sus trabajos.")
        return [g for g in groups[1:] if "job-id" in g]

    def request(self, operation: int, profile: Profile, title: str) -> bytes:
        extra: list[wire.Attribute] = [
            (wire.NAME, "requesting-user-name", "impresion"),
            (wire.NAME, "job-name", title),
            (wire.BOOLEAN, "ipp-attribute-fidelity", True),
            (wire.MIME, "document-format", RASTER),
        ]
        return wire.encode(operation, uri(self.host), extra, ticket(profile, self.media_type(profile)))

    def validate(self, profile: Profile) -> None:
        """Preguntar si aceptaría el trabajo. No envía la hoja ni imprime."""
        status, groups = call(self.host, self.request(wire.VALIDATE, profile, "Comprobación"), pin=self.pin)
        if status >= 0x100:
            reason = groups[0].get("status-message") if groups else ""
            raise ValueError(f"La impresora no acepta esta configuración. {reason or hex(status)}")

    def submit(self, profile: Profile, title: str, data: bytes) -> int:
        sheets = wire.pages(data, profile)
        document = wire.raster(sheets, profile, self.media_type(profile))
        self.validate(profile)
        status, groups = call(self.host, self.request(wire.PRINT, profile, title), document, timeout=180, pin=self.pin)
        number = next((g["job-id"] for g in groups if "job-id" in g), None)
        if status >= 0x100 or number is None:
            raise ValueError("La impresora no confirmó la hoja. Mira el panel.")
        return int(number)

    def poll(self, profile: Profile, attempt: Record) -> tuple[str, list[int], int]:
        number, title = attempt.get("cups"), attempt["title"]

        def mine(which: str) -> list[Record]:
            return [j for j in self.jobs(which) if j.get("job-name") == title or j["job-id"] == number]

        active = mine("not-completed")
        done = [] if active else mine("completed")
        if not active and not done and number:
            asked: list[Any] = [(wire.INTEGER, "job-id", number)]
            status, groups = call(self.host, wire.encode(wire.JOB, uri(self.host), asked), pin=self.pin)
            found = [g for g in groups[1:] if "job-id" in g] if status < 0x100 else []
            active = [j for j in found if j.get("job-state", 9) < 7]
            done = [j for j in found if j.get("job-state", 0) >= 7]
        ids = [j["job-id"] for j in done + active]
        # Una hoja aceptada que ya se vio en la impresora y salió de su historial corto está terminada.
        state = verdict(9 if number and not active else None, active, done, attempt)
        if state == "Imprimiendo":
            reasons = printer_status_from([attributes(self.host, pin=self.pin)]).reasons
            if any("media-empty" in r or "media-needed" in r for r in reasons):
                state = "Esperando papel"
        job = next(iter(active + done), {})
        return state, ids, int(job.get("job-media-sheets-completed") or 0)
