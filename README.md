# STAY HARD

Control local del tiempo de pantalla para Ubuntu con GNOME, con tus tareas y
proyectos en el mismo panel. Todo se queda en tu equipo: sin nube y sin
telemetría. Solo sale lo que le preguntas a Claude, y solo cuando pulsas su botón.

> **Estado: las 7 fases hechas y GSD dentro: un solo panel para el tiempo y las tareas, también en el móvil, que bloquea apps, tiene widgets y sigue solo sin el ordenador (versión 1.5.0).**
>
> - **Tareas y proyectos** (lo que era GSD): tablero, listas, proyectos con sus
>   pasos en orden y su entrega, calendario, hábitos y revisión semanal. Hoy
>   dice qué va primero y qué te cabe, y «Empezar» abre la sesión con esa tarea.
> - **Horas de verdad:** el tiempo de cada sesión se apunta solo en su tarea y en
>   su proyecto, y ves cuánto te equivocas al calcular.
> - **Claude, con tu plan Pro:** crea tareas desde un texto, ordena el día, busca
>   sitio a las sueltas, parte un proyecto en pasos y contesta preguntas.
>   Propone; nada cambia hasta que aceptas.
> - El vigilante funciona como **servicio**: arranca solo al entrar en la
>   sesión, vuelve a levantarse si lo matan y solo se para con `focus quit`, que
>   exige esperar 10 minutos.
> - Ve qué app tienes delante y, con la **extensión de Zen**, también qué
>   pestaña. Con eso la clasifica (productiva, neutral, distracción o prohibida)
>   y lo apunta en SQLite.
> - **El ocio se gana:** el presupuesto diario de distracción empieza en 0 min
>   y sube con cada rato productivo. Avisa al 50, 80 y 100 %.
> - Al agotarse, **bloquea las webs y apps de distracción**. La **lista
>   prohibida** se bloquea siempre.
> - **Horarios** que bloquean solos a ciertas horas, con cuatro niveles de
>   rigidez, y **desafíos** para quitarlos.
> - **Lo fácil, fácil; lo difícil, difícil.** Empezar una sesión, terminar lo
>   que te comprometiste a hacer y clasificar lo nuevo son un clic. Rendirse
>   cuesta; relajar `config.yaml` cuesta un desafío; y que algo **deje de ser
>   distracción** (o bajar la fricción) espera **3 días de cuarentena** y luego
>   un desafío duro.
> - **Clasificar rápido:** lo que usaste sin regla sale en «Sin clasificar»
>   con una **sugerencia** (YouTube, distracción; GitHub, productivo…) que se
>   acepta de golpe, se puede **marcar varias** y clasificarlas a la vez, usar
>   el **teclado** (P, N, D, X) y clasificar **el dominio entero**. Además, la
>   barra de arriba **pregunta al momento** por lo nuevo.
> - **Sesiones de focus** (temporizador, pomodoro o cronómetro) que bloquean
>   mientras duran, con pausas limitadas. Mientras dura una, el panel solo
>   enseña la sesión.
> - **Panel web** solo en tu equipo (`127.0.0.1`): tu día hora a hora, la
>   semana, las sesiones, los horarios y las reglas. Lo que relaja cuesta lo
>   mismo que en la terminal.
> - **Hoy, más completo:** intención del día, objetivo diario de horas
>   productivas, racha, hoy contra ayer y tu media, próximo horario y tu mejor
>   hora.
> - **A tu gusto, sin fricción:** color de acento, tamaño de letra, qué paneles
>   salen en Hoy y en qué orden, tus frases y sonidos de aviso.
> - **Icono en la barra de arriba**: de un vistazo, qué tienes delante y cuánto
>   le queda a la sesión.
> - **Detecta cuándo no estás:** lo inactivo se ve en el panel y, en una sesión,
>   pregunta «¿Sigues ahí?» y la congela hasta que vuelves.
> - **Ajustes → Límites** en el panel: los valores de `config.yaml` en un formulario.
> - **Vigila la vigilancia:** reactiva la extensión de GNOME, cierra Zen sin su
>   extensión durante algo estricto, repara el servicio y se reinicia si se cuelga.

## Piezas

| Carpeta | Qué es |
|---|---|
| `focus/` | El vigilante (demonio) y la orden `focus`, en Python. |
| `gnome-extension/stayhard@focus.local/` | Extensión mínima de GNOME Shell. Le dice al vigilante qué ventana está delante, algo que en Wayland ningún programa normal puede saber. |
| `extension/` | Extensión de Zen. Le cuenta al vigilante la pestaña activa. |
| `tests/` | Tests unitarios. |
| `focus/panel/` | El panel web (HTML, CSS y JavaScript sin librerías). Lo sirve el propio vigilante. |
| `focus/panel/tareas/` | Las pantallas de tareas, proyectos, calendario, hábitos y Claude (módulos de JavaScript, venidos de GSD). |
| `scripts/` | Lanzador del icono (`stayhard`), instaladores y las pruebas de punta a punta (extensiones, terminal y panel). |
| `assets/` | El icono (`stayhard.svg`). |
| `PRODUCT.md`, `DESIGN.md` | Para qué es el producto y su sistema visual (colores, letra, componentes), para que lo nuevo mantenga el estilo. |

Requisitos: Ubuntu con GNOME 50, Python 3.12 o posterior, `python3-yaml` y
`python3-gi`. En Ubuntu 26.04 ya vienen instalados y no hace falta `pip`.
Todo se ejecuta desde la carpeta del proyecto (por ejemplo, `cd ~/stayhard`).

## Instalación, en este orden

1. **Extensión de GNOME** (una sola vez):

   ```bash
   bash scripts/install-gnome-extension.sh
   ```

   Después cierra sesión y vuelve a entrar. Comprueba que está cargada con
   `gnome-extensions info stayhard@focus.local`; debe decir `ACTIVE`.

2. **El vigilante como servicio** (instala también el icono de la barra de arriba):

   ```bash
   python3 -m focus service install
   ```

3. **El icono del escritorio:**

   ```bash
   bash scripts/install-desktop-launcher.sh
   ```

