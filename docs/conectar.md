# Conectar la Epson L8180

La aplicación imprime por WiFi hablando directamente con la impresora (IPP). No necesita el controlador de Epson ni una cuenta.

## Primera vez

1. Enciende la impresora y espera su pantalla de inicio.
2. Conecta el equipo al mismo WiFi que la impresora. No sirve una red de invitados.
3. En Inicio pulsa **Conectar la impresora**. La búsqueda empieza sola y tarda unos segundos.
4. En **EPSON L8180 Series** pulsa **Conectar**. Verás el papel de cada bandeja y la tinta, y la aplicación te propone una hoja de prueba.

## Si no aparece

- **Mira la dirección en la impresora.** Toca el icono de red en su pantalla, o entra en **Configuración → Estado de la red**. Copia la dirección IP y escríbela en **Escribir la dirección a mano**.
- **Permisos.** En Mac, acepta el aviso para acceder a la red local, o actívalo en **Ajustes del Sistema → Privacidad y seguridad → Red local**. En Windows, comprueba que la red esté marcada como **privada**.
- **VPN.** Desconéctala mientras imprimes.
- **La impresora cambió de dirección.** En **Impresora → Cambiar de impresora** pulsa **Buscar**.

## Papel

| Entrada | Papel | Uso |
|---|---|---|
| Alimentador posterior | A4 fotográfico brillante, brillo hacia arriba | Cartas y fotos |
| Bandeja 2, cajón inferior | Carta, papel normal | Cartas en papel normal y documentos |

Es la configuración inicial. Se cambia en **Impresora → Qué papel usa cada cosa**.

El papel que la impresora cree tener se registra en su pantalla, en **Configuración → Config. de la impresora → Configuración de fuente de papel → Configuración de papel**. Si no coincide, la aplicación lo avisa y pide confirmarlo una vez.

## Primera hoja

1. Carga una sola hoja.
2. En **Impresora → Calibrar medidas**, imprime la regla y mídela. Debe dar 100 mm, con una tolerancia de medio milímetro.
3. Imprime al tamaño real. La aplicación ya envía la hoja sin reescalar.

Si dos equipos comparten la impresora, la aplicación espera a que termine el trabajo del otro antes de enviar cada hoja.

## Calidad

Por WiFi la impresora recibe la hoja a 360 ppp, el máximo que admite este camino. Las imágenes de Scryfall tienen unos 300 ppp a tamaño de carta. En Linux, si existen las colas de CUPS descritas en [la guía de la L8180](epson-l8180.md), se usan a 720 ppp.
