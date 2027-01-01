---
name: STAY HARD
description: Control local del tiempo de pantalla, oscuro y sin contemplaciones
colors:
  stay-red: "#e10600"
  red-depth: "#2a0806"
  night: "#070708"
  panel: "#111113"
  panel-raised: "#17171a"
  divider: "#1f1f23"
  grid: "#26262a"
  edge: "#3a3a3f"
  chalk: "#f4f4f4"
  bone: "#c3c2b7"
  ash: "#8d8d94"
  productive-green: "#0ca30c"
  neutral-steel: "#6e6e76"
  distracting-ember: "#ec835a"
  blocked-brick: "#d03b3b"
  warning-amber: "#fab219"
  idle-slate: "#394268"
typography:
  display:
    fontFamily: "Ubuntu, Ubuntu Sans, system-ui, sans-serif"
    fontSize: "clamp(36px, 4.4vw, 64px)"
    fontWeight: 900
    lineHeight: 1
    letterSpacing: "-0.01em"
  headline:
    fontFamily: "Ubuntu, Ubuntu Sans, system-ui, sans-serif"
    fontSize: "clamp(64px, 7.2vw, 108px)"
    fontWeight: 900
    lineHeight: 0.9
    letterSpacing: "-0.02em"
    fontFeature: "tnum"
  title:
    fontFamily: "Ubuntu, Ubuntu Sans, system-ui, sans-serif"
    fontSize: "clamp(36px, 3.4vw, 52px)"
    fontWeight: 900
    lineHeight: 1
  body:
    fontFamily: "Ubuntu, Ubuntu Sans, system-ui, sans-serif"
    fontSize: "16px"
    fontWeight: 400
    lineHeight: 1.45
  label:
    fontFamily: "Ubuntu, Ubuntu Sans, system-ui, sans-serif"
    fontSize: "15px"
    fontWeight: 800
  nav:
    fontFamily: "Ubuntu, Ubuntu Sans, system-ui, sans-serif"
    fontSize: "15px"
    fontWeight: 700
rounded:
  none: "0px"
  mark: "4px"
  pill: "7px"
spacing:
  hairline: "2px"
  gutter: "clamp(16px, 2.6vw, 36px)"
  panel: "24px 28px 26px"
  stack: "28px"
components:
  button-primary:
    backgroundColor: "{colors.stay-red}"
    textColor: "{colors.chalk}"
    rounded: "{rounded.none}"
    padding: "10px 18px"
    height: "46px"
  button-secondary:
    backgroundColor: "transparent"
    textColor: "{colors.chalk}"
    rounded: "{rounded.none}"
    padding: "10px 18px"
    height: "46px"
  input:
    backgroundColor: "#0b0b0d"
    textColor: "{colors.chalk}"
    rounded: "{rounded.none}"
    padding: "8px 10px"
    height: "42px"
  panel-card:
    backgroundColor: "{colors.panel}"
    textColor: "{colors.chalk}"
    rounded: "{rounded.none}"
    padding: "{spacing.panel}"
  nav-tab:
    textColor: "{colors.ash}"
    typography: "{typography.nav}"
  nav-tab-active:
    textColor: "{colors.chalk}"
    typography: "{typography.nav}"
---

# Design System: STAY HARD

## Overview

**Creative North Star: "La jornada a la vista"**

STAY HARD es duro y honesto: enseña en qué se fue el día sin maquillarlo y pone
la fricción a la vista. El sistema es casi negro, blanco tiza y un solo rojo
que manda; todo lo demás se calla. Las cifras son enormes y en peso 900; los
títulos de panel, pequeños y en tiza. La densidad es de
herramienta de trabajo: paneles cuadrados separados por rayas de 2 px, sin
sombras de adorno.

El color de los datos no es decoración: cada categoría de tiempo lleva un color
de estado (verde productivo, gris neutral, naranja distracción, rojo apagado
prohibido) y siempre su nombre e icono al lado. El rojo de la marca nunca pinta
datos: es para actuar (botones), para AHORA y para la sesión de focus.

