# Preparar la Epson L8180

| Entrada física | Papel | Configuración | Uso |
|---|---|---|---|
| **Bandeja 1, cajón frontal superior** | Vacía por ahora | Foto 10 × 15 cm cuando la necesites | Fotografías pequeñas |
| **Bandeja 2, cajón frontal inferior** | Carta normal de 75–80 g/m² | Carta · Papel normal | Documentos, formularios, pruebas y mantenimiento |
| **Alimentador posterior superior** | A4 Becolor glossy 240 g/m² de una cara | A4 · Premium Glossy | Magic, Planechase, juegos e ilustraciones |
| Ranura especial trasera | Vacía | Sin utilizar | Cartulinas especiales futuras |

Epson distingue la bandeja superior para fotografías pequeñas, el cajón inferior para papel de tamaño Carta y el alimentador posterior para distintos formatos. También existe una cuarta entrada especial para papel grueso. [Manual de fuentes de papel de Epson](https://download4.epson.biz/sec_pubs/l8180_series/useg/es/GUID-311A8905-0C48-4D76-8545-E44BAB44DB88.htm).

### Distribución física

```text
                  EPSON L8180
             Vista desde el frente

             ┌──────────────────┐
             │   A4 GLOSSY      │
             │   240 g/m²       │
             │   Brillo arriba  │
             └────────┬─────────┘
                      ↓
        ┌────────────────────────────┐
        │    Alimentador posterior   │
        │                            │
        │        IMPRESORA           │
        │                            │
        ├────────────────────────────┤
        │ Bandeja 1 · Fotos pequeñas │
        ├────────────────────────────┤
        │ Bandeja 2 · CARTA NORMAL   │
        └────────────────────────────┘
```

### Configuración que debes realizar en la pantalla

Entra en **Configuración → Config. de la impresora → Configuración de fuente de papel → Configuración de papel**.

1. Registra la bandeja 2 como **Carta y Papel normal**.
2. Registra el alimentador posterior como **A4 y Premium Glossy**.
3. Guarda ambos como ajustes favoritos.
4. Mantén activados los avisos de discrepancia de papel.
5. Coloca el glossy verticalmente, con la cara brillante hacia arriba, separando las hojas antes de cargarlas.
6. Comienza con cinco hojas glossy por tanda hasta comprobar la alimentación del paquete actual.

| Perfil | Destino CUPS | Entrada |
|---|---|---|
| Magic y fotografía | `L8180wifi/glossy240` | `RearPaperFeed` |
| Documentos | `L8180/bond` | `Cassette2` |
| Mantenimiento | `L8180` | `Cassette2` |

El controlador ESC/P-R debe tener configurada la resolución correspondiente. El estudio solicita una copia, una página por cara y sin reescalado. Usa PMPHOTO_HIGH con COLOR en glossy y PLAIN_NORMAL con MONO o COLOR en Carta. Confirma las capacidades en Impresora y mide una regla de 100 mm. Tolerancia de ±0,5 mm. Si falta la lectura del papel verifica manualmente el panel.

Para reutilizar un hueco, identifica el lote y la hoja en Historial. Usa solo papel con la misma geometría, gira la hoja media vuelta sobre la mesa y mantén visible la cara brillante. Mirando la impresora de frente, el texto queda de cabeza y el borde superior original entra primero. Comprueba las miniaturas y el destino. Esta instrucción se aplica a la reposición de un frente. El software no detecta la posición física.

El temporizador de usuario incluido en systemd comprueba el uso diario y ofrece mantenimiento tras siete días. La unidad usa el ejecutable del repositorio. No se habilita ni reinicia durante la instalación de escritorio. La hoja usa los colores del perfil de papel normal y no ejercita por separado el negro fotográfico.

[Panel de Epson](https://files.support.epson.com/docid/cpd5/cpd59882/source/printers/source/paper_loading/tasks/et8500_8550_l8160_l8180/selecting_paper_source_lcd_et8500_l8180.html) · [lp de CUPS](https://openprinting.github.io/cups/doc/man-lp.html)
