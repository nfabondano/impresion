"""CLI: proxies presets | fetch | layout | calib | print | control | printers | profile | ui | desktop."""

from __future__ import annotations

import argparse
import json
import shlex
import shutil
import sys
import tempfile
from dataclasses import dataclass
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from . import pricing
from .control import ControlNeed, control_needs, impresora_state_path, read_idle
from .decklist import Entry, load_decklist
from .layout import build_calibration
from .models import ImageRef, Item, Project, RenderSettings
from .presets import CARD_PRESETS, describe_presets, parse_card, parse_page
from .printing import PaperProfile, PrintError, has_back_pages, load_config, plan_print, save_config, submit
from .render import QUALITY, render_project
from .store import ImageStore

IMG_EXT = {".png", ".jpg", ".jpeg", ".webp"}


def _cache_dir(args: argparse.Namespace) -> Path:
    return Path(args.cache)


# ---------------------------------------------------------------- fetch


def cmd_fetch(args: argparse.Namespace) -> int:
    return fetch_deck(Path(args.deck), _cache_dir(args))


def fetch_deck(deck: Path, cache: Path) -> int:
    from . import scryfall

    entries = load_decklist(deck)
    remote = [e for e in entries if not e.is_local]
    print(f"{deck.name}: {sum(e.qty for e in entries)} cartas, {len(remote)} entradas Scryfall")
    if not remote:
        return 0
    try:
        cards = scryfall.resolve(remote)
        scryfall.download_images(cards, cache / "scryfall")
    except scryfall.ScryfallError as e:
        print(f"ERROR: {e}", file=sys.stderr)
        return 2
    except OSError as e:  # requests.ConnectionError/ProxyError heredan de OSError
        print(f"ERROR de red hablando con Scryfall: {e}", file=sys.stderr)
        return 3
    manifest = cache / f"{deck.stem}.manifest.json"
    scryfall.save_manifest(cards, manifest)
    n_over = sum(c.qty for c in cards if c.oversized)
    n_dfc = sum(c.qty for c in cards if c.back_path)
    print(f"ok: {len(cards)} resueltas ({n_over} oversized, {n_dfc} doble cara) → {manifest}")
    low = [c for c in cards if c.meta.get("image_status") not in ("highres_scan", None)]
    for c in low:
        print(f"  aviso: {c.name} [{c.set_code}] image_status={c.meta.get('image_status')}")
    return 0


# ---------------------------------------------------------------- layout


@dataclass(frozen=True)
class _Source:
    """Carta leída de una decklist o carpeta, antes de pasar al store."""

    front: Path
    back: Path | None
    name: str
    qty: int
    oversized: bool = False


_ManifestKey = tuple[str, str | None, str | None]


def _sources_from_deck(args: argparse.Namespace, deck: Path) -> list[_Source]:
    """Locales primero y luego las de Scryfall (orden histórico del CLI)."""
    entries = load_decklist(deck)
    out = [_Source(e.local_front, e.local_back, e.name, e.qty) for e in entries if e.local_front is not None]
    remote = [e for e in entries if not e.is_local]
    if remote:
        manifest = _cache_dir(args) / f"{deck.stem}.manifest.json"
        if not manifest.exists():
            rc = fetch_deck(deck, _cache_dir(args))
            if rc:
                raise SystemExit(rc)
        rows: list[dict[str, Any]] = json.loads(manifest.read_text(encoding="utf-8"))
        by_key: dict[_ManifestKey, dict[str, Any]] = {}
        for r in rows:
            by_key.setdefault((r["name"].lower(), r["set"], r["collector_number"]), r)
            by_key.setdefault((r["name"].lower(), r["set"], None), r)
            by_key.setdefault((r["name"].lower(), None, None), r)
        missing = []
        for e in remote:
            row = (
                by_key.get((e.name.lower(), e.set_code, e.collector_number))
                or by_key.get((e.name.lower(), e.set_code, None))
                or _by_front_name(by_key, e)
            )
            if row is None or not Path(row["front"]).exists():
                missing.append(e.name)
                continue
            back = Path(row["back"]) if row["back"] else None
            out.append(_Source(Path(row["front"]), back, row["name"], e.qty, bool(row["oversized"])))
        if missing:
            print(
                f"ERROR: sin imagen en caché para: {', '.join(missing)}. Ejecuta `proxies fetch {deck}`",
                file=sys.stderr,
            )
            raise SystemExit(2)
    return out