El gesto propio es la tira del día: 0 a 24 h a todo lo ancho, las sesiones como
corchetes rojos encima y una línea roja en AHORA que avanza en vivo; al cargar,
la tira se descubre de izquierda a derecha hasta AHORA.

**Key Characteristics:**
- Fondo casi negro (night) con paneles un punto más claros y rayas de 2 px entre ellos.
- Un solo rojo de marca, reservado para acción, AHORA y sesión.
- Cifras y fechas en Ubuntu 900; títulos de panel en texto normal.
- A la vista, lo de cada día; lo de vez en cuando, a un clic y siempre en el mismo sitio.
- Esquinas rectas en todo lo que se toca; solo los datos llevan esquinas suaves.
- Categorías con color de estado, siempre con nombre e icono.

## Colors

Casi negro y tiza, con un rojo que manda y una escala de estado para los datos.

### Primary
- **Rojo STAY HARD** (stay-red): botones principales, subrayado de la pestaña activa, la línea de AHORA, los corchetes y el reloj de la sesión. Es el único color de marca.
- **Rojo hondo** (red-depth): fondo tintado de avisos (cambio pendiente) y pista de la barra de progreso de la sesión.

### Neutral
- **Noche** (night): el fondo de la página.
- **Panel** (panel): fondo de cada tarjeta.
- **Panel alzado** (panel-raised): la pista vacía de la tira del día («sin uso»).
- **Raya** (divider): los 2 px que separan paneles y las líneas de las listas.
- **Rejilla** (grid): líneas de la rejilla de las gráficas.
- **Borde** (edge): bordes de campos, botones pequeños y la línea base de las gráficas.
- **Tiza** (chalk): texto principal y cifras.
- **Hueso** (bone): texto secundario.
- **Ceniza** (ash): texto apagado, ejes y notas (5,7:1 sobre el panel).

### Tertiary
- **Verde productivo** (productive-green), **acero neutral** (neutral-steel), **brasa de distracción** (distracting-ember), **ladrillo prohibido** (blocked-brick) y **ámbar de aviso** (warning-amber): la escala de estado. Pintan marcas de datos, el punto de estado y el medidor del presupuesto; nunca texto. Validados para daltonismo en las barras apiladas (peor par vecino ΔE 13,9).
- **Pizarra inactiva** (idle-slate): el tiempo sin tocar el ordenador, solo en la tira del día. Es ausencia, no actividad: va apagada a propósito, a 1,8:1 de la pista, y la cubren la vista de tabla, el detalle al pasar el ratón y la leyenda con el icono de pausa. Separada de todas las categorías con ΔE OKLab ≥ 16 a simple vista y ≥ 14 con protanopía y deuteranopía (todos los pares, porque en la tira cualquier tramo puede tocar a cualquiera). Ningún color llega a 3:1 sin quedar demasiado cerca de alguna categoría (sobre todo del acero neutral), por eso va apagado y con esos apoyos.

### Named Rules
**La regla del rojo único.** El rojo de marca solo marca acción, AHORA y la sesión. Si algo rojo no se puede pulsar ni dice «ahora», sobra.

**La regla del nombre al lado.** Un color de categoría nunca va solo: lleva su icono y su nombre (leyenda, tooltip o etiqueta).

## Typography

**Display Font:** Ubuntu (con Ubuntu Sans y system-ui)
**Body Font:** Ubuntu
**Label/Mono Font:** Ubuntu Mono solo para el editor de config.yaml y las órdenes escritas en el texto (`code`)

**Character:** una sola familia, de la que viene el sistema: el peso 900 grita las cifras y las fechas; el texto corriente habla normal.

### Hierarchy
- **Display** (900, clamp 36–64 px, 1): la fecha del día y el título de cada pestaña, en mayúsculas.
- **Headline** (900, clamp 64–108 px, 0,9, cifras tabulares): el reloj de la sesión; las cifras de ancho fijo para que no baile cada segundo.
- **Title** (900, clamp 36–52 px, 1): la cifra de un panel (lo que queda de distracción).
- **Body** (400, 16 px, 1,45): texto corriente, listas y formularios.
- **Label** (800, 15 px): el título de cada panel, en tiza y sin mayúsculas.

