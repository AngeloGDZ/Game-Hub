# Game Hub

Capa a pantalla completa para Windows con widgets de sonido, consumo, reloj, ventanas, navegador, YouTube Music, letra, logros, wiki del juego abierto y builds de Warframe.

Los juegos están en una aplicación aparte, [GLauncher](https://github.com/AngeloGDZ/GLauncher). Si su carpeta está junto a esta, el botón **Juegos** de la barra la abre.

- **Iniciar:** doble clic en `Iniciar Game Hub.bat`, o `python main.py`.
- **Abrir o cerrar:** `Win+G` o `Ctrl+Alt+G`, o el icono junto al reloj. `Esc` o un clic fuera de los widgets también lo cierran.
- **Iniciar con Windows:** casilla en Configuración. Arranca en segundo plano.
- **Salir del todo:** clic derecho en el icono junto al reloj > Salir.
- **Instalar dependencias en otro PC:** `python -m pip install -r requirements.txt`

## Control desde el celular
La app Mando ve el consumo, la temperatura de la GPU y el historial de juego, abre juegos, cambia el volumen y la salida, maneja la música y bloquea, suspende, reinicia o apaga el PC.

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

### Navegador
Navegador propio con Qt WebEngine (Chromium): hasta 8 pestañas, favoritos y barra que admite direcciones o búsquedas en Google. Fijado, solo queda la página.
- **YouTube Music:** con su página abierta aparecen los botones de anterior, pausa y siguiente, y el widget Letra la sigue. La música continúa al cerrar Game Hub, y las teclas multimedia del teclado la controlan.
- **Sin anuncios:** en wikis, guías y demás páginas se bloquean los anuncios y se ocultan sus huecos. El escudo de la barra los permite o los bloquea en el sitio abierto; en YouTube y Twitch vienen permitidos, porque bloquearlos suele cortar el video. Usa las listas de [EasyList y uBlock Origin](https://github.com/uBlockOrigin/uAssets), que se guardan en `%APPDATA%\GameHub\filtros` y se renuevan cada 4 días. La primera vez tarda unos segundos en bajarlas.
- **Cerrar** cierra todas las páginas y libera su memoria; también al desmarcarlo en **Widgets**.
- Tu sesión y los datos de navegación se guardan en `%APPDATA%\GameHub\navegador`, separados de los de Edge.
- No reproduce video protegido (Netflix, Spotify) ni H.264. Dibuja sin la GPU, para no quitársela al juego.

### YouTube Music (Edge)
Usa la ventana real de la app instalada desde Edge, con tu sesión. Arrastra su barra para moverla y los bordes de la ventana para cambiar el tamaño. Sin fijar, se minimiza al cerrar Game Hub y la música sigue. La opacidad del contenido se aplica a toda la ventana.

### Letra
Muestra la letra sincronizada de lo que suena en YouTube Music, en el widget Navegador o en Edge. Viene de [LRCLIB](https://lrclib.net), al que se envían el título, el artista y la duración. Las letras se guardan en `%APPDATA%\GameHub\lyrics`. **Atrasar** y **Adelantar** corrigen el desfase de cada canción. Si no hay letra con tiempos, se muestra el texto y se pasa con la rueda del mouse. El fondo se ajusta al texto de cada línea.

### Logros
Progreso de cada juego de Steam (en todas las cuentas que han iniciado sesión en este PC y las de AccountSwitcher), GOG y EA, del más cercano al 100 % al más lejano. Solo lee los archivos que Steam y GOG Galaxy guardan en este PC.
- **Todos**, **En curso** (sin los completados ni los que están a cero) y **Completados**. **Cuentas** filtra por cuenta de Steam. Para buscar, haz clic en su buscador y escribe.
- **Clic en un juego:** los logros que faltan, del más común al más raro, con su contador si lo tienen.
- **Clic en un logro:** qué pide y dónde buscar una guía. Todas se abren en el widget Navegador: fíjalo para tener la guía junto al juego. **Resumen con IA** es el Modo IA de Google (Gemini) con la pregunta ya hecha; recibe el nombre del juego, el del logro y su descripción, y puede equivocarse.
- Al jugar, muestra solo ese juego y se actualiza cuando Steam anota un logro. Fíjalo para verlo durante la partida.
- Epic, Amazon, Ubisoft y Riot no guardan sus logros en el PC.

### Historial de juego
Horas de cada juego y temperatura de la GPU, por semana, mes o en total. También se ve en Mando.
- Anota solo mientras Game Hub está en ejecución, aunque el widget no se vea, y desde que se instaló esta versión: no trae las horas anteriores.
- Cuenta el tiempo con el juego abierto, también en pausa. No cuenta el PC suspendido ni las partidas de menos de un minuto.
- Reconoce los juegos de las bibliotecas que lee GLauncher. La temperatura necesita una GPU NVIDIA.
- Se guarda en `%APPDATA%\GameHub\historial.json` y no sale de tu red. Borra ese archivo con Game Hub cerrado para empezar de cero.

### Wiki del juego
Aparece con un juego abierto y busca en su wiki. Las páginas se abren en el widget Navegador.
- **Escribir:** haz clic en su buscador y escribe; `Enter` abre el primer resultado. La última fila busca el texto tal cual.
- **Capturar** o `Alt+|` (la tecla a la izquierda del 1): congela la pantalla para marcar un nombre con el mouse. Si el resultado es claro abre su página; si no, muestra los más parecidos. `Esc` o clic derecho cancelan.
- **Qué wiki:** se busca en Wikidata, wiki.gg y Fandom, que reciben el nombre del juego o su número de Steam, y luego el texto que busques. Si no la encuentra o no es la correcta, abre la buena en el Navegador y pulsa **Usar la página abierta**. Se recuerda en `%APPDATA%\GameHub\wikis.json`.
- Muchas wikis solo están en inglés y necesitan los nombres en ese idioma. Las que tienen versión en español se buscan en los dos.
- **Warframe** usa su [wiki oficial](https://wiki.warframe.com) y admite los nombres en español o inglés. Vienen de las listas públicas de Digital Extremes, se guardan en `%APPDATA%\GameHub\warframe.json` y se revisan una vez al día.
- El texto se lee en el PC con el lector de Windows; la imagen no se guarda ni se envía. No toca la memoria ni los archivos del juego, pero algunos, como Warframe, no autorizan expresamente ningún programa externo: su uso es bajo tu responsabilidad.

### Builds de armas
Solo con Warframe abierto. Escribe o captura el nombre de un arma y elige dónde buscar: resumen con IA, YouTube, guías o Overframe. Overframe no admite el navegador de Game Hub y se abre en el tuyo. Sin texto muestra las últimas armas consultadas.

Las preferencias se guardan en `%APPDATA%\GameHub\config.json`.

## Limitaciones
- `Win+G` solo abre Game Hub mientras está en ejecución, y no responde si la ventana activa corre como administrador y el hub no.
- Los widgets pueden no verse sobre juegos en pantalla completa exclusiva; usa ventana sin bordes.
- Cambiar la salida predeterminada usa una interfaz no documentada de Windows (`IPolicyConfig`).
- Las ventanas que corren como administrador solo se pueden fijar si el hub también lo hace.
