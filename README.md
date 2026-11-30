# EnlaceTech

App de escritorio (macOS, Windows y Linux) para guardar enlaces de Rapidgator y
descargarlos en cuanto se pueda.

- Guarda los enlaces que pegues.
- Cada cierto tiempo pregunta a Rapidgator si ya se pueden descargar.
- Si se puede, muestra el botón **Descargar**. Si no, muestra el motivo: una
  explicación en español y el mensaje original de Rapidgator.
- Con **Descarga automática** activada, descarga sola cada archivo en cuanto
  se puede, sin pulsar nada.
- Descarga a la carpeta que elijas (por defecto, Descargas del sistema).
- Envía una notificación del sistema cuando un enlace que estaba en espera ya
  se puede descargar (se puede apagar en Ajustes).

Hecha con Tauri 2, React 19 y Material UI 9.

## Requisitos

- Node.js 20 o superior.
- Rust (https://rustup.rs).
- Los requisitos de Tauri para tu sistema: https://tauri.app/start/prerequisites/
- En Linux, además, `libdbus-1-dev` (lo usa el llavero del sistema).

Hasta ahora solo se ha compilado y probado en macOS.

## Uso

```bash
npm install
npm run tauri dev      # abre la app en modo desarrollo
npm run tauri build    # genera el instalador para el sistema en el que estás
```

La primera compilación tarda unos minutos; las siguientes, segundos.

## Instalador

`npm run tauri build` deja los resultados en `src-tauri/target/release/bundle/`.
En macOS:

- `dmg/EnlaceTech_<versión>_<arquitectura>.dmg`: el instalador. Se abre y se
  arrastra EnlaceTech a Aplicaciones.
- `macos/EnlaceTech.app`: la app sin empaquetar.

El instalador solo sirve para la arquitectura del equipo donde se compiló
(`aarch64` es Apple Silicon). Para Macs con Intel:
`npm run tauri build -- --target x86_64-apple-darwin`.

La app lleva una firma local (ad hoc), suficiente para usarla en el Mac donde
se compiló. Para repartirla a otras personas hace falta firmarla con una cuenta
de Apple Developer y notarizarla; sin eso, macOS la bloquea al descargarla.

`CI=true npm run tauri build` genera el `.dmg` sin pedir permiso para controlar
Finder (el instalador queda igual, sin la disposición decorada de la ventana).

`npm run dev` abre solo la interfaz en el navegador, con datos de ejemplo, para
trabajar en el diseño sin compilar Rust. Añade `?signedout`, `?empty`, `?free`,
`?limit` o `?auto` a la URL para ver esos estados.

```bash
cd src-tauri && cargo test   # pruebas del backend
```

### Probar sin gastar descargas de una cuenta real

`dev/mock_rapidgator.py` imita la API de Rapidgator con una cuenta gratuita:
cada enlace de descarga que entrega cuenta para un límite por hora y, al
llenarlo, responde con el mismo mensaje que Rapidgator.

```bash
python3 dev/mock_rapidgator.py --limit 1
```

```bash
ENLACETECH_API_BASE=http://127.0.0.1:8787/api/v2 npm run tauri dev
```

Acepta cualquier correo y contraseña; no escribas los reales. `GET /stats`
dice cuántas veces se llamó a cada operación y `POST /hour` simula que pasó una
hora. Para ver cómo responde la app cuando una descarga va mal: `--speed 300`
(descargas lentas, a 300 KB/s), `--reject 2` (las 2 siguientes reciben una
página web en vez del archivo) y `--cut 1` (la siguiente se corta a la mitad).
Se pueden cambiar en marcha con `POST /set?speed=300&cut=1`. Solo las compilaciones de desarrollo leen `ENLACETECH_API_BASE`; la app
instalada siempre habla con Rapidgator.

## Cómo funciona

Usa la API oficial de Rapidgator (https://rapidgator.net/article/api):

| Para qué | Llamada |
| --- | --- |
| Iniciar sesión y obtener el token | `user/login` |
| Datos de la cuenta (plan, tráfico) | `user/info` |
| Saber si los enlaces existen (hasta 25 por llamada) | `file/check_link` |
| Pedir el enlace de descarga, o el motivo del rechazo | `file/download` |

La API no tiene una página donde copiar un token: el token se obtiene al
iniciar sesión con correo y contraseña, y caduca. Por eso la app pide iniciar
sesión en **Ajustes**.

Un enlace se considera descargable cuando `file/download` devuelve una URL. Si
devuelve un error, ese mensaje es el motivo que se muestra.

### El límite de las cuentas gratuitas

En una cuenta gratuita, cada vez que `file/download` entrega una URL cuenta
como una descarga para el límite por hora, se descargue o no el archivo. Y no
hay otra forma de saber si la cuenta puede descargar. Por eso:

- La URL que entrega Rapidgator **se guarda y es la que se usa al descargar**.
  Comprobar y descargar un archivo gasta una sola descarga, no dos.
- Un enlace que ya tiene su URL no se vuelve a pedir, ni en las rondas
  automáticas ni al pulsar «Comprobar ahora»; solo se confirma que el archivo
  sigue existiendo.
- Cuando Rapidgator responde que se alcanzó el límite, la app deja de pedir
  descargas para los demás enlaces (recibirían la misma respuesta) y espera a
  que el límite se libere. Si la última descarga la pidió la app, sabe cuándo
  se cumple la hora; si no, reintenta cada 20 minutos.
- Si la URL guardada ya no sirve al descargar (pueden caducar), se pide otra
  una sola vez. Si la URL se acaba de entregar y aun así no sirve, no se pide
  otra: tendría el mismo resultado y gastaría una descarga más.

Esto implica que, con un límite pequeño, la app «reserva» la descarga para el
primer enlace en espera de la lista. Conviene descargarlo pronto.

Para no cargar los servidores de Rapidgator, como pide su documentación:

- El intervalo mínimo entre comprobaciones automáticas es de 5 minutos.
- Si la sesión caduca, se renueva una sola vez. Si Rapidgator rechaza la
  contraseña, no se insiste (los intentos repetidos bloquean la IP).

## Descarga automática

El interruptor **Descarga automática**, arriba de la lista de enlaces (y en
Ajustes), vale para toda la lista: cada archivo se descarga en cuanto queda
«Lista para descargar», sin pulsar Descargar. Al activarlo empiezan también los
que ya estaban listos.

- Con una cuenta gratuita se descargan de uno en uno, porque Rapidgator no
  permite más; con premium, hasta tres a la vez. Los demás esperan en cola y
  empieza primero el que tiene la URL de descarga más antigua.
- Si una descarga falla, se reintenta en la siguiente comprobación. Tras tres
  intentos automáticos fallidos seguidos, ese archivo se deja para reintentarlo
  a mano: cada intento puede gastar una descarga del límite de la cuenta.
- Si cancelas una descarga, ese archivo no vuelve a empezar solo. Pulsa
  Descargar cuando quieras retomarlo.
- Apagar y encender el interruptor vuelve a incluir todos los archivos.

## Avisos

Cuando una comprobación encuentra enlaces que pasaron a estar disponibles, la
app envía una notificación con sus nombres. También avisa cuando termina una
descarga. Con la descarga automática activada no avisa de que un enlace está
disponible (ya lo está descargando), solo de que terminó o de que dejó de
intentarlo. No envía avisos si la ventana de EnlaceTech está en primer plano,
porque ahí ya se ve en la lista.

En macOS, con `npm run tauri dev` las notificaciones llegan a nombre de
**Terminal**, porque la app aún no está empaquetada. Con la app instalada
(`npm run tauri build`) llegan a nombre de EnlaceTech.

## En segundo plano

Al cerrar la ventana, la app no termina: la ventana se oculta y EnlaceTech
sigue comprobando desde su icono en la barra de menús (macOS) o en la bandeja
del sistema (Windows y Linux).

- El menú del icono muestra cómo van los enlaces y permite **Abrir
  EnlaceTech**, **Comprobar ahora** y **Salir**.
- Para cerrar la app del todo: **Salir** en ese menú, o Cmd+Q en macOS.
- En macOS, un clic en el icono del Dock también vuelve a mostrar la ventana.
- Se puede desactivar en **Ajustes → En segundo plano**; entonces cerrar la
  ventana cierra la app.
- Solo hay una copia de la app a la vez: abrirla de nuevo muestra la ventana
  de la que ya está en marcha.
- Si el sistema no tiene bandeja (algunos escritorios de Linux), cerrar la
  ventana cierra la app, para no dejarla oculta sin forma de recuperarla.

## Dónde se guardan las cosas

- **Sesión y contraseña:** en el llavero del sistema (Keychain en macOS,
  Credential Manager en Windows, Secret Service en Linux). Nunca en archivos.
  Guardar la contraseña es opcional.
- **Enlaces y ajustes:** en `enlacetech.json`, dentro de la carpeta de datos de la
  app (`~/Library/Application Support/com.enlacetech.desktop/` en macOS). Ahí
  van también las URL de descarga que Rapidgator ya entregó y aún no se usaron.

## Estructura

```
src/                    interfaz (React + Material UI)
  theme.ts              tema azul marino
  components/           barra lateral, lista de enlaces, ajustes
  lib/bridge.ts         llamadas al backend
  lib/mock.ts           datos de ejemplo, solo en desarrollo
src-tauri/src/          backend (Rust)
  rapidgator.rs         cliente de la API
  engine.rs             lista de enlaces, comprobaciones y descargas
  secrets.rs            llavero del sistema
  tray.rs               icono y menú de la barra de menús / bandeja
  lib.rs                comandos que la interfaz puede llamar
dev/mock_rapidgator.py  Rapidgator simulado para pruebas
```

## Licencia

[MIT](LICENSE).
