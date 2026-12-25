# Game Hub

Capa a pantalla completa para Windows con widgets de sonido, consumo, reloj, ventanas, YouTube Music, letra, logros y wiki de Warframe, y un launcher con los juegos de todas tus bibliotecas.

- **Iniciar:** doble clic en `Iniciar Game Hub.bat`, o `python main.py`.
- **Abrir o cerrar:** `Win+G` o `Ctrl+Alt+G`, o el icono junto al reloj. `Esc` o un clic fuera de los widgets también lo cierran.
- **Abrir los juegos:** botón **Juegos** de la barra superior, clic derecho en el icono junto al reloj, o doble clic en `Abrir Juegos.bat`.
- **Iniciar con Windows:** casilla en Configuración. Arranca en segundo plano.
- **Salir del todo:** clic derecho en el icono junto al reloj > Salir.
- **Instalar dependencias en otro PC:** `python -m pip install -r requirements.txt`

## Juegos
Launcher en su propia ventana. Reúne los juegos de Steam, Epic, GOG, Amazon, EA, Ubisoft y Riot; los repetidos salen una vez. Solo lee archivos de este PC: lo instalado viene de cada tienda y las bibliotecas completas, de GOG Galaxy (las que tenga conectadas).
- **Clic** en una portada: su ficha, con horas, logros, tienda y cuenta con la que se abre, favoritos y carpeta.
- **Doble clic**, `Enter` o **Jugar**: abre el juego y minimiza la ventana. Si no está instalado, abre su ficha en Steam o GOG Galaxy.
- **Filtros:** género, tema, año, nota, tiempo jugado, última vez, logros, desarrollador y editora. Dentro de un filtro basta con cumplir una opción; si usas varios filtros, deben cumplirse todos. Los datos vienen de GOG Galaxy; los juegos que no conoce no salen al filtrar por ellos.
- **Excluir de la lista** (**Excluir** en la ficha, o clic derecho) oculta un juego sin desinstalarlo. Está en **Excluidos** para recuperarlo.
- Escribe para buscar en todas las bibliotecas; `Enter` abre el juego seleccionado. `F5` vuelve a leerlas.
- **Cuentas** usa [AccountSwitcher](https://github.com/AngeloGDZ/AccountSwitcher) (`%LOCALAPPDATA%\Programs\AccountSwitcher`). Si un juego necesita otra cuenta, cambia sin preguntar, salvo que haya un juego de esa tienda abierto. La foto en la esquina de la portada indica la cuenta de Steam del juego.
- Cerrar la ventana no cierra Game Hub.

## Widgets
- Con Game Hub abierto, arrastra cada widget desde cualquier zona libre.
- Arrastra un borde o una esquina para cambiar su tamaño. La hora y la letra crecen con él. YouTube Music se cambia desde los bordes de su ventana.
- **Fijar** lo deja visible, e inmóvil, al cerrar Game Hub.
- La ruedita de cada widget ajusta su propia opacidad, del fondo y del contenido.
- **Widgets** elige cuáles se muestran. **Configuración** permite que el mouse atraviese los fijados, iniciar con Windows y restablecer posiciones y tamaños.

### YouTube Music
Usa la ventana real de la app instalada desde Edge, con tu sesión. Arrastra su barra para moverla y los bordes de la ventana para cambiar el tamaño. Sin fijar, se minimiza al cerrar Game Hub y la música sigue. La opacidad del contenido se aplica a toda la ventana.

### Letra
Muestra la letra sincronizada de lo que suena en YouTube Music. Viene de [LRCLIB](https://lrclib.net), al que se envían el título, el artista y la duración. Las letras se guardan en `%APPDATA%\GameHub\lyrics`. **Atrasar** y **Adelantar** corrigen el desfase de cada canción. Si no hay letra con tiempos, se muestra el texto y se pasa con la rueda del mouse. El fondo se ajusta al texto de cada línea.

### Logros
Progreso de cada juego de Steam (en todas tus cuentas de AccountSwitcher), GOG y EA, del más cercano al 100 % al más lejano. Solo lee los archivos que Steam y GOG Galaxy guardan en este PC.
- **Todos**, **En curso** (sin los completados ni los que están a cero) y **Completados**. **Cuentas** filtra por cuenta de Steam. Para buscar, haz clic en su buscador y escribe.
- **Clic en un juego:** los logros que faltan, del más común al más raro, con su contador si lo tienen.
- **Clic en un logro:** qué pide y dónde buscar una guía. **Resumen con IA** la abre en el widget Guía; las demás, en el navegador.
- Al jugar, muestra solo ese juego y se actualiza cuando Steam anota un logro. Fíjalo para verlo durante la partida.
- Epic, Amazon, Ubisoft y Riot no guardan sus logros en el PC.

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
