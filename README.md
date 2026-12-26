# Impresión

Estudio de escritorio para imprimir cartas, fotos y documentos en una **Epson EcoTank L8180**, desde Windows, Mac o Linux. Trae un mazo de donde lo tengas, reparte cada carta entre papel brillante, papel normal o «ya la tengo», y revisa la hoja exacta antes de imprimir. También escribe cartas, ayudas y tableros para tus juegos de mesa.

![Tablero para repartir las cartas entre papel brillante, papel normal y ya la tengo](docs/img/tablero.png)

Todo ocurre en tu equipo. No hay cuentas, no hay servidor y no usa inteligencia artificial: la misma lista da siempre el mismo resultado.

## Instalar

Descarga la última versión desde [**Releases**](https://github.com/nfabondano/impresion/releases/latest):

| Sistema | Archivo | La primera vez |
|---|---|---|
| Windows 10 u 11 | `Impresion-Windows.exe` | Si aparece «Windows protegió su PC», pulsa **Más información → Ejecutar de todas formas**. |
| Mac con chip Apple | `Impresion-Mac-Apple.dmg` | Arrastra Impresión a Aplicaciones y ábrela. Si macOS la bloquea, ve a **Ajustes del Sistema → Privacidad y seguridad → Abrir igualmente**. |
| Mac con Intel | `Impresion-Mac-Intel.dmg` | Igual que el anterior. |
| Linux | `Impresion-Linux.tar.gz` | Descomprime y ejecuta `./impresion/impresion --desktop` para añadirla al menú. |

En Linux, con `git` y [uv](https://docs.astral.sh/uv/), `packaging/linux-lanzador.sh --instalar` añade la aplicación al menú y la mantiene al día: al abrirla instala la última versión publicada.

Los avisos aparecen porque el programa no tiene una firma comercial de pago. El código y la compilación son públicos.

## Conectar la impresora

1. Conecta el equipo al **mismo WiFi** que la impresora.
2. Abre la aplicación y pulsa **Conectar la impresora**. La busca sola: elígela y listo. No hace falta instalar controladores.
3. Si no aparece, usa **Escribir la dirección a mano**. La dirección IP está en la pantalla de la impresora, en el estado de la red.

Conectar no imprime nada. [Guía completa y solución de problemas](docs/conectar.md).

## Usar

1. **Traer un mazo.** Pega un enlace o una lista, o suelta archivos en la ventana.
2. **Repartir.** Arrastra las cartas entre columnas, o selecciónalas y pulsa `1`, `2` o `3`. Los filtros permiten apartar, por ejemplo, todas las tierras de una vez.
3. **Revisar.** Cambia de edición, mira qué imágenes tienen poca resolución y busca la misma carta más nítida.
4. **Imprimir.** Cada papel tiene sus propias hojas. Los números junto a cada carta indican su orden, y los del margen, el orden de corte.

| Origen | Qué se lee |
|---|---|
| Enlaces | Archidekt, Moxfield, MTGTop8, EDHREC (mazo promedio), CubeCobra, AetherHub, Deckstats y MTGGoldfish cuando lo permite |
| Listas | Texto, CSV, Arena, MTGO `.dek`, Cockatrice `.cod`, EDHREC y MPC Autofill |
| CSV de | Archidekt, Moxfield, ManaBox, Deckbox, Dragon Shield, Delver Lens, Helvault, Cardsphere y Lion's Eye |
| Archivos | Word con cartas, PDF en cuadrícula, imágenes y carpetas |

TappedOut, Scryfall y MTGDecks no permiten leer sus mazos desde otras aplicaciones: exporta la lista y pégala.

Eliges **color o gris, una o dos caras, tamaño, tipo de papel y bandeja** para cada cosa, y la aplicación lo recuerda. También prepara **documentos** (varios PDF en orden) y **fotos** (tamaño exacto, encuadre y copias).

## Desde el código

Necesitas [uv](https://docs.astral.sh/uv/getting-started/installation/), que instala Python si hace falta.

```sh
git clone https://github.com/nfabondano/impresion.git
cd impresion
uv run impresion
```

`uv run impresion --simulate` abre lo mismo con una impresora simulada: no sale papel. Para scripts, `uv run impresion agente --help` ofrece las mismas funciones con respuesta JSON, sin comando de imprimir.

## Colaborar

Los cambios son bienvenidos. Lee [cómo colaborar](CONTRIBUTING.md). Más detalle en [arquitectura](docs/arquitectura.md), [perfiles y medidas](docs/perfiles.md) y [la L8180](docs/epson-l8180.md).

## Aviso

Proyecto independiente para uso personal. No tiene relación con Wizards of the Coast, Seiko Epson ni los sitios mencionados. No incluye ilustraciones: las imágenes se descargan de [Scryfall](https://scryfall.com) o las aportas tú, y pertenecen a sus dueños. No vendas copias ni las uses como si fueran originales.

[Licencia MIT](LICENSE). Usa, entre otros, FastAPI, Pillow, fpdf2 (LGPL), pypdf, pypdfium2 y PDF.js (Apache 2.0), con sus propias licencias.
