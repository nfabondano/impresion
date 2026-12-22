"""Saber si queda alguna ventana abierta para apagar el servidor cuando ya nadie lo usa."""

import asyncio
import time
from collections.abc import AsyncIterator


class Presence:
    """Cada página mantiene una conexión abierta. Recargar cabe dentro del margen de espera."""

    def __init__(self, grace: float = 6, first: float = 120) -> None:
        self.grace = grace
        self.first = first
        self.open = 0
        self.seen = False
        self.since = time.monotonic()

    async def stream(self) -> AsyncIterator[str]:
        self.open += 1
        self.seen = True
        try:
            yield "retry: 1000\ndata: conectado\n\n"
            while True:
                await asyncio.sleep(2)
                yield ": sigue\n\n"
        finally:
            self.open -= 1
            self.since = time.monotonic()

    def abandoned(self) -> bool:
        return not self.open and time.monotonic() - self.since > (self.grace if self.seen else self.first)
