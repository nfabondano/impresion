"""Las opciones de CUPS son del servidor. El navegador solo elige el perfil."""

from typing import Any, Literal, Self

from pydantic import BaseModel, Field, model_validator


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
    def kind(self) -> str:
        return {"PMPHOTO": "glossy", "PMMATT": "matte"}.get(self.media.split("_")[0], "plain")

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
Use = Literal["glossy", "plain", "documents", "photos"]
SIZES = {"A4": ("A4", 210.0, 297.0), "Letter": ("Carta", 215.9, 279.4), "Legal": ("Oficio", 215.9, 355.6)}


class Setup(BaseModel, frozen=True):
    """Cómo se imprime cada cosa. Lo elige la persona y se recuerda. Las reglas son las que admite la L8180."""

    page: Literal["A4", "Letter", "Legal"] = "Letter"
    kind: Literal["plain", "glossy", "matte"] = "plain"
    slot: Literal["RearPaperFeed", "Cassette2"] = "Cassette2"
    color: bool = True
    quality: Literal["normal", "high"] = "normal"
    sides: Literal["one", "two"] = "one"

    @model_validator(mode="after")
    def allowed(self) -> Self:
        if self.page == "Legal" and self.slot == "Cassette2":
            raise ValueError("El papel Oficio solo entra por el alimentador posterior.")
        if self.kind == "glossy" and not self.color:
            raise ValueError("La impresora no admite gris en papel brillante.")
        return self

    @property
    def automatic(self) -> bool:
        """Si la impresora voltea la hoja sola. En los demás casos se hace a mano, en dos pasadas."""
        return self.sides == "two" and self.kind != "glossy" and self.page != "Legal"

    @property
    def manual(self) -> bool:
        return self.sides == "two" and not self.automatic

    def profile(self) -> Profile:
        name, width, height = SIZES[self.page]
        base = BOND if self.kind == "plain" else MAGIC
        media = {"plain": "PLAIN", "glossy": "PMPHOTO", "matte": "PMMATT"}[self.kind] + "_" + self.quality.upper()
        kind = {"plain": "Papel normal", "glossy": "Fotográfico brillante", "matte": "Fotográfico mate"}[self.kind]
        return base.model_copy(
            update=dict(
                label=f"{name} · {kind}",
                slot=self.slot,
                page=self.page,
                media=media,
                width=width,
                height=height,
                color=self.color,
                duplex=self.automatic,
            )
        )


PHOTO = Setup(page="A4", kind="glossy", slot="RearPaperFeed", quality="high")
SETUPS: dict[Use, Setup] = {"glossy": PHOTO, "plain": Setup(), "documents": Setup(), "photos": PHOTO}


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

    def place(self, profile: Profile, slot: dict[str, Any]) -> dict[str, Any]:
        x, y, w, h = self.transform(profile, slot["x"], slot["y"], slot["w"], slot["h"])
        if min(x, y, profile.width - x - w, profile.height - y - h) < 3.25:
            raise ValueError("La calibración deja tinta fuera del margen. Reduce el desplazamiento.")
        return slot | dict(x=x, y=y, w=w, h=h)


class Favorite(BaseModel, allow_inf_nan=False):
    gap: float = Field(default=4, ge=0, le=20)
    bleed: float = Field(default=0.5, ge=0, le=5)
    card: str = "mtg"
    backs: Literal["separate", "front", "plain"] = "separate"
