"""CLI: impresora status | check | maintenance | config."""

from __future__ import annotations

import argparse
import sys
import tempfile
from datetime import UTC, datetime
from pathlib import Path

from . import ipp, maintenance, notify
from .config import EXAMPLE, Config, config_path, load_config, state_path
from .state import Decision, State, decide, idle_days, load_state, observe, save_state


def _now() -> datetime:
    return datetime.now(UTC)


def _printer_uri(cfg: Config) -> str | None:
    return cfg.uri or ipp.device_uri(cfg.printer)


def _observe(cfg: Config, st: State, now: datetime) -> tuple[State, ipp.PrinterStatus | None, list[str]]:
    """Consulta impresora y CUPS; devuelve estado actualizado, estado de la impresora (None si no responde) y avisos."""
    notes: list[str] = []
    status = None
    uri = _printer_uri(cfg)
    if uri is None:
        notes.append(f"sin URI ipp:// para la cola {cfg.printer!r} (lpstat -v); pon `uri` en {config_path()}")
    else:
        try:
            status = ipp.printer_status(uri)
        except ipp.IppError as e:
            notes.append(f"impresora {uri}: {e}")
    try:
        last_job = ipp.last_completed_job(cfg.cups_uri)
    except ipp.IppError as e:
        last_job = None
        notes.append(f"CUPS {cfg.cups_uri}: {e}")
    counter = status.impressions if status else None
    return observe(st, now, counter=counter, last_job=last_job), status, notes


def _fmt_when(dt: datetime | None) -> str:
    return dt.astimezone().strftime("%Y-%m-%d %H:%M") if dt else "nunca"


def cmd_status(args: argparse.Namespace) -> int:
    cfg, now = load_config(), _now()
    path = state_path()
    st, status, notes = _observe(cfg, load_state(path), now)
    save_state(st, path)
    print(f"cola: {cfg.printer}  umbral: {cfg.threshold_days} días")
    print(f"último uso: {_fmt_when(st.last_used)} ({idle_days(st, now):.1f} días)")
    print(f"último aviso: {_fmt_when(st.last_notified)}")
    if status:
        print(f"impresora: {status.model} · {status.state} · {', '.join(status.reasons) or '-'}")
        print(f"contador de páginas: {status.impressions if status.impressions is not None else 'no disponible'}")
        for m in status.markers:
            level = f"{m.level:3d} %" if m.level >= 0 else "  ? "
            print(f"  {level}  {m.name}")
    for n in notes:
        print(f"aviso: {n}", file=sys.stderr)
    return 0


def _print_maintenance(cfg: Config, *, dry_run: bool) -> int:
    with tempfile.TemporaryDirectory(prefix="impresora-") as tmp:
        pdf = Path(tmp) / "mantenimiento.pdf"
        pdf.write_bytes(maintenance.build_pdf("letter", datetime.now()))
        args = maintenance.lp_args(pdf, cfg.printer, "letter")
        if dry_run:
            print(" ".join(args))
            return 0
        try:
            print(maintenance.submit(args))
        except RuntimeError as e:
            print(f"ERROR imprimiendo: {e}", file=sys.stderr)
            return 4
    return 0


def cmd_check(args: argparse.Namespace) -> int:
    cfg, now = load_config(), _now()
    threshold = cfg.threshold_days if args.threshold is None else args.threshold
    path = state_path()
    st, status, notes = _observe(cfg, load_state(path), now)
    decision = decide(st, now, threshold_days=threshold, reachable=status is not None)
    days = idle_days(st, now)
    print(f"{decision.value}: {days:.1f} días sin imprimir (umbral {threshold})")
    for n in notes:
        print(f"aviso: {n}", file=sys.stderr)
    if decision in (Decision.OK, Decision.QUIET) or args.dry_run:
        save_state(st, path)
        return 0
    st = State(st.counter, st.last_used, now)
    save_state(st, path)  # antes de esperar la respuesta: otra ejecución no repite el aviso
    if decision is Decision.POWER_ON:
        notify.notify(
            f"La impresora lleva {days:.0f} días sin imprimir",
            f"{cfg.printer} no responde. Enciéndela e imprime algo para que no se sequen los inyectores.",
        )
        return 0
    accepted = notify.ask(
        f"La impresora lleva {days:.0f} días sin imprimir",
        "Una hoja de mantenimiento con todas las tintas evita que se sequen los inyectores.",
        "Imprimir hoja de mantenimiento",
    )
    if not accepted:
        return 0
    rc = _print_maintenance(cfg, dry_run=False)
    if rc == 0:
        save_state(State(st.counter, _now(), st.last_notified), path)
    return rc


def cmd_maintenance(args: argparse.Namespace) -> int:
    cfg = load_config()
    if args.out:
        out = Path(args.out)
        out.write_bytes(maintenance.build_pdf("letter", datetime.now()))
        print(out)
        return 0
    rc = _print_maintenance(cfg, dry_run=args.dry_run)
    if rc == 0 and not args.dry_run:
        path = state_path()
        st = load_state(path)
        save_state(State(st.counter, _now(), st.last_notified), path)
    return rc


def cmd_config(args: argparse.Namespace) -> int:
    path = config_path()
    if args.init:
        if path.exists():
            print(f"ya existe {path}", file=sys.stderr)
            return 1
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(EXAMPLE, encoding="utf-8")
    cfg = load_config()
    print(f"config: {path}{'' if path.exists() else ' (no existe: valores por defecto)'}")
    print(f"estado: {state_path()}")
    print(f"printer={cfg.printer} uri={cfg.uri or _printer_uri(cfg) or '-'} ", end="")
    print(f"threshold_days={cfg.threshold_days} page=letter")
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="impresora", description="Evita que la impresora de tinta se seque por desuso.")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("status", help="último uso, contador y niveles de tinta").set_defaults(fn=cmd_status)
    c = sub.add_parser("check", help="avisa si lleva más del umbral sin imprimir (lo corre el timer)")
    c.add_argument("--threshold", type=int, help="días (default: config)")
    c.add_argument("--dry-run", action="store_true", help="solo decide; no notifica ni imprime")
    c.set_defaults(fn=cmd_check)
    m = sub.add_parser("maintenance", help="imprime la hoja de mantenimiento")
    m.add_argument("--dry-run", action="store_true", help="muestra el comando lp sin enviar")
    m.add_argument("--out", help="solo guarda el PDF en esta ruta")
    m.set_defaults(fn=cmd_maintenance)
    cf = sub.add_parser("config", help="rutas y configuración efectiva")
    cf.add_argument("--init", action="store_true", help="crea config.toml de ejemplo")
    cf.set_defaults(fn=cmd_config)
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return int(args.fn(args))
    except ValueError as e:
        print(f"ERROR: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
