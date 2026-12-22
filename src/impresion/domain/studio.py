import json
from hashlib import sha256
from typing import Literal

from impresion.domain.profiles import SETUPS, Correction, Profile, Setup, Use
from impresion.layout.cards import plan, render, reverse
from impresion.storage.archive import Archive
from proxies.models import Project

Side = Literal["front", "back"]


def setup(db: Archive, use: Use) -> Setup:
    return Setup(**db.get("settings", "setup-" + use, SETUPS[use].model_dump()))


def calibration(db: Archive, profile: Profile) -> Correction:
    return Correction(**db.get("calibration", profile.key, {}))


def sheet_profile(db: Archive, back: str | None, paper: str) -> tuple[Profile, Setup]:
    chosen = setup(db, "plain" if back or paper == "plain" else "glossy")
    if back:
        chosen = chosen.model_copy(update={"sides": "one"})
    return chosen.profile(), chosen


def version(db: Archive, project: Project, back: str | None, paper: str, side: Side | None) -> str:
    """Huella de lo que decide una hoja: las cartas de ese papel, el formato, el papel y la calibración."""
    used = [i.model_dump(mode="json") for i in project.items if i.paper == paper or i.id == back]
    profile, chosen = sheet_profile(db, back, paper)
    data = [
        project.id,
        project.name,
        used,
        project.settings.model_dump(mode="json"),
        calibration(db, profile).model_dump(),
        back,
        paper,
        profile.model_dump(),
        chosen.sides,
        side,
    ]
    return sha256((json.dumps(data, sort_keys=True) + "-v4").encode()).hexdigest()


def plan_paper(db, project, paper):
    """Distribución en hojas de un papel, sin crear imágenes."""
    if not any(i.paper == paper for i in project.items):
        return []
    profile, chosen = sheet_profile(db, None, paper)
    two = chosen.sides == "two"
    return plan(project, profile, Correction() if two else calibration(db, profile), None, paper, two)[0]


def paired(db, front, behind):
    """Une las dos pasadas de una impresión que se voltea a mano."""
    if front.get("other") == behind["id"]:
        return front
    return db.save("snapshot", front["id"], front | dict(other=behind["id"]))


def prepare_project(db, store, project, back=None, dry=False, paper="glossy", side=None):
    """Hojas de un papel. A dos caras sin volteo automático salen dos versiones: `other` son los dorsos."""
    paper = "glossy" if back else paper
    profile, chosen = sheet_profile(db, back, paper)
    correction = calibration(db, profile)
    two = chosen.sides == "two"
    if chosen.manual and not side:
        if dry:
            side = "front"
        else:
            behind = prepare_project(db, store, project, paper=paper, side="back")
            return paired(db, prepare_project(db, store, project, paper=paper, side="front"), behind)
    stamp = version(db, project, back, paper, side)
    cached = db.get("cache", stamp, {})
    if cached:
        snapshot = db.get("snapshot", cached["id"])
        if dry:
            for sheet in snapshot["sheets"]:
                db.read(snapshot, sheet["n"])
                for slot in sheet["slots"]:
                    if "sha" in slot:
                        store.get_path(slot["sha"])
            return dict(
                sheets=[s["slots"] for s in snapshot["sheets"]],
                warnings=snapshot["warnings"],
                review=snapshot["review"],
            )
        return snapshot
    if project.settings.page != "a4" or project.settings.resample_dpi != 720:
        raise ValueError("Guarda el formato del estudio en A4 a 720 ppp.")
    sheets, warnings = plan(project, profile, Correction() if two else correction, back, paper, two)
    behind = [None] * len(sheets)
    if two:
        # En automático la corrección va al dorso. A mano, cada pasada es una impresión normal y va en ambas.
        behind = [reverse(sheet, profile, correction) for sheet in sheets]
        if not any("sha" in slot for sheet in behind for slot in sheet):
            warnings.append("Ninguna carta tiene dorso. Elige uno común o imprime por una cara.")
        if side == "front":
            sheets = [[correction.place(profile, slot) for slot in sheet] for sheet in sheets]
        if side:
            sheets, behind = (sheets if side == "front" else behind), [None] * len(sheets)
    cache = {}
    review = []

    pending = []

    def outputs():
        for n, (slots, other) in enumerate(zip(sheets, behind, strict=True), 1):
            number = n if project.settings.numbers and side != "back" else 0
            cut = project.settings.cut_lines != "none" and side != "back"
            key = [profile.key, cut, slots, "v2"] + ([profile.dpi, number] if number else [])
            key += [other] if other else []
            fingerprint = sha256(json.dumps(key, sort_keys=True).encode()).hexdigest()
            known = db.get("sheet", fingerprint, {})
            if known:
                data = db.read({"sheets": [known], "private": False}, 1)
                slots[:] = known["slots"]
            else:
                data = render(store, profile, slots, cut, cache, number, other)
                pending.append((fingerprint, dict(hash=sha256(data).hexdigest(), slots=slots)))
            for slot in slots:
                if "sha" not in slot:
                    continue
                if slot["review"]:
                    review.append(slot["name"])
                if slot["dpi"] < 250 or slot["detail"] < 2.5:
                    warnings.append(f"{slot['name']} · {slot['dpi']} ppp o poco detalle")
            yield data, slots

    snap = db.snapshot(
        profile,
        project.name
        + (" · Dorso" if back else " · Papel normal" if paper == "plain" else "")
        + (" · Dorsos" if side == "back" else ""),
        outputs(),
        warnings,
        project=project.id,
        revision=stamp,
        back=back,
        paper=paper,
        side=side,
        review=review,
        settings=project.settings.model_dump(mode="json"),
    )
    for fingerprint, sheet in pending:
        db.save("sheet", fingerprint, sheet)
    db.save("cache", stamp, {"id": snap["id"]})
    if dry:
        return dict(sheets=sheets, warnings=warnings, review=review)
    return snap
