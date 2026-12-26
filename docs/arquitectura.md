# Arquitectura

`impresion.desktop` usa un bloqueo de fichero por modo y carpeta. Abre la dirección en una ventana de Chromium con perfil propio en `local/ventana`. Cada página mantiene abierta `/api/session` y `session.Presence` cuenta esas conexiones: seis segundos después de la última, si no hay tirada activa, el servidor termina. Con `--no-browser` no se apaga solo. FastAPI y Uvicorn se ejecutan en un proceso de loopback por modo. No usar varios workers. El servidor valida Host, origen y la cabecera X-Estudio en mutaciones. La interfaz se sirve desde `src/impresion/web`. PDF.js y su licencia están en `src/proxies/web/static/vendor/pdfjs`. No se carga código desde CDN.

| Módulo | Responsabilidad |
|---|---|
| domain | Perfiles del servidor, transformación física, revisión y caché por hoja |
| images | Máscaras de esquina, filete Word, detalle, proporciones, sangrado y Lanczos |
| layout | `compose` dibuja cartas y tableros escritos, `split` parte un tablero en hojas. Casillas, guías, PDF por hoja, dúplex de documentos, fotos y regla |
| storage | Metadatos SQLite, PDF por SHA-256, originales por contenido y proyectos JSON atómicos |
| importers | `gather` recibe cualquier fuente y elige lector: `decks` (formatos), `links` (sitios), `word`, `grid`. `resolve` identifica cada carta con reglas fijas y `improve` propone imágenes más nítidas |
| system | Diferencias entre Linux, Windows y Mac: carpetas, bloqueo, navegador y avisos |
| printer | `device` (CUPS y simulador), `direct` (IPP por WiFi) y `wire` (mensajes IPP y PWG Raster). Opciones ESC/P-R, capacidades, estado IPP, cola persistente, recuperación y simulación |
| pricing y maintenance | Cotización, consumo estimado y último uso observado |
| agent | Comando JSON para agentes sobre la misma API. Sin impresión |
| session | Ventanas abiertas y apagado automático |
| api y web | Rutas, estado del proceso, editor, diálogos y vista previa |

Los paquetes `proxies` e `impresora` mantienen sus comandos y pruebas. Se reutilizan modelos Pydantic, importadores, optimización de hojas mixtas, almacenamiento, IPP, temporizador y parches de mantenimiento. `proxies ui` inicia el estudio. Las rutas históricas de impresión directa quedan fuera de la aplicación principal. Los módulos de compatibilidad se conservan para las pruebas del contrato anterior.

## Datos

En `local/estudio.sqlite`, records contiene pares (tipo, id) y valores JSON para settings, calibration, catalog, sheet, cache, snapshot y run. Los proyectos se guardan en `proyectos/` y los recursos en `imagenes/`. Los SHA originales se verifican al componer. Cada versión congela el perfil, la revisión, las coordenadas, los identificadores de imagen y los hashes del PDF de cada hoja. Un cambio de geometría o de algoritmo debe invalidar las claves de versión y hoja en domain/studio.py. Al imprimir se verifica el contenido antes de enviarlo. El PDF conjunto de exportación concatena las hojas del lote.

El proceso persiste el intento con título neutro antes de llamar a lp. La operación de envío acepta el mismo identificador de versión sin duplicar la tirada. Una repetición requiere indicar su tirada anterior. Solo avanza una hoja por vez. El trabajador de fondo reconcilia trabajos por título en CUPS y Epson. Nunca deduce éxito de una desaparición de la cola. Si el proceso se reinicia, las versiones privadas pierden el contenido. Hay que cerrar las hojas pendientes y volver a cargar los archivos necesarios.

## Papel y disponibilidad

`Cups.inspect` separa dos respuestas. `ready` indica si la impresora puede recibir una hoja y `message` explica por qué no. `paper` y `tray` comparan lo que pide el perfil con `media-col-ready`, que es el registro del panel y no una detección física. Si difieren, `Queue.guard` exige la confirmación de la persona. La Epson anuncia el posterior como `rear` y la bandeja 2 como `main`.

## Impresión directa

`create_app` usa las colas de CUPS `L8180wifi` si existen. En cualquier otro equipo usa `direct.Direct`, con las mismas funciones `inspect`, `submit` y `poll`. La hoja sale del mismo PDF de la vista previa, a 360 ppp, y se consulta `Validate-Job` antes de enviarla. La L8180 exige conexión cifrada (responde 426 sin ella) con un certificado propio, y rechaza `printer-resolution` con papel fotográfico. Solo se aceptan direcciones de red local. Antes de cada hoja se comprueba que la impresora no tenga trabajos de otros equipos.

## Interfaz

Módulos ES sin compilación. `app.js` contiene rutas y eventos, y cada vista exporta sus acciones, que se invocan con `data-action`. La dirección (`#Cartas`, `#proyecto/ID`, `#tirada/ID`) permite recargar y volver atrás. Se ejecuta una operación a la vez y lo último que se pulsa durante una carga espera su turno. `patch` solo reemplaza lo que cambió durante el seguimiento de una tirada.

## API

Las rutas tienen el prefijo `/api`. Las operaciones de escritura desde la interfaz incluyen `X-Estudio: 1`. La especificación se sirve en `/openapi.json`.

- GET dashboard, profiles, printer/status y documents/today. PUT profiles guarda ajustes y costos.
- CRUD projects, projects/{id}/items, import y scryfall. POST import/grid con preview devuelve la propuesta antes de extraer. POST projects/{id}/preflight y prepare calculan y validan las hojas. El parámetro back selecciona una pieza en papel normal.
- POST documents, photos, calibration y maintenance devuelven una versión. GET snapshots/{id}/pdf?n=1 entrega los mismos bytes que recibe el adaptador. Sin n se exporta el conjunto.
- POST runs inicia una versión aprobada. GET runs/{id} y costs/{id} muestran avance y costos. POST runs/{id}/pause, resume, recover, replace, confirm o close operan sobre la tirada. POST simulator solo admite escenarios en modo simulado.

El catálogo respeta una pausa global tras HTTP 429, limita las consultas, agrupa identificadores y conserva resultados. Consultar las [reglas de Scryfall](https://scryfall.com/docs/faqs/i-m-having-trouble-accessing-the-scryfall-api-or-i-m-blocked-17) antes de modificar los límites.

## Archivos y equipos ajenos

- El XML de mazos y de Word se lee sin entidades (`parse_xml`, en `proxies/importers/base.py`).
- La Epson crea su propio certificado y ninguna autoridad lo firma. Al conectarla se guarda su huella y después solo se habla con esa impresora. Si la huella cambia no se envía nada y se pide conectarla otra vez.
