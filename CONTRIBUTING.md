# Cómo colaborar

Abre un *issue* para comentar un fallo o una idea, o envía un *pull request* pequeño y con un solo propósito.

## Preparar

```sh
uv sync
uv run impresion --simulate
```

El simulador nunca imprime. Úsalo siempre al desarrollar.

## Comprobar

| Para | Comando |
|---|---|
| Estilo, tipos, JavaScript y Python | `make -j5 check` |
| La interfaz en un navegador | `make e2e` |
| Solo Python, en Windows | `uv run pytest --ignore tests/visual` |

Un cambio está terminado cuando `make check` pasa. Si toca `web/`, `api/` o `printer/`, también `make e2e`.

## Reglas

- Las pruebas usan datos inventados y no tocan la red ni una impresora real. `tests/fake_printer.py` responde como la L8180.
- Toda la composición usa milímetros. La vista previa y el envío usan los mismos bytes.
- Todo es determinista: nada de coincidencias aproximadas al identificar una carta. Lo que no aparece se informa.
- Una hoja por trabajo. Si no hay acuse, nunca se reenvía sola.
- La interfaz no usa framework, CDN ni compilación. Los colores salen de las variables de `style.css`.
- No incluyas arte de cartas, listas privadas, direcciones de red ni credenciales.

## Añadir un sitio de mazos

Agrega una fila a `SITES` en `src/impresion/importers/links.py` y una respuesta inventada en `tests/unit/test_decks.py`. Si el sitio bloquea lecturas automáticas, no se rodea: explica en `BLOCKED` cómo exportar la lista.