def _by_front_name(by_key: dict[_ManifestKey, dict[str, Any]], e: Entry) -> dict[str, Any] | None:
    # DFC: el usuario escribe "Front // Back" o solo "Front"
    for (name, s, n), r in by_key.items():
        if s is None and n is None and (name == e.name.lower() or name.split(" // ")[0] == e.name.lower()):
            return r
    return None


def _sources_from_dir(d: Path) -> list[_Source]:
    """Carpeta de imágenes: frentes en raíz o en front/; dorsos en back/<mismo nombre> o back.png.

    Cantidades en cards.txt (`3 nombre.png`).
    """
    front_dir = d / "front" if (d / "front").is_dir() else d
    back_dir = d / "back" if (d / "back").is_dir() else None
    shared_back = next((p for p in (d / "back.png", d / "back.jpg") if p.exists()), None)
    qty: dict[str, int] = {}
    manifest = d / "cards.txt"
    if manifest.exists():
        for line in manifest.read_text(encoding="utf-8").splitlines():
            parts = line.strip().split(maxsplit=1)
            if len(parts) == 2 and parts[0].isdigit():
                qty[parts[1]] = int(parts[0])
    out: list[_Source] = []
    for p in sorted(front_dir.iterdir()):
        if p.suffix.lower() not in IMG_EXT or p.name.startswith("back."):
            continue
        back = None
        if back_dir is not None:
            cand = [back_dir / (p.stem + ext) for ext in IMG_EXT]
            back = next((c for c in cand if c.exists()), None)
        out.append(_Source(p, back or shared_back, p.stem, qty.get(p.name, 1)))
    if not out:
        raise SystemExit(f"ERROR: no hay imágenes en {front_dir}")
    return out


def _put_file(store: ImageStore, path: Path) -> ImageRef:
    try:
        data = path.read_bytes()
    except OSError as e:
        raise ValueError(f"no se puede leer {path}: {e.strerror}") from e
    try:
        return store.put(data)
    except ValueError as e:
        raise ValueError(f"{path}: {e}") from e


def cmd_layout(args: argparse.Namespace) -> int:
    src = Path(args.source)
    title = args.title or src.stem
    if src.is_dir():
        sources = _sources_from_dir(src)
    elif src.suffix.lower() == ".txt":
        sources = _sources_from_deck(args, src)
    else:
        print("ERROR: SOURCE debe ser un .txt (decklist) o una carpeta de imágenes", file=sys.stderr)
        return 2
    _apply_profile(args)
    backs_arg = args.backs or QUALITY[args.quality].backs
    over_backs_arg = args.oversized_backs or QUALITY[args.quality].backs
    ox, oy = _parse_offset(args.offset_back)
    out = Path(args.out) if args.out else Path("out") / f"{title}-{args.page}-{args.quality}.pdf"

    # Project efímero sobre un store temporal: el CLI no deja copias de las imágenes.
    with tempfile.TemporaryDirectory(prefix="proxies-") as tmp:
        store = ImageStore(Path(tmp))
        settings = RenderSettings(
            page=args.page,
            quality=args.quality,
            bleed_mm=args.bleed,
            gap_mm=args.gap,
            backs=backs_arg if backs_arg in ("none", "auto") else _put_file(store, Path(backs_arg)).sha256,
            oversized_backs=(
                over_backs_arg if over_backs_arg in ("none", "auto") else _put_file(store, Path(over_backs_arg)).sha256
            ),
            fill_mixed=not args.no_fill,
            offset_back_mm=(ox, oy),
            cut_lines=args.cut_lines,
            jpeg_quality=args.jpeg_quality,
            resample_dpi=args.resample_dpi,
            sharpen=args.sharpen,
            margin_mm=parse_page(args.page).margin_mm if args.margin is None else args.margin,
        )
        items = [
            Item(
                name=s.name,
                qty=s.qty,
                front=_put_file(store, s.front),
                back=_put_file(store, s.back) if s.back is not None else None,
                card="oversized" if s.oversized else (args.card or "mtg"),
                oversized=s.oversized,
                source={"type": "file", "path": str(s.front)},
            )
            for s in sources
        ]
        project = Project(name=title, items=items, settings=settings)
        results = render_project(project, settings, store, out.parent, filename=out.name, assets_dir=_cache_dir(args))

    for r in results:
        card = parse_card(r.card)
        sheets = "hoja mixta" if r.mixed_sheets == 1 else "hojas mixtas"
        mixed = f", +{r.filler_cards} normales en {r.mixed_sheets} {sheets}" if r.filler_cards else ""
        print(
            f"{r.pdf_path}: {r.cards} cartas {card.name} ({card.width_mm:g}x{card.height_mm:g}), "
            f"{r.cols}x{r.rows}{' apaisado' if r.rotated else ''} = {r.per_page}/pág, {r.pages} páginas, "
            f"sangrado {r.bleed_mm:g} mm, dorsos={backs_arg if r.kind == 'standard' else over_backs_arg}, "
            f"DPI mín {r.min_dpi:.0f}{mixed}"
        )
        for w in r.warnings:
            print(f"  aviso: {w}", file=sys.stderr)
    print(pricing.describe(pricing.quote(project.items)))
    return 0