### Named Rules
**La regla del grito medido.** En cada panel grita una sola cifra; el resto acompaña en tamaño de texto.

**La regla del clic de más.** Lo que se usa a diario está a la vista. Lo que se usa de vez en cuando va en un plegable
(`<details class="plegable">`) que dice qué guarda dentro. Nada se quita: se pliega, y recuerda si estaba abierto.

## Layout

Cabecera fija de 56 px: marca, cinco pestañas y, a la derecha, Claude, Ajustes y
el estado. Debajo, la jornada a todo lo ancho con márgenes laterales fluidos
(gutter): la tira, lo único ahora con el plan al lado, y una rejilla de cuatro
columnas separadas por 2 px (dos bajo 1180 px). A 1440 × 900, lo de cada día cabe
en la primera pantalla. La tira se dibuja al ancho real del contenedor: en
pantallas estrechas marca las horas cada 6, solo nombra la sesión en marcha y
pliega su leyenda.

En el móvil (760 px o menos) todo va en una columna y las cinco pestañas pasan a
una barra fija abajo, a mano del pulgar; se esconde mientras se escribe. Objetivo
y Ocio van a medias en la misma fila, y el tablero enseña una columna cada vez,
que se elige con una fila de botones con su recuento.

Ajustes reparte sus grupos en una rejilla automática (columnas de 320 px como
mínimo: cuatro a 1440 px, una en el móvil) con el pie de guardar a todo lo ancho.
En el móvil, los grupos de Límites empiezan plegados.

## Elevation & Depth

Plano por defecto: la profundidad la dan los escalones de gris (noche, panel,
panel alzado) y las rayas de 2 px, no las sombras. Solo flota lo que se pone
encima de todo: el tooltip, los avisos y la ventana del desafío.

### Shadow Vocabulary
- **Flotante** (`box-shadow: 0 18px 48px rgba(0, 0, 0, 0.55), 0 2px 6px rgba(0, 0, 0, 0.4)`): tooltip, avisos y diálogos.
- **Raya dibujada** (`box-shadow: 0 0 0 2px` en raya, sin desenfoque): en Ajustes, la raya de 2 px la pinta cada grupo alrededor de sí mismo, para que el hueco que sobra en la última fila tenga el color del panel. Es una línea, no una sombra.

## Shapes

Recto en todo lo que se toca: paneles, botones, campos y etiquetas tienen
esquinas a 0. Solo los datos se suavizan: barras y tramos con 4 px en el extremo
del dato (rectas en la línea base) y el medidor del presupuesto como píldora de
7 px. Los bordes de acción son de 2 px; los de estructura, de 1 px.

## Components

### Buttons
- **Shape:** rectos (0 px), mínimo 46 px de alto.
- **Primary:** fondo rojo STAY HARD, texto tiza, 900 en mayúsculas espaciadas.
- **Secondary:** borde gris de 2 px sin relleno. Uno rojo por panel como mucho: el que se espera que pulses.
- **Hover / Focus:** transición de fondo de 160 ms; foco con contorno tiza de 3 px separado 2 px.
- **Mini:** borde de 2 px en gris de borde, texto de 12 px; se vuelve rojo al pasar el ratón (Hecha, Borrar, Saltar).

### Chips
- **Style:** la categoría de ahora va como texto en negrita con su icono del color de estado; las webs prohibidas, como etiquetas con borde de ladrillo de 2 px.

### Cards / Containers
- **Corner Style:** rectas (0 px).
- **Background:** panel sobre la raya de 2 px.
- **Shadow Strategy:** ninguna (ver Elevation & Depth).
- **Internal Padding:** 24 px 28 px 26 px (20 px 18 px en móvil).

### Inputs / Fields
- **Style:** fondo casi negro, borde de 1 px, 42 px de alto, esquinas rectas.
- **Focus:** el borde pasa a rojo con un anillo de 1 px.

