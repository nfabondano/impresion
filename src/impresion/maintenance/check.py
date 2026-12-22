from datetime import UTC, datetime

from impresion.storage.archive import Archive
from impresora.config import state_path
from impresora.state import load_state


def idle(db: Archive) -> int | None:
    observed = load_state(state_path()).last_used
    timestamps = [
        r["updated"] for r in db.all("run") if not r["simulated"] and r["state"] in ("Terminada", "Confirmada")
    ]
    if observed:
        timestamps.append(observed.timestamp())
    return int((datetime.now(UTC).timestamp() - max(timestamps)) / 86400) if timestamps else None