# ---------------------------------------------------------------- presets / calib


def cmd_presets(args: argparse.Namespace) -> int:
    print(describe_presets())
    return 0


def cmd_calib(args: argparse.Namespace) -> int:
    _apply_profile(args)
    page = parse_page(args.page, args.margin)
    card = parse_card(args.card)
    ox, oy = _parse_offset(args.offset_back)
    out = Path(args.out) if args.out else Path("out") / f"calib-{args.page}-{card.name}.pdf"
    build_calibration(page, card, out, (ox, oy))
    print(f"{out}: 2 páginas (frente/dorso). Imprimir dúplex borde largo, 100 %.")
    if args.print:
        return _print_pdf(out, args.profile, dry_run=False, assume_yes=False, calibrating=True)
    return 0


def _parse_offset(text: str) -> tuple[float, float]:
    try:
        dx, dy = (float(v) for v in text.split(","))
    except ValueError:
        raise ValueError(f"offset {text!r}: usa 'dx,dy' en mm, p. ej. -0.8,0.3") from None
    return dx, dy


def _apply_profile(args: argparse.Namespace) -> None:
    """`--profile`: página y offset del perfil salvo que se pasen explícitos."""
    if args.profile is None:
        args.page = args.page or "carta"
        args.offset_back = args.offset_back or "0,0"
        if getattr(args, "resample_dpi", 0) is None:
            args.resample_dpi = 360
        return
    _, prof = load_config().profile(args.profile)
    args.page = args.page or prof.page
    args.offset_back = args.offset_back or ",".join(f"{v:g}" for v in prof.offset_back_mm)
    if getattr(args, "resample_dpi", 0) is None:
        args.resample_dpi = prof.resample_dpi


# ---------------------------------------------------------------- impresión


def _control(name: str, prof: PaperProfile, duplex: bool) -> list[ControlNeed]:
    return control_needs(name, prof, duplex=duplex, idle=read_idle(), now=datetime.now(UTC))