### Navigation
- **Style:** icono y nombre, en ceniza; la activa en tiza con subrayado rojo de 3 px. Cinco de cada día (Hoy, Tareas, Calendario, Tiempo, Reglas) y, aparte a la derecha, Claude y Ajustes (en el móvil, solo su icono arriba).
- **Submenú:** al lado del título de la vista, pestañas de texto; la activa, en tiza con subrayado de 2 px. Tareas → Listas tiene una segunda fila (Bandeja, Siguientes, En espera, Algún día).

### La tira del día
El componente propio: tramos del día coloreados por categoría sobre la pista de
panel alzado, corchetes rojos encima para las sesiones (la que está en marcha
llega hasta su hora de fin) y la línea roja de AHORA con su hora. Se recorre con
el ratón (detalle de cada tramo) o con las flechas del teclado, y tiene su vista
de tabla. Lo inactivo va en pizarra; lo apagado y la pantalla bloqueada dejan la
pista vacía.

### Lo que queda del día
A la derecha de AHORA, la tira enseña el plan: bloques de tiza lo que cabe, a trazos
lo que no, y una raya ámbar donde se acaba lo que rindes. El número es el mismo que
lleva la tarea en «Plan de hoy».

### La losa
La única superficie blanca de la página: lo que toca ahora. Fondo tiza, texto noche,
el nombre de la tarea en 900 y mayúsculas (hasta 90 px) y su botón rojo pegado al
texto. Se usa una vez por pantalla: la tarea de Hoy, el paso que toca en un proyecto
o la tarjeta elegida del tablero. Si hay dos cosas blancas, sobra una.

### Tareas
Filas y tarjetas sobre panel, sin adornos: el nombre en tiza, el proyecto en ceniza y
la duración en 700 a la derecha. Las fichas se abren encima, con la raya de arriba en
tiza; la roja queda para los desafíos. Los iconos son trazos de un solo grosor
(símbolos de index.html), nunca emojis ni glifos.

Lo que se entiende al escribir sale debajo del campo como botones con su aspa: tocar
uno lo quita. Al elegir varias, una barra pegada abajo dice cuántas van y qué se les
puede hacer. Un día está lleno cuando sus horas pasan de las que rindes, no por
cuántas tareas tiene: entonces su cuenta va en ámbar.

### Claude
Lo que propone sale en una caja con borde, fila a fila, con «Sí» y «No», y un botón
rojo para aceptarlo todo. Mientras piensa: un punto rojo que late, cuánto suele
tardar y «Cancelar». Si falla, dice qué ha pasado y qué hacer.

### Límites
En Ajustes, un formulario de grupos (Ocio, Inactividad, Sesiones, Pomodoro,
Fricción, Bloqueo, Parar la vigilancia), cada uno un plegable. Cada ajuste
es una fila: el nombre en 700 a la izquierda, el control en una columna de
110 px (número, lista o casilla con acento rojo) y debajo, en ceniza de 13 px,
qué hace y si cambiarlo relaja. Un solo botón principal, «Guardar ajustes», en
el pie junto a la regla: endurecer vale al momento; relajar queda pendiente
(aviso en rojo hondo con «Aplicar (desafío)»).

### Sesión libre
En Hoy, sin sesión, empezar es un clic: un campo opcional «¿En qué?» y tres
duraciones (25, 50, 90 min) en fila; la de config.yaml es la principal (rojo
lleno) y las otras, secundarias. Debajo, a lo ancho, «Cronómetro», y plegado en
«Más opciones», el perfil y si es lejos del ordenador. El formulario completo vive en Tiempo → Sesiones.

### Modo sesión
Mientras hay una sesión, Hoy es solo la sesión: se esconden todos los paneles menos
la intención del día. Queda la tira (con su corchete) y la sesión a
todo lo ancho: el nombre en 900 y tiza, el reloj enorme (hasta 196 px) y los
botones. Terminar lo cumplido es el botón principal; «Rendirse» va en gris (borde
de borde, texto hueso) y solo se pone rojo al pasar por encima: está, pero no
invita.