4. **La extensión de Zen.** Mira [Extensión de Zen](#extensión-de-zen).

## El vigilante (servicio de systemd)

`focus service install` crea `~/.config/systemd/user/focus-daemon.service`. A
partir de ahí:

- **Arranca solo** al entrar en la sesión y no depende de ninguna terminal.
  Cerrar ventanas no lo para.
- **Si lo matan, vuelve.** Da igual cómo: `kill`, `kill -9` o
  `systemctl --user kill`. A los 2 segundos systemd lo arranca otra vez y la
  muerte queda registrada como `parada_brusca`.
- **`systemctl --user stop` y `restart` se rechazan**, porque la unidad tiene
  `RefuseManualStop=yes`.
- **La única parada limpia es `focus quit`.** Exige esperar
  `quit_wait_minutes` (10) con la ventana abierta y luego escribir
  **HOY ELIJO SER BLANDO**.
  - Al pedirlo te llega un aviso, y todo queda registrado: la petición, si la
    cancelas y la parada.
  - La espera usa un reloj que no se puede adelantar: cambiar la hora del
    sistema no la acorta.
- Al cerrar sesión se para con ella y al volver a entrar arranca de nuevo.

Órdenes útiles:

| Orden | Qué hace |
|---|---|
| `python3 -m focus status` | Qué está viendo ahora mismo el vigilante y cómo va el presupuesto. |
| `python3 -m focus today` | Resumen del día: presupuesto, apps, webs y lo que no tiene regla. |
| `python3 -m focus quit` | Parar la vigilancia, con espera y frase. Ctrl+C se arrepiente. |
| `python3 -m focus restart` | Reiniciarlo para cargar código nuevo. **No** lo para: vuelve solo. |
| `python3 -m focus service status` | Estado del servicio según systemd. |
| `journalctl --user -u focus-daemon -n 30` | Sus últimos mensajes, por si algo falla. |

### Qué atajos quedan (siendo honestos)

Eres administrador de tu equipo, así que nada es imposible de saltar. Esto
sigue siendo posible y se irá cerrando en las fases 4 y 7:

- **Enmascarar el servicio y matarlo** (`systemctl --user mask` + `kill`), o
  borrar el archivo de la unidad.
- **Borrar la base de datos** (`~/.local/share/focus/focus.db`): se pierden
  los horarios y el registro de cambios, y con ello la configuración «buena»
  de referencia. Cuesta todas tus estadísticas, así que no sale a cuenta.
- **Editar el código o el archivo del servicio** en la carpeta del proyecto.
- **Desactivar la extensión de GNOME o la de Zen.** El vigilante se queda
  ciego, lo registra y avisa, pero todavía no reacciona (fase 7).
- **Navegar en una ventana privada** si no le diste permiso a la extensión
  para entrar en ellas. Ahí el vigilante solo sabe que estás en Zen.

## Presupuesto y bloqueo (fase 3)

Cada día empiezas con `budget.daily_minutes` minutos de distracción (ocio). El
ejemplo trae **0**: hasta que te lo ganas, la distracción está bloqueada. Si tu
`config.yaml` es anterior, conserva tu valor; bajarlo en Ajustes → Límites es gratis.

- **Puedes ganar más trabajando:** cada `earn_every_productive_minutes` (10)
  minutos productivos te dan 1 más, hasta `max_earned_minutes` (30).
- **Te avisa con notificaciones** al 50, al 80 y al 100 %. El del 100 % no se va
  hasta que lo cierras. Si reinicias el vigilante, no repite los avisos del día.
- **Lo ves en varios sitios:** `focus status`, `focus today`, la ventana del
  icono y la ventanita de la extensión de Zen.

**Qué se bloquea y cuándo:**

| Qué | Cuándo | Cómo |
|---|---|---|
| Webs de la lista prohibida (`blocked.domains`) | Siempre | Zen no llega a cargarlas: sale la página de bloqueo. |
| Apps de la lista prohibida (`blocked.apps`) | Siempre | Al ponerlas delante se minimizan (`blocking.app_action`). |
| Webs de distracción | Con el presupuesto agotado | Página de bloqueo. Ver más abajo el caso de YouTube. |
| Apps de distracción | Con el presupuesto agotado | Se minimizan. |

Si insistes con una app 3 veces en un minuto, se cierra. Los diálogos que no se
dejan minimizar también se cierran.

**El caso de YouTube.** Para webs cuya regla mira el título (como «YouTube de
estudio» frente a «YouTube»), la extensión no puede decidir antes de cargar.
Espera a que la página tenga su propio título y entonces decide. Un vídeo de
clase se ve; uno de entretenimiento, con el presupuesto agotado, se bloquea.

Opcional en `budget.when_exhausted`:

- `persistent_notice: false` hace que el aviso del 100 % se vaya solo.
- `lock_screen: true` bloquea la pantalla si sigues 30 segundos en una
  distracción con el presupuesto agotado.
- `block: false` solo avisa, sin bloquear.

**Refuerzo opcional con `/etc/hosts`.** Bloquea la lista prohibida para
cualquier navegador o programa. Pide tu contraseña de sudo y enseña los cambios
antes de aplicarlos:

```bash
bash scripts/hosts-block.sh
```

```bash
bash scripts/hosts-block.sh quitar
```

La primera orden lo pone o lo actualiza; la segunda lo quita.

Sus límites:

- Solo bloquea el dominio y su versión con `www.`; otros subdominios no.
- Si el navegador usa DNS cifrado (DoH), se lo salta.
- Con sudo se puede quitar.

## Horarios y desafíos (fase 4)

Un horario bloquea solo, sin que hagas nada, ciertos días a ciertas horas. Cada
uno lleva un **perfil** y un **nivel de rigidez**.

El **perfil** dice qué se bloquea mientras dura y está en `config.yaml`. Trae
dos de serie:

- `estudio`: bloquea la distracción y deja el presupuesto a 0.
- `solo_productivo`: bloquea todo lo que no sea productivo.

La **rigidez** dice qué cuesta quitarlo:

| Rigidez | Quitarlo, acortarlo o saltártelo |
|---|---|
| `none` | Gratis. |
| `delay` | Esperar N minutos (`--espera`) con la ventana abierta. Si la cierras, empiezas de nuevo. |
| `challenge` | Superar un desafío (`--desafio`, o el de `friction.config_challenge`). |
| `locked` | **Imposible mientras está activo**: ni quitarlo, ni `focus quit`, ni relajar `config.yaml`. Fuera de su hora, cuesta un desafío. |

**Gratis:** crearlos, alargarlos, añadirles días y subirles la rigidez. **Cuesta:**
lo que relaja, es decir, borrarlos, acortarlos, quitarles días, suavizar su
perfil, bajar su rigidez o saltarte la vez en curso.

```bash
python3 -m focus schedule add Estudio lun-vie 16:00 19:00 --perfil estudio --rigidez locked
```

```bash
python3 -m focus schedule list
```

```bash
python3 -m focus schedule edit 1 --fin 20:00
```

```bash
python3 -m focus schedule rm 1
```

```bash
python3 -m focus schedule skip 1
```

En orden: crear, ver, alargar (gratis), borrar (cuesta) y saltarte la vez en
curso (cuesta).

- **Días:** `lun-vie`, `lun,mie,vie`, `finde` o `todos`.
- **Horario de noche:** si el fin es antes que el inicio (`22:00 06:00`),
  cruza la medianoche.
- **Cambios de hora:** son horas de reloj, así que en la noche del cambio de
  hora el horario dura una hora más o menos.
- **Suspensión y cambios de hora:** se recalcula cada segundo, así que
  despertar el equipo o cambiar la hora no lo engaña.

**Desafíos** (sección `challenges` de `config.yaml`):

| Tipo | Qué es |
|---|---|
| `wait` | Esperar con la ventana abierta. |
| `copy_text` | Copiar a mano un texto. Pegar no vale: la terminal lo detecta y el vigilante rechaza lo copiado más rápido de 120 palabras por minuto. Se perdona un 2 % de erratas. |
| `math` | Cuentas de nivel 1 a 3, con un mínimo de 2 segundos por cuenta. |
| `combo` | Varios seguidos. |

- **Escalada:** cada desafío superado hoy para saltarte algo multiplica el
  siguiente por 1,5, hasta ×4.
- **Comprobación:** todo lo comprueba el vigilante con su propio reloj, no la
  ventana.
- **Registro:** cada intento, fallo, rechazo y éxito queda en `challenge_log`.
- **Textos:** los de copiar son frases propias en tono Goggins, no citas
  suyas. Añade las tuyas en `~/.config/focus/textos.txt`, una por línea.
- **Para probarlos sin consecuencias:** `python3 -m focus challenge practice
  [nombre]`, o clic derecho en el icono → «Probar un desafío».

### Relajar `config.yaml` cuesta

El vigilante compara cada versión del archivo con la que está aplicando.

- **Lo que endurece se aplica al momento.** Por ejemplo: añadir a la lista
  prohibida, bajar minutos, añadir al final reglas de distracción, subir
  esperas o endurecer un perfil.
- **Todo lo demás relaja** y queda **pendiente**. Por ejemplo: subir minutos,
  cambiar o añadir reglas productivas, suavizar perfiles o desafíos, o cambiar
  la hora de inicio del día o la zona horaria. `focus status` lo enseña y te
  llega un aviso.
- **Lo que relaja DURO va a cuarentena:** que algo deje de ser distracción o
  deje de estar prohibido (quitarlo de la lista, borrar o suavizar su regla, o
  poner una más suave por delante), bajar la fricción o la espera de
  `focus quit`, y lo que dejaría ciego al vigilante (puerto, backend,
  navegadores). Espera **3 días** desde que lo pides; luego cuesta un **desafío
  duro y fijo** (15 min de espera, copiar 120 palabras y 8 cuentas) que no se
  suaviza desde `config.yaml`. Ni `friction.config: none` lo salta, y nunca se
  aplica durante una sesión o un horario estricto. El reloj de cada cosa se
  guarda en la base de datos: reiniciar no lo reinicia.
- **Deshacer lo pendiente es gratis:** botón «Deshacer» en el panel, o
  `python3 -m focus config revert`. No pasa nada.
- **Para aplicarlo:**

  ```bash
  python3 -m focus config apply
  ```

  Pide el desafío de `friction.config_challenge` (por defecto, esperar 5
  minutos y copiar 60 palabras), o el duro si es algo en cuarentena.
- **Con un horario `locked` activo, no se puede.**
- **Editar el archivo con el vigilante parado no sirve de atajo:** al
  arrancar, lo que relaja queda igual de pendiente.
- **Si vuelves a dejar el archivo como estaba**, el cambio pendiente
  desaparece.

## Sesiones de focus (fase 5)

Una sesión es un rato de trabajo que empiezas tú. Mientras dura, se aplica su
perfil de bloqueo, igual que en un horario. Empezarla es gratis:

```bash
python3 -m focus start "Tema 4" --minutos 50 --rigidez locked
```

O de un clic: en el panel, «Sesión libre» (25, 50 o 90 min, o cronómetro; el
nombre es opcional); en la barra de arriba, «Empezar ya». O clic derecho en el
icono del escritorio → **«Empezar una sesión de focus»**: te pregunta cada cosa
(Intro acepta lo que hay entre corchetes) y después la enseña en directo.

| Modo | Qué es |
|---|---|
| `timer` (temporizador) | Cuenta atrás de `--minutos`. Acaba sola. Es el modo por defecto. |
| `pomodoro` | `--ciclos` pomodoros de `--minutos`, con descansos de 5 minutos (15 cada 4). **En los descansos el bloqueo sigue**: son para levantarse. |
| `stopwatch` (cronómetro) | Cuenta hacia arriba hasta que la terminas. Con `--minimo N`, antes de N minutos no hay forma de terminarla; **después, terminarla es gratis y al momento**. Si te olvidas, se para sola a las 12 horas. |

El modo se elige con `--modo`. Los valores por defecto (modo, minutos, perfil,
rigidez, pausas) están en la sección `sessions` de `config.yaml`.

**Terminar lo que te comprometiste a hacer es gratis:** el temporizador y el
pomodoro acaban solos, y el cronómetro se termina con `focus stop` (o
«Terminar») en cuanto pasa su mínimo, sin esperas ni desafíos. **Rendirse antes
de tiempo** en un temporizador o un pomodoro cuesta lo que diga su rigidez:

| Rigidez | Rendirse antes de tiempo |
|---|---|
| `none` | Gratis. |
| `delay` | Esperar `--espera` minutos con la ventana abierta. |
| `challenge` | Un desafío (`--desafio`, o el de `friction.config_challenge`). |
| `locked` | **Imposible hasta el final.** Mientras dura tampoco valen `focus quit` ni relajar `config.yaml`. |

En el cronómetro, el compromiso es su mínimo; la rigidez solo dice lo estricta
que es la sesión mientras dura (con `locked`, ni `focus quit` ni relajar
`config.yaml` hasta que la termines).

**Pausas:** `focus pause [MINUTOS]`. Como mucho 2 por sesión, de hasta 10
minutos cada una. Mientras dura una pausa:

- La sesión no bloquea (los horarios activos, sí).
- El final de la sesión se retrasa lo que dure la pausa.
- Lo que hagas no cuenta en el resumen de la sesión.

La pausa se acaba sola. Para volver antes: `focus resume`.

**Verla en directo:** `focus session`, o clic derecho en el icono → **«Ver la
sesión en marcha»**. Enseña el tiempo que queda, las pausas y lo que cuesta
pararla. Cerrar esa ventana no para la sesión. Alargar un
temporizador es gratis: `focus extend 10`.

**Al acabar** te llega un aviso con el resumen: tiempo de uso y qué parte fue
productiva. También sale en `focus today`, en el apartado SESIONES.

La lista sin PC se quitó en la 0.9.0. Lo que tenías apuntado sigue guardado en
la base de datos (tabla `todos`), pero ya no se enseña en ningún sitio.

## Panel web y barra de arriba (fase 6)

**Abrirlo:** doble clic en el icono **STAY HARD** del escritorio, «Abrir el
panel» en el icono de la barra de arriba, o:

```bash
python3 -m focus panel
```

Se abre en tu navegador. Cinco pestañas (en el móvil, abajo) y, aparte, Claude y
Ajustes. Lo de cada día está a la vista; lo demás, plegado en su sitio:

- **Hoy:** la fecha, el resumen y tu frase del día; **tu día de 0 a 24 h** en
  una tira, con lo hecho, tu plan y una línea roja en AHORA. Debajo, **lo único
  ahora** (con «Empezar», «Hecha» y «A mañana») y el **plan de hoy** con lo que
  cabe y lo que sobra. Después, los paneles (los eliges y ordenas en Ajustes):
  objetivo, ocio que te queda, la sesión (o «Sesión libre»), la semana,
  intención del día, hábitos, lo que viene y sin clasificar.
- **Tareas:** el tablero, los proyectos (con lo que toca ahora en cada uno;
  dentro, sus pasos, su entrega y sus horas reales), las listas (bandeja,
  siguientes, en espera y algún día) y las notas.
- **Calendario:** por semana, mes o agenda, repartir la semana, y los hábitos.
- **Tiempo:** el **día** (racha, hoy contra ayer y tu media, reparto, tu mejor
  hora, webs y apps, próximo horario), la **semana** (horas de cada día por
  categoría y si te pasaste del ocio), las **sesiones** y la **revisión**.
- **Reglas:** clasificar, la lista prohibida, las reglas, los perfiles, los
  desafíos y `config.yaml` para editarlo; y los horarios.
- **Claude:** suéltalo todo en un texto o pregúntale.
- **Ajustes:** el panel (aspecto, avisos, paneles de Hoy, frases), los límites,
  los del tablero, y tus datos y copias.

Pasa el ratón por las gráficas para ver el detalle, o pulsa **Ver tabla** para
verlas como tabla.

**Lo que relaja cuesta lo mismo que en la terminal.** Parar una sesión antes de
tiempo, borrar o saltarte un horario y aplicar un `config.yaml` que relaja abren
el mismo desafío dentro del navegador: esperar sin cerrar la ventana, copiar a
mano (pegar no vale) o hacer cuentas. Guardar un `config.yaml` que relaja lo
deja pendiente, igual que editarlo a mano.

**Seguridad.** El panel solo existe en `127.0.0.1` (y en tu móvil, si lo
conectas: más abajo). Se entra con un enlace de un
solo uso que caduca en 2 minutos (lo crean el icono y `focus panel`, que tienen
el token); a cambio, el navegador recibe una cookie que ninguna otra web puede
usar. Desde el panel no se puede parar ni reiniciar la vigilancia, y la página
no carga nada de fuera. Si reinicias el vigilante, vuelve a abrir el panel.

### En el móvil

Es el mismo panel con los mismos datos: lo que apuntas en un sitio sale en el
otro. Llega por **Tailscale**, una red privada y cifrada entre tus aparatos,
gratis para uso personal. Una sola vez, en el ordenador:

```bash
curl -fsSL https://tailscale.com/install.sh | sh
```

```bash
sudo tailscale up
```

```bash
sudo tailscale serve --bg 47474
```

La segunda da un enlace para entrar con tu cuenta. La tercera, la primera vez,
da otro para activar HTTPS: ahí **deja Funnel sin marcar** (Funnel es lo que lo
abriría a internet) y, al acabar, escribe la dirección de tu panel, que acaba en
`.ts.net`. En el móvil: instala Tailscale de Play Store, entra con la **misma
cuenta**, abre esa dirección en Chrome y, en el menú ⋮, «Añadir a pantalla de
inicio».

- **Quién entra:** solo tu cuenta de Tailscale. El vigilante sigue escuchando
  solo en `127.0.0.1`; quien habla con él es Tailscale, desde el propio equipo.
- **Qué puede:** lo mismo que el panel, con los mismos desafíos. Nunca parar ni
  reiniciar la vigilancia.
- **Qué ve Tailscale:** qué aparatos tienes y cuándo se conectan, no lo que se
  dicen. El nombre del equipo y el de tu red quedan en un registro público de
  certificados.
- **Con el ordenador apagado o suspendido, en Chrome no abre.** Si se va la conexión con
  el panel abierto, lo que apuntes se queda en el móvil y se guarda al volver. La app
  Android sí sigue sola (abajo).
- Una sesión corre en el ordenador: si no lo tocas, se congela a los
  `idle_pause_minutes`, salvo que marques «Lejos del ordenador» al empezarla.
  Desde el móvil viene marcado.
- **Quitarlo:** `sudo tailscale serve reset`. Si pierdes el móvil, bórralo de la
  lista de aparatos en https://login.tailscale.com/admin/machines.

### La app del móvil: contar y bloquear apps

El panel en Chrome no puede ver ni tapar otras apps. Para eso está la app
Android de la carpeta `android/`. Lleva el panel dentro y vigila el móvil con
**las mismas reglas y el mismo ocio** que el ordenador: diez minutos de
Instagram en el móvil son diez minutos menos en los dos.

```bash
android/build.sh
```

Crea `~/.local/share/focus/stayhard.apk` con las herramientas de Android (sin
descargar nada). En el móvil, con Tailscale conectado, abre en Chrome
`https://<tu dirección>.ts.net/panel/stayhard.apk`, instálala y sigue sus pasos:
pide permiso para ver qué app tienes delante y para ponerse encima. Para una
versión nueva, lo mismo otra vez: se actualiza sin perder nada.

- **Qué es cada app:** todas empiezan neutrales. Tras usarlas un minuto salen en
  «Sin clasificar» como «Instagram (móvil)» y se etiquetan de un clic.
- **Qué bloquea:** lo prohibido, la distracción sin ocio y lo que digan tus
  horarios y sesiones. Tapa la app con el motivo y te devuelve al inicio.
- **Nunca bloquea** el teléfono, los ajustes, el reloj, Tailscale ni la propia app.
- **Sin el ordenador** abre el mismo panel y hace lo mismo: tareas, sesiones con su
  bloqueo y su rigidez, ocio, tiempo y clasificar apps. Arriba pone «Sin el ordenador».
  Lleva horarios para cuatro semanas. La primera vez sí hace falta el ordenador.
- **Al volver** se junta solo lo de los dos sitios, campo a campo: si en uno cambiaste el
  título y en el otro la fecha, quedan los dos cambios; lo hecho queda hecho. Si los dos
  tocaron justo lo mismo, vale lo del ordenador y el móvil te enseña lo que habías puesto.
  Con una sesión en cada sitio sigue la del ordenador, y la del móvil cuenta hasta ahí.
- **Lo que sí necesita el ordenador:** Claude, los límites, los horarios, las copias y
  relajar. Si pasas una app a algo más blando, queda apuntado y al volver cuesta lo de
  siempre. De tu tiempo sin él se guarda una semana.
- **Relajar** cuesta lo mismo que siempre: se hace en el panel, con su desafío.
- **Widgets:** «Tareas de hoy» (la lista) y «Lo siguiente» (solo la próxima). Se ponen
  dejando pulsado un hueco de la pantalla de inicio → Widgets → Stay Hard. Enseñan la
  misma lista que Hoy. Las que
  tienen aviso salen a su hora; las demás, seguidas desde ahora según lo que duran
  («~18:45»). Con el ordenador apagado siguen lo que cambies en el móvil. Al tocarlos se
  abre el panel.
- **Lo que no puede:** impedir que la desinstales o le quites el permiso (el panel
  avisa si el móvil calla 12 horas o le falta un permiso), distinguir webs dentro
  de Chrome (se etiqueta Chrome entero) ni ver un vídeo en ventanita. Adelantar el
  reloj del móvil sin conexión la engaña hasta que vuelve a hablar con el ordenador.
- **La firma** está en `~/.local/share/focus/android-firma.jks` y su `.clave`: sin
  ellas no se puede actualizar la app sin desinstalarla antes.
- **Desde 2027 Google pone trabas** a instalar y actualizar apps de fuera de su tienda
  si su autor no está registrado. Queda el cable USB (`adb install -r` con el mismo
  archivo) o activar en el móvil el modo avanzado, que hace esperar un día.

**Prohibir una web al momento** (gratis, porque endurece), desde la pestaña
Reglas o con:

```bash
python3 -m focus block add youtube.com
```

Se añade a `blocked.domains` de `config.yaml` sin tocar el resto del archivo
(los comentarios se quedan). Vale también una dirección entera. Para verla:
`focus block list`. Quitar una web relaja, así que eso se hace en `config.yaml`
y cuesta el desafío.

**El icono de la barra de arriba:**

- El punto tiene el color de lo que tienes delante: verde productivo, gris
  neutral, naranja distracción, rojo prohibido. Hueco si estás inactivo y
  tachado si el vigilante no responde.
- Durante una sesión, el anillo se pone rojo y al lado sale lo que le queda
  (`31:12`), `PAUSA` o `DESCANSO`.
- Al pulsarlo: cómo vas hoy, pausar, volver o alargar la sesión, pararla (te
  lleva al panel para el desafío), «Esto es…» para clasificar lo que tienes
  delante y accesos al panel.
- **Pregunta al momento por lo nuevo:** si llevas 20 s con una web o app sin
  etiqueta, sale un aviso con tres botones (Productivo, Neutral, Distracción).
  Una vez por cosa; si lo cierras, sigue en «Sin clasificar». Se apaga en
  Ajustes → Avisos y objetivo.
- Lo arranca el servicio al entrar en la sesión. Cerrarlo no para nada: solo
  enseña.

## Tareas, proyectos y Claude (1.0.0)

**Traer lo que tenías en GSD.** Solo lee su carpeta y comprueba, una a una, que
han llegado todas:

```bash
python3 -m focus gsd
```

Si STAY HARD ya tiene tareas, no toca nada. Con `--reemplazar` guarda antes una
copia de ellas. A partir de ahí usa solo este panel: GSD sigue con su propia
copia y no se entera de lo que cambies aquí.

**Escribir normal.** En cualquier campo de captura, o con la tecla `N`:
`Dentista el 12 de enero a las 17:30`, `Repasar mates 2 horas`, `Gimnasio los
martes y jueves`, `Entregar la memoria antes del 20`. Lo que ha entendido sale
debajo antes de guardar, y cada cosa se quita con un toque. Ante la duda no toca
nada: «la clase del lunes» se queda como está. No usa Claude ni necesita conexión.
También valen las marcas: `#` proyecto, `@` contexto, `!` cuándo lo haces, `^`
fecha tope, `*` repetir, `%` aviso, `30min` lo que dura y `!!` no negociar. La
tecla `?` lo enseña todo.

**Qué sale en Hoy.** Lo que pusiste para hoy o se quedó atrás, lo que no es
negociable, lo que toca repetir, lo que avisa hoy y lo que vence hoy. Los widgets
del móvil enseñan la misma lista. La víspera de cada fecha tope o entrega, a las
18:00, llega un aviso con lo que queda.

**Buscar y cambiar varias.** «Buscar», siempre arriba, encuentra por palabras
sueltas y por proyecto. «Elegir varias» (tecla `V`) marca las que quieras, en una
lista o entre lo encontrado, y les pone proyecto, día o duración, las aparca, las
da por hechas o las borra. Todo se puede deshacer.

**Qué cabe hoy.** De media rindes unas horas al día (los últimos 7 con datos); a
eso se le quita lo que ya llevas. El plan se corta donde se acaba: lo de debajo
no cabe, y un botón lo pasa al primer día con hueco antes de su entrega. Una tarea
sin duración cuenta media hora.

**Repartir la semana**, en el calendario, propone un día para cada tarea que no lo
tiene o lo dejó pasar: antes lo que antes se entrega, sin pasar de lo que rindes de
media y contando lo que ya tenía cada día. Cambias lo que quieras y solo se guarda
si aceptas.

**Los pasos de un proyecto** pueden ir en orden: entonces solo se ve el que toca
y los demás esperan su turno. Si no los ordenas, se ven todos.

**Claude** usa el Claude Code de este ordenador, con la sesión de tu plan. No hay
clave ni se paga aparte, pero cada respuesta gasta del límite del plan.

- Ve tus tareas, tus proyectos y tus horas de cada día, y solo cuando pulsas un
  botón. No ve tus anotaciones, tus archivos ni las páginas que visitas, y no
  puede tocar reglas ni horarios.
- Si dice que la sesión ha caducado, abre una terminal, escribe `claude` y entra
  con tu cuenta.

## Inactividad, Ajustes y vigilancia (fase 7)

**Cuando no estás.** Inactivo es más de `general.idle_minutes` (3) sin teclado ni
ratón (una pestaña de Zen que suena no cuenta). En el panel se ve en pizarra en
la tira del día y con su total; no gasta ocio. En una sesión:

- A los `sessions.idle_alert_minutes` (5): aviso «¿Sigues ahí?».
- A los `sessions.idle_pause_minutes` (10): la sesión se **congela** desde que
  empezó lo inactivo. El final se retrasa lo mismo, no gasta pausas y **el
  bloqueo sigue**. Al volver sigue sola. Con la pantalla bloqueada, igual; en
  los descansos del pomodoro, no.
- Un vídeo fuera de Zen sin tocar nada también cuenta como inactivo.

**Ajustes.** Pestaña **Ajustes** del panel, «Ajustes…» en la barra de arriba,
clic derecho en el icono → **Ajustes**, o `python3 -m focus panel ajustes`.
En **Panel**, lo que no relaja ninguna regla y por eso se guarda al
momento, sin desafíos (va a SQLite, no a `config.yaml`):

- **Aspecto:** color de acento (rojo, naranja, amarillo, verde, azul, morado o
  blanco) y tamaño de letra.
- **Avisos:** sonidos (fin de sesión, descanso, pomodoro, 50/80/100 % del ocio)
  y la pregunta al momento por lo nuevo.
- **Objetivo diario** de horas productivas (para el panel Objetivo y la racha).
- **Paneles de Hoy:** cuáles salen y en qué orden. Los del día que quites
  siguen en Tiempo → Día.
- **Tus frases:** una por línea; en Hoy sale una cada día.

En **Límites**, los valores de `config.yaml`. Guardar cambia solo esos valores (los
comentarios se quedan). Endurecer vale al momento; lo que relaja queda
pendiente hasta el desafío.

**Hoy, panel a panel:**

| Panel | Qué enseña |
|---|---|
| Intención del día | Lo que escribes por la mañana («Terminar el tema 5»). Sale arriba todo el día, también durante una sesión. |
| Objetivo de hoy | Horas productivas de hoy contra tu objetivo, con su barra. |
| Racha | Días seguidos cumpliendo el objetivo (hoy cuenta en cuanto lo cumples), días seguidos dentro del ocio y tu récord del último año. |
| Hoy contra ayer y tu media | Tiempo productivo hasta esta misma hora: hoy, ayer y la media de tus últimos 7 días con datos. |
| Próximo horario | El horario en marcha (hasta cuándo) o el siguiente (cuándo empieza). |
| Tu mejor hora | La hora del día en que más rindes, con 24 barritas (últimas 4 semanas). |

**Vigilar la vigilancia** (solo el vigilante que corre como servicio):

| Si… | Qué hace |
|---|---|
| Desactivas la extensión de GNOME o todas las de usuario | Las vuelve a activar en segundos. |
| Borras la carpeta de la extensión de GNOME | La copia otra vez; carga al volver a entrar en la sesión. |
| Está ciego más de 1 min durante algo `locked` | Bloquea la pantalla (como mucho cada 5 min). |
| Zen (o Firefox) delante sin la extensión durante una sesión u horario `challenge` o `locked` | Aviso a los 20 s, minimizado al minuto, cerrado a los 2 min. |
| Borras `config.yaml` | Lo reescribe tal como estaba aplicado. |
| Tocas su unidad de systemd | La deja como estaba en menos de un minuto. |
| Se cuelga o lo congelan (`kill -STOP`) | systemd lo reinicia en menos de un minuto (watchdog). |

Sigue sin ser a prueba de un administrador: en menos de un minuto se puede
enmascarar la unidad y matarlo, editar el código, o usar un navegador que no
esté en `browsers:` (ponlo en `blocked.apps`, que es gratis).

## Fricción bien puesta (después de la fase 7)

Lo que pasó: terminar un cronómetro de estudio costaba 6 y 11 minutos de desafío
(la escalada lo doblaba). Para no sufrirlo se bajó la fricción a `none`, y con eso
cayeron gratis TikTok, YouTube y Steam. La fricción estaba en el sitio
equivocado: en lo bueno (terminar) y no en lo malo (quitar una distracción).

**Clasificar de un clic.** Lo que usaste esta semana sin regla (cuenta como
neutral: ni te da ni te quita) sale en tres sitios:

- En el panel, **Hoy → «Sin clasificar» → «Verlas una a una»**: cada web o app con su tiempo, una
  **sugerencia** si es conocida y cuatro botones (Productivo, Neutral,
  Distracción, Prohibir). Para ir rápido:
  - **«Aceptar N sugerencias»** las clasifica todas de golpe. Las sugerencias
    vienen de una lista de serie (`focus/suggest.py`) y nunca prohíben.
  - **Marca varias** (casilla o Espacio) y elige una vez para todas.
  - **Teclado:** P productivo, N neutral, D distracción, X prohibir (pide
    confirmación), A acepta la sugerencia, ↑ ↓ para moverse.
  - **Todo el dominio:** en `mail.google.com`, la casilla «todo google.com»
    (o la tecla E) clasifica google.com y todas sus subwebs de una vez.

  También en **Reglas → «Clasificar»**, escribiendo una web o una app.
- En la barra de arriba, **«Esto es…»**: lo que tienes delante ahora mismo. Y
  si es nuevo, te lo pregunta sola a los 20 s.
- En la terminal: `python3 -m focus clasificar` ofrece aceptar todas las
  sugerencias y luego te enseña el resto uno a uno (p, n, d, x; a, la
  sugerencia; Intro para saltar). O directamente:

  ```bash
  python3 -m focus clasificar chatgpt.com productivo
  ```

  ```bash
  python3 -m focus clasificar --app org.gnome.Papers productivo
  ```

| Cambio | Cuesta |
|---|---|
| Algo sin clasificar → lo que sea | Nada: al momento (la regla va al final de `rules:`). |
| Más duro (neutral → distracción, cualquier cosa → prohibido) | Nada: al momento. |
| Neutral → productivo | El desafío de siempre. |
| Distracción o prohibido → algo más suave | **3 días de cuarentena** y un desafío duro. |

**Modo sesión.** Mientras dura una sesión, la pestaña Hoy solo enseña la tira del
día y la sesión: el nombre, el reloj enorme y los botones. Nada de estadísticas
que mirar en vez de trabajar.

**Un juego aparte.** Con una regla propia (`app: 'mijuego*'`) puede ser **neutral**
(no gasta ocio ni da minutos) y que el perfil `estudio` lo bloquee durante las
sesiones, mientras el resto de juegos sigue siendo distracción. Pasarlo a
distracción es gratis; a productivo, cuesta el desafío.

## Problemas y soluciones

- **Zen no arranca (`bwrap: Can't find source path /run/user/1000/doc`):**
  `systemctl --user restart xdg-document-portal.service`.
- **`Couldn't connect to accessibility bus`:** solo afecta al lector de
  pantalla; se arregla al cerrar sesión y volver a entrar.
- **No sale el icono de la barra:** desaparece con la pantalla bloqueada. Si
  no vuelve: `systemctl --user restart focus-tray.service`.
- **Zen se minimiza o se cierra durante una sesión:** su extensión no informa.
  Mira `about:addons` (activada y con permiso en ventanas privadas).
- **La pantalla se bloquea sola en una sesión `locked`:**
  `gnome-extensions info stayhard@focus.local` debe decir `ACTIVE`.
- **Un ajuste no se aplica:** relajaba y está pendiente: «Aplicar (desafío)»
  o `python3 -m focus config apply`. Si pone «En cuarentena», espera a la fecha
  que dice (o «Deshacer», que es gratis).

## Icono en el escritorio

Doble clic en **STAY HARD**: abre el panel en el navegador. Si el servicio
estaba parado, lo arranca primero.

Si haces clic derecho en el icono del menú de aplicaciones (o en el del dock,
si lo anclas) aparecen estas opciones:

- **Ventana en directo (terminal)**: el rótulo, el resumen de hoy y lo que va
  viendo el vigilante, en directo. Cerrarla no para la vigilancia.
- **Empezar una sesión de focus**, **Ver la sesión en marcha** y **Terminar la
  sesión** (cumplida, gratis; rendirse te costará)
- **Resumen de hoy**
- **Qué está viendo ahora**
- **Editar las reglas**, que abre `config.yaml`
- **Horarios** y **Probar un desafío**
- **Parar la vigilancia (te costará)**, que es `focus quit`

## Extensión de Zen

Le cuenta al vigilante la pestaña que tienes delante: dirección, título y si
está sonando. Desde la versión 0.3.0 también **bloquea** lo que el vigilante
diga, con una página de bloqueo propia. Durante una sesión de focus, esa página
dice cuál es y cuánto le queda. Solo habla con `127.0.0.1`, así que
nada sale de tu equipo.

Para bloquear necesita el permiso de **acceso a todos los sitios web**: Zen lo
pide al instalarla. Lo usa solo para mirar a qué web vas antes de cargarla. Si
el vigilante no responde, sigue bloqueando la lista prohibida que recuerda.

El icono de la barra muestra cómo se clasifica la pestaña:

| Símbolo | Significado |
|---|---|
| ✓ | productivo |
| · | neutral |
| ! | distracción |
| ✕ | prohibido |
| ? | sin conexión con el vigilante |

Al pulsarlo se abre una ventanita con el detalle.

**Empaquetarla:**

```bash
python3 -m focus extension build
```

Esto crea `build/stayhard-zen.xpi`. Lleva dentro el puerto y el token de la API
local, así que solo lo puede leer tu usuario y no se sube a git.

**Instalarla de forma permanente.** Tu Zen (Flatpak 1.24) permite extensiones
sin firmar si se lo dices:

1. En Zen, abre `about:config`, acepta el aviso y busca
   `xpinstall.signatures.required`. Haz doble clic para que quede en `false`.
2. Abre `about:addons`, pulsa la rueda dentada y elige **«Instalar complemento
   desde archivo…»**. Selecciona
   `build/stayhard-zen.xpi`, dentro de la carpeta del proyecto.
3. En el aviso de permisos, marca **«Permitir que esta extensión se ejecute en
   ventanas privadas»** y pulsa **Añadir**.

Queda instalada aunque cierres Zen. Para actualizarla, repite el paso 2 con el
`.xpi` nuevo.

**Ojo: no uses `about:debugging` («Cargar complemento temporal»).** Una
extensión cargada así funciona, pero desaparece al cerrar Zen, y con ella el
bloqueo. `focus status` y la ventana del icono avisan con **«¡TEMPORAL!»** si
la extensión está conectada pero no guardada en tu perfil.

**La otra vía: firmarla en Mozilla.** Requiere una cuenta en
addons.mozilla.org y unas claves de API. Con ellas,
`npx web-ext sign --channel=unlisted` devuelve un `.xpi` firmado que se instala
sin tocar `about:config`. Para un uso solo tuyo no hace falta.

**Probarla sin tocar tu Zen.** Arranca un Zen aparte, sin ventana, con un
perfil temporal y un vigilante de prueba. Comprueba también que se bloquean una
web prohibida y otra de distracción, y que durante una sesión la página de
bloqueo dice cuál es y cuánto le queda:

```bash
bash scripts/test-zen-extension.sh
```

## Cómo decide la categoría

1. Lo que está en `blocked:` es siempre **prohibido**.
2. Después se miran las reglas (`rules:`) en orden, y la primera que encaja decide.
3. Si no encaja ninguna, se usa `general.default_category` (neutral).

En Zen, las reglas `domain:`, `title:` y `url:` miran la pestaña activa. Solo
cuenta lo que la extensión ha dicho en los últimos 45 segundos, y solo si Zen
tiene el foco. Si no, Zen se clasifica como app (neutral).

Hay estados que no cuentan como uso:

- **Inactivo**: más de `idle_minutes` (3) sin teclado ni ratón.
  - Los 3 primeros minutos sí cuentan, porque puedes estar leyendo.
  - Tampoco pasa a inactivo si la pestaña activa está sonando, porque estás
    viendo un vídeo.
- **Bloqueada**: la pantalla está bloqueada.
- **Sin datos**: la extensión de GNOME no responde. El vigilante avisa una vez.

## Dónde guarda las cosas

- `~/.config/focus/config.yaml`: las reglas.
  - La primera vez se crea a partir de `focus/data/config.example.yaml`.
  - El vigilante lo relee al guardarlo. Si tiene errores, sigue con la última
    versión buena y te avisa.
  - Para revisarlo: `python3 -m focus config check`.
- `~/.config/focus/token`: la contraseña de la API local, con permisos 600.
- `~/.local/share/focus/focus.db`: la base de datos SQLite.
  - Guarda los tramos de tiempo, con app y dominio.
  - Guarda los eventos: arranques, paradas bruscas, peticiones de parar,
    conexiones de la extensión y saltos de reloj.
  - Guarda cada versión de la configuración que se aplicó o se rechazó.
  - Guarda las sesiones de focus (con su tarea, sus pausas y su resumen) y la
    lista sin PC.
  - Guarda tus tareas, proyectos, esperas y ajustes del tablero.
- `~/.local/share/focus/copias/tareas/`: una copia de las tareas al empezar cada
  día con cambios (las 30 últimas) y otra antes de importar, recuperar o borrar.
  Se recuperan en Ajustes → Datos y copias.
- **La API local** escucha en `127.0.0.1:47474` y solo atiende peticiones con
  el token (o del panel, también desde tu móvil). Comprueba la cabecera Host y
  rechaza las peticiones que vengan de páginas web.

Las carpetas tienen permisos 700 y los archivos con datos, 600: solo tu usuario
puede leerlos. No se guardan URLs. Los títulos solo se guardan si pones
`store_titles: true`.

## Pruebas

```bash
python3 -m unittest discover -s tests -t .
```

```bash
bash scripts/test-gnome-extension.sh
```

```bash
bash scripts/test-zen-extension.sh
```

```bash
python3 scripts/test_friction_e2e.py
```

```bash
python3 scripts/test_sessions_e2e.py
```

```bash
python3 scripts/test_panel_e2e.py
```

- La primera orden pasa los tests unitarios (también los del panel, si hay Node).
- La segunda prueba la extensión de GNOME en un GNOME aparte, incluido que una
  app prohibida se minimiza sola.
- La tercera prueba la extensión de Zen en un Zen aparte: informe, bloqueo
  antes de cargar, instalación permanente que sobrevive a cerrar y abrir Zen,
  y la página de bloqueo de una sesión. Para instalarla
  y leer la página sin clics usa Marionette, el mando a distancia de pruebas
  de Zen (`scripts/zen_marionette.py`), solo en el perfil temporal de la prueba.
- La cuarta arranca un vigilante aislado y maneja `focus` en una terminal de
  verdad. Comprueba que un horario `locked` impide borrar, parar y relajar,
  y supera un desafío completo (espera, texto y cuentas) para borrar otro.
- La quinta hace lo mismo con las sesiones (tarda unos 2 minutos). Empieza
  una contestando a las preguntas y la mira en directo. Comprueba que, siendo
  `locked`, no se puede parar, que las pausas están limitadas y que acaba sola
  con su resumen. Después para un cronómetro superando el desafío.
- La sexta prueba el panel en un Zen aparte, sin ventana, con una semana de
  datos de ejemplo: entra con el enlace de un solo uso, comprueba la jornada y
  la semana, empieza una sesión desde el formulario, la pausa, la para
  superando el desafío y prohíbe una web. Después apunta una tarea, recorre las
  20 pantallas en grande y en móvil y empieza una sesión desde Hoy. Con
  `--capturas CARPETA` guarda cómo se ve cada una.

Para ver el panel con datos de ejemplo sin tocar los tuyos:
`python3 scripts/panel_demo.py` (escribe el enlace; Ctrl+C lo borra todo).

## Límites conocidos

- Al suspender o cambiar la hora se pierde, como mucho, el segundo en que
  ocurrió. El hueco no se cuenta como uso.
- Hay diálogos que no admiten minimizarse (el de `zenity`): se cierran en su lugar.
- Si cambias `server.port`, vuelve a empaquetar e instalar la extensión de Zen.
- Una pausa levanta el bloqueo de la sesión. Por eso son pocas y cortas, y
  quedan registradas.
- Si el equipo está apagado o suspendido cuando una sesión debería acabar,
  acaba a su hora igualmente: lo notarás al volver, con el resumen de lo que
  hubo.
- El enlace del panel vale una vez. Si el vigilante se reinicia, el panel
  abierto deja de tener permiso: vuelve a abrirlo desde el icono. Lo que
  estuvieras guardando se guarda al volver a entrar.
- Claude necesita internet y una sesión iniciada en Claude Code. Si se acaba el
  límite del plan, lo dice y el resto del panel sigue igual.
- Los nombres de las apps salen del menú de Ubuntu, en el idioma del sistema.