def _print_pdf(
    pdf: Path, profile_name: str | None, *, dry_run: bool, assume_yes: bool, calibrating: bool = False
) -> int:
    name, prof = load_config().profile(profile_name)
    backs = has_back_pages(pdf)
    steps = plan_print(pdf, prof, backs=backs)
    print(f"{pdf} · perfil {name}: {prof.label}")
    needs = [n for n in _control(name, prof, backs) if not (calibrating and n.kind == "calibracion")]
    for need in needs:
        print(f"control: {need.reason} → {need.command}")
    if needs and not dry_run and not assume_yes:
        try:
            input("Hoja de control pendiente. Enter para imprimir igual, Ctrl+C para cancelar: ")
        except EOFError, KeyboardInterrupt:
            print("\ncancelado", file=sys.stderr)
            return 130
    for i, step in enumerate(steps):
        if dry_run:
            print(f"{step.label}\n  {shlex.join(step.args)}")
            continue
        if i > 0 and not assume_yes:
            try:
                input(f"{step.label}. Enter para enviar, Ctrl+C para cancelar: ")
            except EOFError, KeyboardInterrupt:
                print("\ncancelado", file=sys.stderr)
                return 130
        try:
            job = submit(step)
        except PrintError as e:
            print(f"ERROR imprimiendo: {e}", file=sys.stderr)
            return 4
        print(f"enviado {step.label} → trabajo {job}")
    return 0


def cmd_print(args: argparse.Namespace) -> int:
    pdf = Path(args.pdf)
    if not pdf.is_file():
        print(f"ERROR: no existe {pdf}", file=sys.stderr)
        return 2
    return _print_pdf(pdf, args.profile, dry_run=args.dry_run, assume_yes=args.yes)


def cmd_control(args: argparse.Namespace) -> int:
    """¿Hace falta hoja de control? 0 = no, 1 = sí (lista qué imprimir), 2 = error."""
    name, prof = load_config().profile(args.profile)
    if args.pdf is not None:
        pdf = Path(args.pdf)
        if not pdf.is_file():
            print(f"ERROR: no existe {pdf}", file=sys.stderr)
            return 2
        duplex = has_back_pages(pdf)
    else:
        duplex = prof.duplex != "none"
    idle = read_idle()
    now = datetime.now(UTC)
    needs = control_needs(name, prof, duplex=duplex, idle=idle, now=now)
    print(f"Hoja de control: {'SÍ' if needs else 'NO'} (perfil {name})")
    for need in needs:
        print(f"  {need.kind}: {need.reason}\n    {need.command}")
    if idle is None:
        print(f"mantenimiento: sin datos ({impresora_state_path()})")
    else:
        days = (now - idle.last_used).total_seconds() / 86400
        print(f"mantenimiento: {days:.1f} días sin imprimir en {idle.printer} (umbral {idle.threshold_days})")
        if any(n.kind == "mantenimiento" for n in needs):
            print("  si ya imprimiste hace poco, `impresora status` lo actualiza")
    print(f"calibración: {prof.calibrated_on.isoformat() if prof.calibrated_on else 'nunca'}")
    return 1 if needs else 0


def cmd_printers(args: argparse.Namespace) -> int:
    from .printing import config_path, list_printers

    try:
        names, default = list_printers()
    except PrintError as e:
        print(f"CUPS: {e}", file=sys.stderr)
        names, default = [], None
    print("Impresoras CUPS:", ", ".join(f"{n}{' (defecto)' if n == default else ''}" for n in names) or "ninguna")
    cfg = load_config()
    print(f"Perfiles ({config_path()}):")
    for key, p in cfg.profiles.items():
        mark = "*" if key == cfg.default_profile else " "
        dx, dy = p.offset_back_mm
        calibrated = f"calibrado {p.calibrated_on.isoformat()}" if p.calibrated_on else "sin calibrar"
        print(
            f" {mark} {key}: {p.label}\n     impresora={p.printer or '(defecto)'} página={p.page} dúplex={p.duplex} "
            f"calidad={p.quality} media-type={p.media_type or '-'} bandeja={p.media_source or '-'} "
            f"offset={dx:g},{dy:g} ({calibrated}) raster={p.resample_dpi} ppp"
        )
    return 0


