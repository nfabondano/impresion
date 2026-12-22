# Perfiles y tolerancias

Cada uso recuerda su papel. Se cambia en el panel derecho al preparar, o en **Impresora → Qué papel usa cada cosa**. Desde terminal: `impresion agente papel`.

| Al empezar | Cartas, brillante | Cartas, normal | Documentos | Fotos |
|---|---|---|---|---|
| Papel | A4 fotográfico brillante | Carta normal | Carta normal | A4 fotográfico brillante |
| Entrada | Posterior | Bandeja 2 | Bandeja 2 | Posterior |
| Color | Color | Color | Color | Color |
| Caras | Una | Una | Una | Una |

## Combinaciones que acepta la L8180

Comprobadas con `Validate-Job`, que valida sin imprimir. Las reglas viven en `Setup`, en `domain/profiles.py`.

| Papel | Tamaños | Entrada | Gris | Voltea sola |
|---|---|---|---|---|
| Normal | A4 y Carta | Ambas | Sí | Sí |
| Normal | Oficio | Solo posterior | Sí | No |
| Fotográfico brillante | A4, Carta y Oficio | Ambas; Oficio solo posterior | No | No |
| Fotográfico mate | A4 y Carta | Ambas | Sin comprobar | Sí |

Cuando no voltea sola se preparan dos tiradas, frentes y dorsos, y la aplicación indica cómo voltear la pila. Los dorsos de las cartas se colocan en espejo por el lado largo. La posición real de esa segunda pasada está sin comprobar en papel.

## Geometría de las cartas

| Parámetro | Magic | Planechase |
|---|---:|---:|
| Tamaño final | 63 × 88 mm | 88,9 × 127 mm |
| Distribución en A4 | 3 × 3 | 2 × 2 |
| Separación en brillante | **4 mm** | 10 mm |
| Separación en papel normal | 1 mm | 1 mm |
| Sangrado por lado | **0,5 mm** | 0,5 mm |
| Escala | 100 % | 100 % |

En Magic sobre A4 cada área de tinta mide 64 × 89 mm. Las nueve ocupan 200 × 275 mm. El origen es (5, 11) mm y el avance por columna y fila es (68, 93) mm. El centro inferior derecho es (173, 241,5) mm. Las guías exteriores se acortan hasta el límite de 3,5 mm. La línea de corte queda a 5 mm de la siguiente. Las esquinas se redondean físicamente.

## Calibración

El ajuste de escala es 100 dividido por la medida observada y se aplica alrededor del centro de la página. Los desplazamientos positivos van a derecha y abajo sobre la cara impresa. Con volteo automático se corrige el dorso; en dos pasadas se corrige cada una. Hay una medición por tamaño y modo de giro. Empieza en (0, 0) y 100 mm.
