import json
from hashlib import sha256

from impresion.domain.profiles import BOND, MAGIC, Correction, Profile
from impresion.layout.cards import plan, render
from impresion.storage.archive import Archive
from proxies.models import Project

PAPERS = {"glossy": MAGIC, "plain": BOND.model_copy(update={"color": True})}


def calibration(db: Archive, profile: Profile) -> Correction:
    return Correction(**db.get("calibration", profile.key, {}))


def version(project: Project, correction: Correction, back: str | None, paper: str = "glossy") -> str:
    """Huella de lo que decide una hoja: las cartas de ese papel y el formato."""
    used = [i.model_dump(mode="json") for i in project.items if i.paper == paper or i.id == back]
    data = [
        project.id,
        project.name,
        used,
        project.settings.model_dump(mode="json"),
        correction.model_dump(),
        back,
        paper,
    ]
    return sha256((json.dumps(data, sort_keys=True) + "-v3").encode()).hexdigest()


def plan_paper(db, project, paper):
    """Distribución en hojas de un papel, sin crear imágenes."""
    if not any(i.paper == paper for i in project.items):
        return []
    profile = PAPERS[paper]
    return plan(project, profile, calibration(db, profile), None, paper)[0]


def prepare_project(db, store, project, back=None, dry=False, paper="glossy"):
    paper = "glossy" if back else paper
    profile = PAPERS["plain" if back else paper]
    correction = calibration(db, profile)
    stamp = version(project, correction, back, paper)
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
    sheets, warnings = plan(project, profile, correction, back, paper)
    cache = {}
    review = []

    pending = []

    def outputs():
        for n, slots in enumerate(sheets, 1):
            number = n if project.settings.numbers else 0
            cut = project.settings.cut_lines != "none"
            key = [profile.key, cut, slots, "v2"] + ([profile.dpi, number] if number else [])
            fingerprint = sha256(json.dumps(key, sort_keys=True).encode()).hexdigest()
            known = db.get("sheet", fingerprint, {})
            if known:
                data = db.read({"sheets": [known], "private": False}, 1)
                slots[:] = known["slots"]
            else:
                data = render(store, profile, slots, cut, cache, number)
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
        project.name + (" · Dorso" if back else " · Papel normal" if paper == "plain" else ""),
        outputs(),
        warnings,
        project=project.id,
        revision=stamp,
        back=back,
        paper=paper,
        review=review,
        settings=project.settings.model_dump(mode="json"),
    )
    for fingerprint, sheet in pending:
        db.save("sheet", fingerprint, sheet)
    db.save("cache", stamp, {"id": snap["id"]})
    if dry:
        return dict(sheets=sheets, warnings=warnings, review=review)
    return snap