def cmd_profile(args: argparse.Namespace) -> int:
    cfg = load_config()
    if args.name not in cfg.profiles:
        cfg.profiles[args.name] = PaperProfile(label=args.label or args.name)
    prof = cfg.profiles[args.name]
    update: dict[str, object] = {}
    if args.offset_back is not None:
        update["offset_back_mm"] = _parse_offset(args.offset_back)
        update["calibrated_on"] = date.today()  # guardar lo medido (también 0,0) es calibrar
    for field in (
        "label",
        "printer",
        "page",
        "duplex",
        "quality",
        "media_type",
        "media_source",
        "reverse_backs",
        "resample_dpi",
    ):
        value = getattr(args, field)
        if value is not None:
            update[field] = None if value == "" else value
    cfg.profiles[args.name] = PaperProfile.model_validate({**prof.model_dump(), **update})
    if args.default:
        cfg.default_profile = args.name
    path = save_config(cfg)
    print(f"perfil {args.name} guardado en {path}")
    return cmd_printers(args)


# ---------------------------------------------------------------- ui


def cmd_ui(args: argparse.Namespace) -> int:
    from impresion.desktop import main as studio_main

    options = ["--port", str(args.port)]
    if args.data != "data" or Path(args.data).exists():
        options.extend(["--data", args.data])
    if args.no_browser:
        options.append("--no-browser")
    studio_main(options)
    return 0


# ---------------------------------------------------------------- desktop


def cmd_desktop(args: argparse.Namespace) -> int:
    from . import desktop

    root = Path(args.dir) if args.dir else None
    if args.uninstall:
        removed = desktop.uninstall(root)
        print("\n".join(f"borrado {p}" for p in removed) or "no había lanzador instalado")
        return 0
    program = Path(args.exec) if args.exec else desktop.executable()
    if args.dry_run:
        print(desktop.entry_text(program), end="")
        return 0
    files = desktop.install(root, program)
    print(f"lanzador: {files.entry}\nicono:    {files.icon}\nExec:     {desktop.exec_line(program)}")
    if not shutil.which("proxies"):
        print("aviso: 'proxies' no está en el PATH; instálalo con 'uv tool install .'", file=sys.stderr)
    return 0


