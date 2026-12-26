# Producto

Impresión conserva el arte elegido y coloca cada pieza en milímetros. El tamaño de pantalla es orientativo. La medida final se comprueba en papel con la regla.

## Cartas

**Añadir** es una sola caja: pega un enlace o una lista, o suelta archivos de cualquier tipo, también mezclados. El formato se reconoce por el contenido. Primero se busca el identificador de Scryfall, luego edición y número, luego nombre y edición, y por último solo el nombre: inglés, papel, alta resolución, marco normal y la más reciente. Los nombres se comparan de forma exacta. Lo que no aparece queda en una lista con **Buscar**, y si la edición pedida no existe se avisa cuál se usó.

En **Repartir** cada carta va a una columna: **Papel brillante** (al empezar, A4 en la entrada posterior), **Papel normal** (al empezar, Carta en la bandeja 2) o **Ya la tengo**. Se arrastra una o varias, o se usan las teclas `1`, `2` y `3` y los botones. Se puede mover solo una parte de las copias. Los filtros agrupan por tipo, categoría, etiqueta y calidad. Deshacer y rehacer conservan hasta 40 cambios.

Al abrir una carta aparecen todas sus ediciones. Cambiarla conserva cantidad, papel y posición. **Llenar** recorta lo mínimo y **Completa** muestra la imagen entera con borde. Cada carta indica si es nítida (300 ppp o más), justa (250 a 299) o baja. Para las bajas se propone la misma edición en alta resolución y se ve el antes y el después; nada cambia sin confirmar.

Cada papel tiene sus hojas, su costo y su tirada. Junto a cada carta se imprime su orden (`2-5`: hoja 2, casilla 5) y en el margen el orden de corte. Nunca se imprime sobre la carta. En papel normal, con 1 mm de separación, caben nueve cartas y solo se numeran los cortes. Se desactiva en el formato del proyecto.

Un Word se lee en orden, con todas sus repeticiones, recortes y tamaños. Al soltar un PDF en cuadrícula, revisa las guías de la primera página y corrige filas, columnas, márgenes y separación. No se ejecutan macros.

**Copiar o guardar lista** escribe texto, CSV, Arena o MTGO `.dek`, que se pueden volver a importar.

Los avisos de resolución son estimaciones basadas en píxeles originales, contraste de bordes y metadatos. El remuestreo no recupera detalles perdidos. Verifica el texto acercando la hoja con +. Un recorte ambiguo exige revisión explícita.

## Juegos de mesa

**Escribir una carta** crea cartas, ayudas y tableros de una hoja con vista previa en vivo. El texto usa marcas sencillas, y cada una tiene su botón:

| Marca | Resultado |
|---|---|
| `# Título` | Empieza un recuadro. `#!` lo titula en rojo y `#+` en verde. `# Título \| nota` añade una nota a una tira |
| `- texto` | Punto |
| `[ ] texto` | Casilla para marcar |
| `___ Fecha` | Línea para escribir a mano |
| `\| 1 \| 2 \| *3 \|` | Tira de casillas. `*` resalta una y `~` deja un hueco |
| `---` | En un tablero, los recuadros siguientes van en otra fila |
| `**texto**` | Negrita |

Si el texto no cabe, la letra se reduce hasta 5,5 puntos; por debajo se pide acortarlo. Un símbolo que la letra no tiene se avisa en vez de imprimirse en blanco. **Editar texto y dorso** rehace la carta y conserva su papel, su lugar y sus copias. Lo que no se guardó queda como borrador en ese equipo.

El dorso escrito se imprime al elegir dos caras. En una sola cara no ocupa otra casilla.

**Partir un tablero** reparte la primera página de un PDF, o una imagen, en 2, 3 o 4 hojas con solape para pegarlas, o en las que hagan falta a tamaño real. Antes de añadirlas muestra los cortes y cuánto se reduce.

Un mazo `.toml` se suelta como cualquier otro archivo:

```toml
[mazo]
nombre = "Eventos"
tamano = "normal"        # normal 65x100, grande 103x128, hoja, o una medida como 63x88
pie = "Mi juego"

[mazo.dorso]
titulo = "Evento"
fondo = "azul"           # neutro, azul, rojo, verde, claro

[[carta]]
id = "E-1"
titulo = "Niebla"
marca = "I"
cantidad = 2
contenido = """
# Efecto
- Nadie se mueve esta ronda.
"""
```

## Costos

El presupuesto usa el precio del paquete y el área de tinta relativa a 66 × 91 mm. La referencia de septiembre de 2026 es 19.900 COP por 15 hojas glossy y 126,40 COP por imagen de referencia. El precio sugerido para STORM fue de 21.000 COP. Corte, papel normal y tinta documental empiezan en cero por falta de cotización. Edita estos valores en **Ajustes** antes de ofrecer un precio. El consumo calculado por intentos sustituye la reserva del 10 % por las repeticiones observadas. Una hoja parcial se estima como completa. Reponer una carta en un hueco solo suma tinta y el corte configurado.

## Papel, color y caras

Cada uso (cartas brillantes, cartas normales, documentos y fotos) recuerda tamaño, tipo, entrada, color, calidad y caras. Nada se deduce del tamaño: Carta sale a color salvo que se elija gris. Con dos caras, cada carta lleva detrás su propio dorso o el dorso común del proyecto. Si la impresora no voltea ese papel, se imprimen los frentes y luego los dorsos.

El papel se confirma una vez. Vuelve a preguntar si cambia lo que informa el panel, si el trabajo pide otro papel o al pulsar **Cambié el papel**.
