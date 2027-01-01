# Product

<!-- impeccable:product-schema 1 -->

## Platform

web

## Users

Una sola persona, la dueña del ordenador, que usa STAY HARD en su propio equipo
Ubuntu mientras estudia o trabaja. No hace falta que sepa programar.
Abre el panel web **varias veces al día**: para ver cómo va
el día, decidir qué tarea toca, empezar una sesión de focus y clasificar lo nuevo.

## Product Purpose

STAY HARD vigila en qué se va el tiempo de pantalla (la app que tienes delante
y, en Zen, la pestaña), lo clasifica en productivo, neutral, distracción o
prohibido, y pone fricción a la distracción: presupuesto diario, bloqueo,
horarios, sesiones de focus y desafíos para relajar las reglas. Desde la 1.0.0
lleva también las tareas y proyectos (lo que era GSD, la app de tareas del mismo
dueño): qué toca, qué cabe hoy y cuántas horas se lleva de verdad cada cosa.
Éxito: más tiempo productivo y en lo que importa, menos distracción, y que
saltarse las reglas cueste de verdad.

## Positioning

Todo local (vigilante en Python, extensión de GNOME y extensión de Zen), sin
nube ni telemetría (lo único que sale es lo que se le pregunta a Claude, al pulsar
su botón), y con fricción real: lo que relaja cuesta una espera o un
desafío, o es imposible mientras dura algo `locked`. No hay salida de
emergencia.

## Operating Context

- Ubuntu 26.04 con GNOME 50 (Wayland) y Zen Browser (Flatpak).
- El vigilante es un servicio de systemd con una API local en
  `127.0.0.1:47474` protegida con un token. El panel web vive en ese mismo
  puerto y solo se puede abrir desde el propio equipo o, si el dueño lo conecta,
  desde su móvil Android por su red privada de Tailscale (nunca desde internet).
- App Android propia (`android/`, Java sin dependencias): mide y bloquea apps con
  las reglas y el ocio del ordenador, que es quien manda; sin él abre el mismo
  panel con su copia, deja hacer lo mismo (menos Claude, límites, horarios y relajar) y
  al volver junta los cambios de los dos. Un solo ocio para los dos aparatos. Con dos widgets que solo
  enseñan: las tareas de hoy con su hora y lo siguiente.
- Otras caras del producto: la orden `focus` en la terminal, el icono del
  escritorio (abre ventanas de terminal), la página de bloqueo y la ventanita
  de la extensión de Zen.
- Al abrir el panel quiere ver a la vez, sin bajar: hoy (tiempo y presupuesto
  de distracción), la sesión de focus y la semana.
- Interfaz simple y ordenada, en PC y en móvil: lo de cada día a la vista, lo
  demás a un clic.

## Capabilities and Constraints

- Categorías: productivo, neutral, distracción y prohibido. No cuentan como
  uso: inactivo, pantalla bloqueada y sin datos.
- Presupuesto diario de distracción, con minutos ganados trabajando; avisos al
  50, 80 y 100 %; al agotarse, bloqueo.
- Horarios con perfil y rigidez (none, delay, challenge, locked); desafíos
  (esperar, copiar a mano, cuentas, combinados) con escalada.
- Sesiones de focus (temporizador, pomodoro, cronómetro) con pausas limitadas.
- Hoy con intención del día, objetivo diario, racha, comparación con ayer y la
  media, próximo horario y mejor hora; paneles que se eligen y ordenan (los que
  no salen en Hoy están en Tiempo → Día).
- Tareas, proyectos con pasos en orden y entrega, calendario, hábitos y revisión
  semanal, guardados en la misma base de datos, con copias diarias.
- Las tareas se apuntan escribiendo normal («el viernes a las 17:00»): lo entendido se
  ve antes de guardar y se quita con un toque. Se buscan y se cambian muchas a la vez.
- Plan del día: lo que cabe sale de lo que rindes de media; lo que no cabe se dice.
  Repartir la semana propone un día para cada tarea y no guarda nada hasta aceptarlo.
- La víspera de cada fecha tope o entrega, un aviso.
- Horas reales por tarea y proyecto, medidas por las sesiones: no se apuntan a mano.
- Claude (Claude Code de este equipo, con el plan Pro): propone tareas, plan,
  sitio y pasos, y contesta. Nada cambia hasta aceptarlo; no toca reglas ni horarios.
- Preferencias del panel (acento, letra, paneles, frases, sonidos, preguntar
  por lo nuevo): no relajan nada, así que van sin fricción y fuera de config.yaml.
- Relajar `config.yaml` queda pendiente hasta superar un desafío; sacar algo de
  distracción o de la lista prohibida, o bajar la fricción, va a una cuarentena
  de 3 días (no se acorta, ni con `friction.config: none`) y luego un desafío duro.
- Clasificar de un clic (panel, barra de arriba o `focus clasificar`): lo que no
  tiene regla, gratis y al momento. Rápido: sugerencias de serie que se aceptan
  de golpe, marcar varias, teclado, dominio entero y la barra de arriba que
  pregunta al momento por lo nuevo.
- Panel: solo en 127.0.0.1 (al móvil lo lleva `tailscale serve`, y solo entra la
  cuenta del dueño), sin nada cargado de fuera (ni CDNs ni fuentes
  externas) y sin dependencias pesadas; todo lo que relaja pasa por la misma
  fricción que en la terminal.
- Idioma: solo español.

## Brand Commitments

- Nombre: STAY HARD. Estética oscura y agresiva, «muy David Goggins».
- Tono duro y directo, en español, con frases propias en ese estilo; nunca
  citas reales de Goggins.
- Recursos existentes: `assets/stayhard.svg` (icono) y el rótulo «STAY» en
  blanco + «HARD» en rojo, ya usado en la página de bloqueo y en la terminal.

## Evidence on Hand

- Datos reales en `~/.local/share/focus/focus.db`: tramos de tiempo, sesiones,
  pausas, eventos, desafíos y preferencias del panel (la lista sin PC ya no se usa). Las pruebas usan vigilantes aislados
  con datos sintéticos.
- No hay usuarios externos, testimonios ni métricas públicas: no inventarlos.

## Product Principles

1. Lo honesto primero: enseñar en qué se fue el tiempo de verdad, sin maquillar.
2. Lo fácil, fácil; lo difícil, difícil. Empezar una sesión, terminar lo que te
   comprometiste a hacer y clasificar lo nuevo son un clic. Rendirse antes de
   tiempo cuesta; relajar cuesta un desafío; que algo deje de ser distracción
   (o bajar la fricción) espera 3 días de cuarentena y luego un desafío duro.
3. Todo local y bajo el control del usuario.
4. Hablar claro: un principiante tiene que entender cada pantalla.

## Accessibility & Inclusion

Sin requisitos específicos confirmados. Mínimos del producto: buen contraste en
modo oscuro, todo usable con teclado y el color nunca como único canal (cada
categoría lleva su nombre).
