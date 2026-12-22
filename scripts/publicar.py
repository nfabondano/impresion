"""Copia limpia para el repositorio público: solo rutas permitidas y sin datos privados.

    .venv/bin/python scripts/publicar.py CARPETA [--privado TEXTO ...]

Se detiene si encuentra direcciones de red, correos, rutas personales, llaves o los textos de --privado.
No publica nada: deja los archivos en CARPETA, conserva su `.git` y muestra la lista.
"""

import argparse
import ipaddress
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ALLOWED = [
    "src/**/*",
    "tests/**/*",
    "packaging/*",
    ".github/workflows/*.yml",
    "scripts/publicar.py",
    "docs/img/*.png",
    *(
        f"docs/{n}.md"
        for n in ("arquitectura", "conectar", "epson-l8180", "historias-usuario", "perfiles", "producto", "uml")
    ),
    *("README.md", "CONTRIBUTING.md", "LICENSE", "Makefile", "pyproject.toml", "uv.lock", ".gitignore"),
]
SKIPPED = {"__pycache__", "node_modules", ".DS_Store"}
BINARY = {".png", ".ico", ".wasm", ".pfb", ".ttf", ".bcmap", ".icc"}
VENDOR = ("vendor/",)
# Direcciones inventadas de las pruebas y máscaras de red. Cualquier otra dirección privada detiene la copia.
SAMPLES = {"192.168.0.5", "192.168.1.50", "10.0.0.5", "10.255.255.255", "192.168.255.255", "172.31.255.255"}
CHECKS = {
    "correo": re.compile(r"[\w.+-]+@(?!users\.noreply\.github\.com)[\w-]+\.[a-z]{2,}(?!\w)", re.I),
    "ruta personal": re.compile(r"(?:/home/(?!u\b)|/Users/|C:\\Users\\)\w+"),
    "MAC": re.compile(r"\b(?:[0-9A-F]{2}[:-]){5}[0-9A-F]{2}\b", re.I),
    "llave": re.compile(r"BEGIN [A-Z ]*PRIVATE KEY|gh[pousr]_\w{30,}|AKIA[0-9A-Z]{16}|\bsk-[\w-]{20,}"),
}
FALSE_MAILS = ("192.168.0.5@otro.com",)


def problems(name: str, text: str, private: list[str]) -> list[str]:
    found = [f"{name}: {kind}" for kind, rule in CHECKS.items() for m in rule.findall(text) if m not in FALSE_MAILS]
    for value in re.findall(r"(?<![\d.])\d{1,3}(?:\.\d{1,3}){3}(?![\d.])", text):
        try:
            address = ipaddress.ip_address(value)
        except ValueError:
            continue
        local = address.is_private and not address.is_loopback and not address.is_unspecified
        if local and value not in SAMPLES and not value.startswith(("192.0.2.", "198.51.100.", "203.0.113.")):
            found.append(f"{name}: dirección de red")
    return found + [f"{name}: texto privado" for value in private if value.lower() in text.lower()]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("target", type=Path)
    parser.add_argument("--privado", nargs="*", default=[], help="Textos que nunca deben aparecer")
    args = parser.parse_args()
    target = args.target.resolve()
    if target == ROOT or ROOT in target.parents:
        parser.error("La copia va fuera del repositorio.")
    others = [p for p in target.iterdir() if p.name != ".git"] if target.exists() else []
    if others and not (target / "scripts/publicar.py").exists():
        parser.error("Esa carpeta tiene otros archivos. Usa una vacía o una copia anterior.")
    files = sorted({p for pattern in ALLOWED for p in ROOT.glob(pattern) if p.is_file() and not p.is_symlink()})
    files = [p for p in files if not SKIPPED & set(p.parts) and p.suffix != ".pyc"]
    found = []
    for path in files:
        name = path.relative_to(ROOT).as_posix()
        if path.suffix in BINARY or any(v in name for v in VENDOR):
            continue
        found += problems(name, path.read_text("utf-8"), args.privado)
    if found:
        print("No se copió nada. Revisa:", *sorted(set(found)), sep="\n  ")
        return 1
    for path in others:
        shutil.rmtree(path) if path.is_dir() else path.unlink()
    for path in files:
        out = target / path.relative_to(ROOT)
        out.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(path, out)
    # Los ejemplos usan originales privados que no viajan en la copia.
    makefile = target / "Makefile"
    text = re.sub(r"examples: setup\n\t.*\n", "", makefile.read_text("utf-8")).replace(" examples\n", "\n", 1)
    makefile.write_text(text, "utf-8")
    leaks = subprocess.run(["gitleaks", "dir", str(target), "--no-banner", "--redact"], capture_output=True, text=True)
    if leaks.returncode:
        print("gitleaks encontró posibles secretos:", leaks.stderr[-2000:], sep="\n")
        return 1
    print(*(p.relative_to(ROOT).as_posix() for p in files), sep="\n")
    print(f"{len(files)} archivos en {target}. gitleaks y revisión de datos privados: sin hallazgos.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
