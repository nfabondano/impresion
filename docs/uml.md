# Modelo conceptual y secuencia de impresión

```mermaid
classDiagram
    class Proyecto {
        id
        nombre
        tipo
        version
        duplicar()
        guardar()
    }
    class Carta {
        nombre
        cantidad
        idioma
        edicion
        numero
    }
    class Imagen {
        sha256
        ancho
        alto
        calidad
        origen
        normalizar()
    }
    class PerfilImpresion {
        papel
        bandeja
        resolucion
        dimensiones
        separacion
        sangrado
        validar()
    }
    class Calibracion {
        offsetX
        offsetY
        escala
        fecha
    }
    class Documento {
        paginas
        formato
        copias
    }
    class Tirada {
        id
        estado
        versionProyecto
        preparar()
        pausar()
        reanudar()
    }
    class Hoja {
        numero
        estado
        pdfHash
    }
    class Casilla {
        x
        y
        ancho
        alto
        cara
        ocupada
    }
    class Intento {
        cupsId
        epsonId
        estado
        fecha
    }
    class Impresora {
        modelo
        conexion
        consultarEstado()
        enviar()
    }
    class Costos {
        papel
        tinta
        merma
        utilidad
        calcular()
    }

    Proyecto "1" *-- "*" Carta
    Proyecto "1" *-- "*" Documento
    Carta "1" --> "1..2" Imagen
    Proyecto --> PerfilImpresion
    PerfilImpresion --> Calibracion
    Proyecto "1" --> "*" Tirada
    Tirada "1" *-- "*" Hoja
    Hoja "1" *-- "*" Casilla
    Casilla --> Imagen
    Hoja "1" --> "*" Intento
    Intento --> Impresora
    Tirada --> Costos
```

### Flujo de impresión

```mermaid
sequenceDiagram
    actor U as Usuario
    participant UI as Aplicación
    participant S as Scryfall
    participant M as Motor de composición
    participant DB as SQLite
    participant C as CUPS
    participant E as Epson L8180

    U->>UI: Importar proyecto
    UI->>S: Consultar imágenes pendientes
    S-->>UI: Ediciones e imágenes
    UI->>M: Normalizar y distribuir
    M-->>UI: PDF y validaciones
    UI-->>U: Vista previa y costo
    U->>UI: Imprimir
    UI->>DB: Congelar configuración y hojas
    UI->>E: Consultar papel y estado
    loop Una hoja física cada vez
        UI->>C: Enviar trabajo
        C-->>UI: Identificador
        UI->>DB: Registrar intento
        UI->>E: Comprobar progreso
        E-->>UI: Estado disponible
        UI->>DB: Actualizar hoja
    end
    UI-->>U: Resultado y consumo
```

## Recuperación de hojas

```mermaid
stateDiagram-v2
    [*] --> Preparada
    Preparada --> Enviada
    Enviada --> Imprimiendo
    Imprimiendo --> Terminada
    Imprimiendo --> SinAvance
    Imprimiendo --> EsperandoPapel
    EsperandoPapel --> Imprimiendo
    SinAvance --> Verificando
    Verificando --> Imprimiendo
    Verificando --> RequiereRevision
    Terminada --> Incompleta
    Incompleta --> Verificando
    RequiereRevision --> Preparada
    Terminada --> Confirmada
    Confirmada --> [*]
```

Estos diagramas expresan el dominio. En el código, Confirmada se registra en el lote. Revisar incluye resultados electrónicos ambiguos y Sin comunicación permite consultar de nuevo sin enviar otra copia.