# ---------------------------------------------------------------- main


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="proxies", description="Generador de PDFs de proxies para imprimir en casa.")
    p.add_argument("--cache", default="cache", help="carpeta de caché (default: ./cache)")
    sub = p.add_subparsers(dest="cmd", required=True)

    sub.add_parser("presets", help="lista tamaños de carta y página").set_defaults(fn=cmd_presets)

    f = sub.add_parser("fetch", help="descarga imágenes de Scryfall para una decklist")
    f.add_argument("deck")
    f.set_defaults(fn=cmd_fetch)

    lay = sub.add_parser("layout", help="genera el PDF desde una decklist .txt o una carpeta de imágenes")
    lay.add_argument("source")
    lay.add_argument("--card", help=f"tamaño de carta: {', '.join(CARD_PRESETS)} o WxH[rR] (default mtg)")
    lay.add_argument("--page", help="carta | a4 | oficio | a3 | a3plus | WxH (default: el del perfil, o carta)")
    lay.add_argument("--quality", choices=QUALITY, default="premium")
    lay.add_argument("--bleed", type=float, help="sangrado mm (default: normal 0, premium 1.5)")
    lay.add_argument("--gap", type=float, default=0.0, help="separación entre cartas mm (default 0)")
    lay.add_argument("--backs", help="none | auto | ruta.png (default: normal none, premium auto)")
    lay.add_argument("--offset-back", help="corrección dorso 'dx,dy' mm (default: la del perfil, o 0,0)")
    lay.add_argument("--profile", help="perfil de papel (proxies printers): aporta página y offset del dorso")
    lay.add_argument("--oversized-backs", help="dorso de planos/esquemas: none | auto (PLANECHASE) | ruta.png")
    lay.add_argument("--no-fill", action="store_true", help="no mezclar cartas normales en las hojas de planos")
    lay.add_argument("--cut-lines", choices=["marks", "full", "none"], default="marks")
    lay.add_argument("--margin", type=float, help="margen no imprimible mm (default 5)")
    lay.add_argument("--jpeg-quality", type=int)
    lay.add_argument(
        "--resample-dpi",
        type=int,
        help="remuestrea las imágenes a esta resolución (default: la del perfil, o 360; 0 = no)",
    )
    lay.add_argument("--sharpen", type=int, default=0, help="máscara de enfoque en %% tras remuestrear (p. ej. 80)")
    lay.add_argument("--title")
    lay.add_argument("--out")
    lay.set_defaults(fn=cmd_layout)

    c = sub.add_parser("calib", help="hoja de calibración para dúplex manual")
    c.add_argument("--page")
    c.add_argument("--card", default="mtg")
    c.add_argument("--offset-back")
    c.add_argument("--margin", type=float)
    c.add_argument("--profile", help="perfil de papel: página, offset e impresión con --print")
    c.add_argument("--print", action="store_true", help="enviarla a la impresora con el perfil")
    c.add_argument("--out")
    c.set_defaults(fn=cmd_calib)

    pr = sub.add_parser("print", help="envía un PDF a la impresora (CUPS) con un perfil de papel, escala 100 %%")
    pr.add_argument("pdf")
    pr.add_argument("--profile", help="perfil de papel (default: el marcado con * en `proxies printers`)")
    pr.add_argument("--dry-run", action="store_true", help="muestra los comandos lp sin enviar nada")
    pr.add_argument(
        "--yes", action="store_true", help="no preguntar (hoja de control pendiente, pausa del dúplex manual)"
    )
    pr.set_defaults(fn=cmd_print)

    ct = sub.add_parser("control", help="¿hay que imprimir antes hoja de mantenimiento o de calibración? (exit 1 = sí)")
    ct.add_argument("pdf", nargs="?", help="PDF a imprimir (decide si cuenta el dorso); sin él, según el perfil")
    ct.add_argument("--profile", help="perfil de papel (default: el marcado con * en `proxies printers`)")
    ct.set_defaults(fn=cmd_control)

    sub.add_parser("printers", help="impresoras CUPS y perfiles de papel").set_defaults(fn=cmd_printers)

    pf = sub.add_parser("profile", help="crea o modifica un perfil de papel")
    pf.add_argument("name")
    pf.add_argument("--label")
    pf.add_argument("--printer", help="destino CUPS ('' = el por defecto)")
    pf.add_argument("--page")
    pf.add_argument("--duplex", choices=["auto", "manual", "none"])
    pf.add_argument("--quality", choices=["draft", "normal", "high"])
    pf.add_argument("--media-type", help="palabra clave IPP ('' = la del driver); ver `lpoptions -p X -l`")
    pf.add_argument("--media-source", help="bandeja IPP ('' = la del driver)")
    pf.add_argument("--offset-back", help="'dx,dy' mm medidos con la hoja de calibración")
    pf.add_argument("--reverse-backs", type=lambda v: v.lower() in ("1", "true", "si", "sí", "yes"))
    pf.add_argument("--resample-dpi", type=int, help="resolución del raster de la cola CUPS (360; 720 en L8180hq)")
    pf.add_argument("--default", action="store_true", help="usarlo cuando no se pase --profile")
    pf.set_defaults(fn=cmd_profile)

    u = sub.add_parser("ui", help="interfaz web local en http://127.0.0.1:PORT")
    u.add_argument("--port", type=int, default=8766)
    u.add_argument("--data", default="data", help="datos del estudio (usa ./data si ya existe)")
    u.add_argument("--no-browser", action="store_true", help="no abrir el navegador")
    u.set_defaults(fn=cmd_ui)

    d = sub.add_parser("desktop", help="instala el icono de escritorio que lanza `proxies ui`")
    d.add_argument("--exec", help="ruta del ejecutable proxies (default: el que haya en el PATH)")
    d.add_argument("--dir", help="raíz de datos XDG (default: $XDG_DATA_HOME o ~/.local/share)")
    d.add_argument("--dry-run", action="store_true", help="imprime el .desktop sin escribir nada")
    d.add_argument("--uninstall", action="store_true", help="borra el lanzador y el icono")
    d.set_defaults(fn=cmd_desktop)
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return int(args.fn(args))
    except ValidationError as e:
        details = "; ".join(f"{'.'.join(map(str, err['loc']))}: {err['msg']}" for err in e.errors())
        print(f"ERROR: {details}", file=sys.stderr)
        return 2
    except ValueError as e:
        print(f"ERROR: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