### Sin clasificar
A la vista, cuántas hay y «Aceptar N sugerencias»; las filas, en «Verlas una a una»
(el teclado solo manda con la lista abierta). Una fila por cada web o app que usaste esta semana sin regla: una casilla para
marcarla, el nombre (en 700), «web» o «app» en ceniza, la sugerencia si la hay
(«· sugerido: distracción», ceniza en mayúsculas), el tiempo (7 días y hoy) y
cuatro botones mini con el icono de su categoría en su color de estado
(Productivo, Neutral, Distracción, Prohibir); el sugerido lleva el borde en hueso
y fondo alzado. Una subweb (mail.google.com) lleva debajo la casilla «todo
google.com». La fila activa del teclado se marca con fondo alzado y una barra
roja de 4 px a la izquierda (es donde va la acción). Con algo marcado aparece,
pegada abajo, la barra «N marcadas:» con borde rojo y los cuatro botones. Al pie,
las teclas en `kbd` (se esconden en móvil). Debajo de 1100 px los botones bajan a su línea.
Sin nada que clasificar, el panel desaparece.

### Hoy a tu medida
Hoy es una rejilla de paneles de 4 columnas (2 bajo 1180 px, 1 en móvil),
separados por rayas de 2 px; la intención y «Sin clasificar» van a todo lo
ancho. En Ajustes se eligen cuáles salen y en qué orden. De serie salen los de
actuar (objetivo, ocio, sesión, semana, intención, hábitos, lo que viene, sin
clasificar); los de mirar (racha, comparación, reparto, mejor hora, webs, apps,
próximo horario) están en Tiempo → Día. Un panel está en un sitio o en el otro,
nunca en los dos ni en ninguno. Una sola cifra que grita por panel:

- **Intención del día:** sin escribir, un campo y «Comprometerse»; escrita, la
  frase en 900 y mayúsculas con un mini «Cambiar».
- **Objetivo de hoy:** lo que falta (o «CUMPLIDO») y el medidor del ocio, que se
  pone verde productivo al cumplirlo.
- **Racha:** el número de días en 900 y, debajo, el estado de hoy, la racha
  dentro del ocio y el récord.
- **Hoy contra ayer y tu media:** filas de dos columnas con cifras tabulares; la
  diferencia en verde productivo (más) o naranja distracción (menos).
- **Tu mejor hora:** la hora en 900 y 24 barritas en gris de borde con la mejor
  en verde productivo, con su detalle al pasar el ratón.
- **Frase del día:** bajo el resumen, en cursiva hueso, entre comillas latinas.

### Acento y letra
En Ajustes, el rojo de marca se puede cambiar por naranja, amarillo, verde,
azul, morado o blanco: todo lo que es rojo de marca pasa a ese color (los de
categoría no cambian) y en los claros el texto del botón principal pasa a negro.
El tamaño de letra escala todo el panel (90 %, 100 %, 115 % o 130 %). Las
muestras de color son botones de opción con un punto del color y su nombre.

### Pendiente y cuarentena
El aviso en rojo hondo dice qué relaja, una cosa por línea; lo que va a
cuarentena lleva delante la marca «3 DÍAS» (borde rojo de 2 px, mayúsculas de
11 px) y la cabecera dice cuándo se podrá aplicar y cuánto falta. Dos botones:
«Deshacer» (secundario, gratis) y «Aplicar»; en cuarentena, este último está
apagado y dice «En cuarentena».

## Do's and Don'ts

### Do:
- **Do** usar el rojo de marca solo para acciones, AHORA y la sesión.
- **Do** acompañar cada color de categoría con su icono y su nombre, y dar a cada gráfica su vista de tabla.
- **Do** separar paneles con rayas de 2 px en vez de sombras o bordes de color.
- **Do** dejar que grite una sola cifra por panel, en peso 900.
- **Do** usar cifras tabulares solo donde cambian en el sitio (el reloj) o se alinean en columnas.

### Don't:
- **Don't** pintar datos con el rojo de marca ni texto con los colores de categoría.
- **Don't** redondear botones, paneles ni campos.
- **Don't** poner sombras a los paneles en reposo.
- **Don't** añadir a Hoy algo que solo se mira: su sitio es Tiempo → Día.
- **Don't** cargar nada de fuera (fuentes, scripts o estilos): el panel vive en 127.0.0.1 y su política de contenido solo admite lo suyo.
