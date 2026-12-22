"""Las opciones de CUPS son del servidor. El navegador solo elige el perfil."""

from typing import Literal

from pydantic import BaseModel, Field


class Profile(BaseModel, frozen=True):
    label: str
    queue: str = "L8180wifi/glossy240"
    slot: str = "RearPaperFeed"
    page: str = "A4"
    media: str = "PMPHOTO_HIGH"
    width: float = 210
    height: float = 297
    dpi: int = 720
    color: bool = True
    duplex: bool = False

    @property
    def key(self) -> str:
        return f"{self.page}-{self.slot}-{self.media}-{'doble' if self.duplex else 'simple'}"


MAGIC = Profile(label="A4 · Becolor glossy 240 g/m²")
BOND = Profile(
    label="Carta · Papel normal",
    queue="L8180/bond",
    slot="Cassette2",
    page="Letter",
    media="PLAIN_NORMAL",
    width=215.9,
    height=279.4,
    dpi=360,
    color=False,
)
PROFILES = {
    "magic": MAGIC,
    "planechase": MAGIC,
    "foto": MAGIC,
    "documentos": BOND,
    "mantenimiento": BOND.model_copy(update={"queue": "L8180", "color": True}),
}


class Correction(BaseModel, allow_inf_nan=False):
    x: float = Field(default=0, ge=-5, le=5)
    y: float = Field(default=0, ge=-5, le=5)
    measured: float = Field(default=100, ge=97, le=103)
    date: str = ""

    def transform(self, profile: Profile, x: float, y: float, w: float, h: float) -> tuple[float, float, float, float]:
        k = 100 / self.measured
        return (
            profile.width / 2 + (x - profile.width / 2) * k + self.x,
            profile.height / 2 + (y - profile.height / 2) * k + self.y,
            w * k,
            h * k,
        )


class Favorite(BaseModel, allow_inf_nan=False):
    gap: float = Field(default=4, ge=0, le=20)
    bleed: float = Field(default=0.5, ge=0, le=5)
    card: str = "mtg"
    backs: Literal["separate", "front", "plain"] = "separate"
