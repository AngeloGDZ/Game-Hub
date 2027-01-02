# Game Hub

Capa a pantalla completa para Windows con widgets de sonido, consumo, reloj, ventanas, YouTube Music, letra, logros y wiki de Warframe.

Los juegos están en una aplicación aparte, [GLauncher](https://github.com/AngeloGDZ/GLauncher). Si su carpeta está junto a esta, el botón **Juegos** de la barra la abre.

- **Iniciar:** doble clic en `Iniciar Game Hub.bat`, o `python main.py`.
- **Abrir o cerrar:** `Win+G` o `Ctrl+Alt+G`, o el icono junto al reloj. `Esc` o un clic fuera de los widgets también lo cierran.
- **Iniciar con Windows:** casilla en Configuración. Arranca en segundo plano.
- **Salir del todo:** clic derecho en el icono junto al reloj > Salir.
- **Instalar dependencias en otro PC:** `python -m pip install -r requirements.txt`

## Control desde el celular
La app Mando ve el consumo, la temperatura de la GPU y el historial de juego, abre juegos, cambia el volumen y la salida, muestra y maneja la música, cambia el modo de energía de Windows y bloquea, suspende, reinicia o apaga el PC.

1. **Configuración > Control desde el celular.** Aparecen el código y la dirección de este PC. Viene apagado.
2. Si Windows pregunta por el firewall, permite el acceso en **redes privadas**. La red de tu casa tiene que estar marcada como privada en Windows.
3. Escribe el código en Mando, con el celular en el mismo WiFi.

- Funciona mientras Game Hub está en ejecución, aunque no se vea. Un PC apagado o suspendido no se puede encender desde el celular.
- Apagar y reiniciar esperan 30 segundos y se pueden cancelar. No cierran a la fuerza un programa con cambios sin guardar.
- El código no se envía: con él se firman las órdenes y las respuestas (`remote.py`), que no van cifradas. **Cambiar código** desconecta los celulares que usan el anterior. Queda guardado en `config.json`.
- Usa los puertos TCP 47800 y UDP 47801, y solo atiende a equipos de la red local.

## Widgets
- Con Game Hub abierto, arrastra cada widget desde cualquier zona libre.
- Arrastra un borde o una esquina para cambiar su tamaño. La hora y la letra crecen con él. YouTube Music se cambia desde los bordes de su ventana.
- **Fijar** lo deja visible, e inmóvil, al cerrar Game Hub.
- La ruedita de cada widget ajusta su propia opacidad, del fondo y del contenido.
- **Widgets** elige cuáles se muestran. **Configuración** permite que el mouse atraviese los fijados, iniciar con Windows y restablecer posiciones y tamaños.

### YouTube Music
Usa la ventana real de la app instalada desde Edge, con tu sesión. Arrastra su barra para moverla y los bordes de la ventana para cambiar el tamaño. Sin fijar, se minimiza al cerrar Game Hub y la música sigue. La opacidad del contenido se aplica a toda la ventana.

#### Listas y buscador en Mando
Con la extensión de la carpeta `extension`, Mando busca en YouTube Music, muestra tus listas y la cola, elige canciones, adelanta y marca "me gusta". Usa la sesión que ya tienes abierta: no pide tu cuenta ni guarda claves.

1. En Edge, abre `edge://extensions` y activa **Modo de desarrollador**.
2. **Cargar desempaquetada** > elige la carpeta `extension`. No la muevas ni la borres después.
3. Cierra YouTube Music y ábrelo de nuevo.

- Funciona con **Control desde el celular** activado y YouTube Music abierto, aunque esté minimizado.
- Solo entra a `music.youtube.com` y solo habla con Game Hub, en este PC (puerto 47802, `musiclink.py`).
- Al tocar una lista, la página carga de nuevo y la música se corta unos segundos. Una canción suelta entra a la cola sin cortes.
- Al actualizar Game Hub, toca **Volver a cargar** en la tarjeta de la extensión y abre de nuevo YouTube Music.
- No usa una vía oficial de YouTube: si cambian la página, puede dejar de funcionar hasta ajustarla (`pagina.js`).

### Letra
Muestra la letra sincronizada de lo que suena en YouTube Music. Viene de [LRCLIB](https://lrclib.net), al que se envían el título, el artista y la duración. Las letras se guardan en `%APPDATA%\GameHub\lyrics`. **Atrasar** y **Adelantar** corrigen el desfase de cada canción. Si no hay letra con tiempos, se muestra el texto y se pasa con la rueda del mouse. El fondo se ajusta al texto de cada línea.

### Logros
Progreso de cada juego de Steam (en todas las cuentas que han iniciado sesión en este PC y las de AccountSwitcher), GOG y EA, del más cercano al 100 % al más lejano. Solo lee los archivos que Steam y GOG Galaxy guardan en este PC.
- **Todos**, **En curso** (sin los completados ni los que están a cero) y **Completados**. **Cuentas** filtra por cuenta de Steam. Para buscar, haz clic en su buscador y escribe.
- **Clic en un juego:** los logros que faltan, del más común al más raro, con su contador si lo tienen.
- **Clic en un logro:** qué pide y dónde buscar una guía. **Resumen con IA** la abre en el widget Guía; las demás, en el navegador.
- Al jugar, muestra solo ese juego y se actualiza cuando Steam anota un logro. Fíjalo para verlo durante la partida.
- Epic, Amazon, Ubisoft y Riot no guardan sus logros en el PC.

### Historial de juego
Horas de cada juego y temperatura de la GPU, por semana, mes o en total. También se ve en Mando.
- Anota solo mientras Game Hub está en ejecución, aunque el widget no se vea, y desde que se instaló esta versión: no trae las horas anteriores.
- Cuenta el tiempo con el juego abierto, también en pausa. No cuenta el PC suspendido ni las partidas de menos de un minuto.
- Reconoce los juegos de las bibliotecas que lee GLauncher. La temperatura necesita una GPU NVIDIA.
- Se guarda en `%APPDATA%\GameHub\historial.json` y no sale de tu red. Borra ese archivo con Game Hub cerrado para empezar de cero.

### Warframe
Busca mods, armas, recursos y demás objetos por su nombre en español o inglés, y abre su página de la [wiki oficial](https://wiki.warframe.com) en el widget Guía. El widget y su atajo solo están disponibles con el juego abierto.
- **Escribir:** haz clic en su buscador y escribe; `Enter` abre el primer resultado. La última fila busca el texto tal cual en la wiki.
- **Capturar** o `Alt+|` (la tecla a la izquierda del 1): congela la pantalla para marcar el nombre con el mouse. Si el resultado es claro abre su página; si no, muestra los más parecidos. `Esc` o clic derecho cancelan.
- El texto se lee en el PC con el lector de Windows; la captura no se guarda ni se envía. No toca la memoria ni los archivos del juego, pero Digital Extremes no autoriza expresamente ningún programa externo: su uso es bajo tu responsabilidad.
- Los nombres vienen de las listas públicas de Digital Extremes, se guardan en `%APPDATA%\GameHub\warframe.json` y se revisan una vez al día.

### Guía
Navegador integrado para la wiki de Warframe y el Modo IA de Google (Gemini), que se abre con la pregunta sobre el logro ya hecha. Escribe en su cuadro para seguir preguntando. Google recibe el nombre del juego, el del logro y su descripción. **Cerrar** libera su memoria. Sus datos de navegación se guardan en `%APPDATA%\GameHub\web`. La IA puede equivocarse.

Las preferencias se guardan en `%APPDATA%\GameHub\config.json`.

## Limitaciones
- `Win+G` solo abre Game Hub mientras está en ejecución, y no responde si la ventana activa corre como administrador y el hub no.
- Los widgets pueden no verse sobre juegos en pantalla completa exclusiva; usa ventana sin bordes.
- Cambiar la salida predeterminada usa una interfaz no documentada de Windows (`IPolicyConfig`).
- Las ventanas que corren como administrador solo se pueden fijar si el hub también lo hace.
