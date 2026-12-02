# Bot de TikTok: comentario → mensaje privado

Este programa funciona en tu computadora y usa tu cuenta de TikTok desde Google Chrome. Cada vez que alguien comenta en tus reels:

- le envía **un mensaje privado** con tu enlace y le responde **en público** («Revisa tus msj bro 🔥»). **Una sola vez por persona**, aunque comente varias veces o en varios reels: quien ya recibió el enlace nunca lo recibe otra vez (si vuelve a comentar, solo el recordatorio público). Solo se vuelve a intentar el privado con quien nunca lo recibió (TikTok no lo dejó pasar) y comenta en otro reel;
- si esa persona tiene los mensajes cerrados, o TikTok no deja que le llegue el mensaje (pasa con algunas cuentas nuevas o con los mensajes limitados), le responde en público con otro texto («Tírame msj bro 🔥»); cuando la persona escribe, el bot le manda el enlace en esa conversación;
- si el mensaje privado no sale (TikTok lo rechaza «para proteger nuestra comunidad», no deja abrir el chat, o falla la página), el bot lo vuelve a intentar más tarde, **hasta 3 veces** (lo puedes bajar en *Ajustes*, nunca más de 3). Si sigue sin salir, le contesta a esa persona **en público pidiéndole que te escriba** y **sigue con la siguiente**: no deja de intentar los privados. Cada privado que no llega queda registrado en **Administración**;
- si ya tenía la info y vuelve a comentar, le recuerda en público que revise sus mensajes (como mucho una vez al día);
- **lee tus mensajes privados**: si la persona deja su número, le contesta «Ya tenemos tu número…» y **te lo pasa** (correo al momento, página **Leads** y, si quieres, tu GoHighLevel); si pregunta o duda, le pide el número; si pregunta precios o se queja, **no le contesta y te avisa** para que le escriba alguien del equipo;
- cuando tu equipo marca en **Leads** «Ya hablé con la persona», le escribe «Que rollo bro, ¿cómo te fue?»;
- a cada **seguidor nuevo** le manda tu mensaje de bienvenida con el video de YouTube.

Los textos de tu instructivo ya vienen cargados; los puedes cambiar en **Textos**.

Trabaja a ritmo de persona: hace pausas, descansa y nunca hace dos cosas a la vez.

**El bot trabaja 24 horas al día, 7 días a la semana, exactamente al ritmo que eliges en *Inicio*** (ver *Velocidad de respuesta*), con sus descansos. **No se frena por nada más:**

- **Si TikTok muestra un aviso** (por ejemplo, «vas demasiado rápido», «tu cuenta está restringida» o una ventana que el bot no conoce): lo deja apuntado con una captura, te manda un correo informativo (como mucho uno cada 6 horas) y **sigue trabajando** a su ritmo normal.
- **Si algo falla** (una página que no carga, un botón que no aparece…): el bot **sigue** con lo siguiente y vuelve a intentar esa acción más tarde. Si los fallos se repiten, te llega un correo informativo (como mucho uno cada 6 horas).
- **Cuenta de empresa:** si TikTok no deja abrir el chat de una persona, se le contesta en público y el bot sigue.

**Solo se para en dos casos:**

- **Necesita a una persona:** TikTok pide un captcha, pide verificar la cuenta o cierra la sesión. El bot no lo resuelve solo: se para y te avisa por correo con los pasos.
- **No hay internet:** espera sin tocar TikTok, mira cada minuto y sigue solo en cuanto vuelve.

> **Riesgo (aceptado al contratar el bot).** Escribir mensajes de forma automática va contra las normas de TikTok. Lo habitual cuando TikTok lo detecta es una sanción de **24 a 48 horas sin poder enviar mensajes** (a veces más, o más fuerte si se repite). El bot no se frena con los avisos: **si TikTok sanciona la cuenta, el bot seguirá intentándolo** mientras dure la sanción, y esos intentos pueden alargarla. Si te llega el correo de un aviso de TikTok o ves en *Registro* que los privados no llegan, puedes **pausar el bot desde Inicio** el tiempo que quieras y avisar a soporte.

**¿Y si subes varios reels el mismo día?** No hay que hacer nada. El bot lee los comentarios de **todos tus reels juntos** (la lista de comentarios de TikTok Studio): cada 3–5 minutos cuando hay movimiento (un reel publicado hace menos de 3 horas o comentarios en la última media hora) y cada 6–12 minutos cuando está tranquilo, así que un reel nuevo entra solo en cuanto alguien comenta. Todos los comentarios van a **una sola fila**. Se atiende **por orden de llegada**: quien comentó antes recibe antes su mensaje, sea del video que sea. En *Ajustes* puedes cambiarlo a «video más reciente primero» (dentro de cada video, los comentarios con más «me gusta», como dice tu instructivo), pero así los comentarios de videos antiguos pueden esperar mucho. Quien comenta en varios reels recibe **un solo mensaje**. Además, cada 12 horas el bot repasa toda la lista de comentarios por si se le escapó alguno. El enlace del mensaje lleva el número del reel, así que en tu landing ves qué reel trae a cada persona. Más reels no hacen que el bot vaya más rápido: el ritmo lo marca la **velocidad de respuesta** que eliges en *Inicio*. Si llegan muchos comentarios, la cola crece y en *Inicio* ves cuánto tardará en vaciarse.

---

## 1. Antes de empezar

- Una computadora **Mac o Windows** que pueda quedarse **encendida todo el día**, con internet. La pantalla se puede apagar; el bot no deja que la computadora entre en reposo.
- **El navegador del bot** lo pone el instalador: en Mac descarga «Google Chrome for Testing» (aparte de tu Chrome); en Windows usa Google Chrome y lo instala si falta.
- Tus textos: varias versiones del mensaje privado, de la respuesta pública y de la respuesta para mensajes cerrados, y la dirección de tu landing.

## 2. Instalar (una sola vez)

1. Descarga el bot desde el enlace que te mandamos (si es una página de GitHub: botón verde **«Code» → «Download ZIP»**) y **descomprímelo** (Mac: doble clic sobre el .zip; Windows: clic derecho → **«Extraer todo…»** → **«Extraer»**). Puede quedarse en Descargas: el instalador copia el bot solo a una carpeta segura, porque esas carpetas se limpian o se sincronizan y el bot dejaría de funcionar:
   - Mac: `Aplicaciones › Bot TikTok`, dentro de tu usuario (`~/Applications/Bot TikTok`).
   - Windows: `%LOCALAPPDATA%\Programs\Bot TikTok`.

   Después de instalar puedes borrar el .zip y lo descomprimido.
2. En la carpeta descomprimida hay una carpeta para cada sistema: **`MAC`** y **`WINDOWS`**. Entra en la tuya y haz doble clic en **`INSTALAR`**:
   - **Mac:** `MAC › INSTALAR.command`. La primera vez el Mac dice que **no puede verificarlo** (es normal: el programa no viene de la App Store). Pulsa **«Listo»**, abre **Ajustes del Sistema → Privacidad y seguridad**, baja hasta el aviso de `INSTALAR.command` y pulsa **«Abrir igualmente»** (pide la contraseña del Mac). En Mac más antiguos basta con **clic derecho → Abrir → Abrir**. Solo pasa con el instalador: los demás botones de la carpeta `MAC` ya se abren sin aviso.

   En cada carpeta hay cuatro botones: **INSTALAR**, **INICIAR-SESION** (volver a conectar TikTok), **ACTUALIZAR** (lo usa soporte) y **DESINSTALAR**. Usa solo los de tu sistema.
   - **Windows:** `WINDOWS › INSTALAR.bat`. Si aparece «Windows protegió su PC», pulsa **Más información → Ejecutar de todas formas**. Si Windows pide permiso para instalar Google Chrome, acéptalo.
3. Espera a que termine (unos minutos). No hay que escribir nada.
4. Al terminar **se abre el panel en tu navegador**:
   - Te pide **crear una contraseña** para el panel. Elige una y apúntala.
   - Después te lleva a **Inicio**, que muestra la lista **«Antes de que el bot pueda trabajar»**: conectar tu cuenta de TikTok (sección 3), tus textos, el enlace de tu página y el **correo de alertas** (ver *Correo*).
   - El bot empieza en **modo de prueba**: hace todo menos enviar (ver *Inicio*).
5. En el Escritorio tendrás dos accesos directos: **«Panel del bot»** e **«Iniciar sesión del bot»**.

A partir de aquí el bot y el panel **arrancan solos** cada vez que enciendes la computadora e inicias sesión, y se vuelven a abrir solos si se cierran.

**Ojo: arrancan cuando alguien entra en tu usuario de la computadora.** Tras un corte de luz o un reinicio (por ejemplo, una actualización de Windows de madrugada) se quedan parados hasta que alguien entre, y no llega ningún aviso. Para que arranquen sin nadie, activa el inicio de sesión automático:
- **Mac:** *Ajustes del Sistema → Usuarios y grupos → «Iniciar sesión automáticamente como»* → tu usuario (con FileVault activado macOS no lo permite). En una Mac de escritorio, también *Energía → «Arrancar automáticamente después de un corte de suministro eléctrico»*.
- **Windows:** *Configuración → Cuentas → Opciones de inicio de sesión* → **«Usar mi información de inicio de sesión para finalizar automáticamente la configuración después de una actualización»**. Para cualquier otro reinicio, el inicio de sesión automático de Windows lo deja configurado soporte.

Con el inicio de sesión automático, cualquiera que tenga la computadora delante entra en tu usuario.

**Mac 13 o posterior:** al instalar sale un aviso de «Ítem en segundo plano añadido». En *Ajustes del Sistema → General → Ítems de inicio* (dentro de «Permitir en segundo plano») aparece como **«python3.12»** (o «python3»), con un icono genérico: **es el bot. Déjalo activado.** Si lo desactivas, el bot y el panel dejan de arrancar; para arreglarlo, vuelve a activarlo ahí o abre otra vez INSTALAR.

> Si algún día mueves la carpeta a otro sitio, vuelve a hacer doble clic en el instalador.
>
> Si algo falla, la ventana del instalador no se cierra sola: dice qué pasó. Haz una captura y envíala al soporte.

## 3. Conectar tu cuenta de TikTok (una sola vez)

El bot usa su **propio Chrome**, separado del tuyo. Tu Chrome personal no se toca y puedes usarlo a la vez que el bot. En Mac, el del bot se llama **«Google Chrome for Testing»** y tiene su propio icono en el Dock: ese es el del bot.

1. En el panel, pulsa **«Conectar mi cuenta»** (en Inicio, o en la página **Tu cuenta de TikTok**). Se abre una ventana de TikTok.
2. En la app de TikTok del celular, comprueba que está abierta **la cuenta que usará el bot**. En la ventana elige **«Usar código QR»** y escanéalo (Perfil → ☰ → icono de escanear).
3. Cuando veas tu cuenta dentro, vuelve al panel y pulsa **«Ya entré»**.
4. En un minuto, el panel muestra **«Conectada: @tucuenta»**. No hay que escribir la cuenta en ningún sitio: el bot la toma de la sesión.

**Cuentas de empresa:** funcionan igual. El bot se da cuenta solo de que la cuenta es de empresa y abre los mensajes por la vía para empresas. No tienes que hacer nada: en **Administración** queda apuntado «Cuenta de empresa detectada: el bot usa la vía de empresa». Si alguna vez TikTok no deja abrir el chat de una persona, el bot le contesta en público y sigue con las demás (no se para).

Mientras no conectes la cuenta, el panel dice **«Falta conectar tu cuenta de TikTok»** y el bot no hace nada. En la misma página puedes **volver a iniciar sesión** (si TikTok la cierra) o **desconectar** la cuenta para poner otra. También sigue estando el acceso «Iniciar sesión del bot» en el Escritorio, que hace lo mismo desde una ventana de Terminal. Al terminar, pulsa Enter en esa ventana; si la cierras sin más, el bot vuelve a arrancar igual (y si no, el panel lo arranca en un par de minutos).


- No cierres ni uses la ventana de Chrome del bot mientras trabaja.

**La ventana del bot se abre minimizada.** Cuando el bot arranca, su Chrome se queda minimizado en el Dock (Mac, icono «Google Chrome for Testing») o en la barra de tareas (Windows) y trabaja igual. Puedes usar la computadora y tu propio Chrome con normalidad.
- Si quieres ver qué hace, haz clic en ese Chrome del Dock o de la barra de tareas. Mirar no le molesta; solo no escribas ni hagas clic dentro de la página.
- Puedes volver a minimizarla cuando quieras. **No la cierres**: si se cierra, el bot se vuelve a abrir solo en un minuto, pero pierde lo que estaba haciendo en ese momento.
- Si el bot se queda **trabado** (abierto, pero 10 minutos sin avanzar), se cierra y se vuelve a abrir solo, con su Chrome. No se repite ningún mensaje: si estaba a mitad de uno, al volver mira en el chat si salió.
- La pantalla se puede apagar. Lo que no puede es **dormirse la computadora**:
  - **Mac:** déjalo **enchufado y con la tapa abierta**. El bot impide que el Mac se duerma solo, pero si cierras la tapa el Mac se duerme igual (salvo que tenga un monitor, teclado y ratón conectados).
  - **Windows:** con el **inicio de sesión automático** activado (ver sección 2), para que después de un reinicio o una actualización el bot arranque solo.

## 4. El panel

Abre **«Panel del bot»** (o ve a `http://127.0.0.1:8765` en tu navegador) y entra con tu contraseña (si hay varios usuarios, también con tu nombre de usuario; ver *Usuarios*). Solo funciona en esa computadora.

**Modo claro u oscuro:** el botón de arriba a la derecha (🌙 *Modo oscuro* / ☀️ *Modo claro*) cambia el panel con un clic, y el navegador lo recuerda. Si nunca lo pulsas, el panel usa el mismo modo que la computadora.

### Inicio

![Inicio del panel](docs/capturas/panel-inicio.png)

- **Estado:** *Trabajando*, *Descansando* (sus pausas normales, con la hora a la que sigue), *En pausa* (la pusiste tú), *Sin internet* (la computadora perdió la conexión: el bot no toca TikTok, mira cada minuto y sigue solo cuando vuelve; no cuenta como fallo del bot), *Necesita a una persona*, *Sesión de TikTok cerrada* o *El bot no responde* (lleva más de 10 minutos sin dar señal de vida: la computadora está dormida o apagada, o el bot se cerró). Cada estado tiene su color y su icono, y debajo dice **qué tienes que hacer tú** (casi siempre, nada). La página se actualiza sola cada 20 segundos.
- **Antes de que el bot pueda trabajar:** mientras falte algo (el correo de alertas, la landing o algún texto necesario), Inicio muestra una lista con lo que falta y un botón para ir a cada sitio. Cuando está todo, desaparece.
- **Pausar / Reanudar:** para el bot **un rato** (sigue abierto, con su ventana de Chrome) o lo pone en marcha. «Reanudar» también es el botón que hay que pulsar después de resolver un captcha o de volver a iniciar sesión.
- **Apagar el bot / Encender:** «Apagar el bot» (debajo de Pausar, pide confirmación) lo apaga **del todo**: cierra su ventana de Chrome, deja de escribir y la computadora ya puede dormir. **Sigue apagado aunque reinicies la computadora.** Los comentarios nuevos se quedan esperando y se atienden al pulsar **«Encender»**. El panel sigue disponible para volver a encenderlo. No cierres la ventana de Chrome del bot a mano para apagarlo: el sistema la vuelve a abrir.
- **Avisos:** si **no te están llegando los correos de aviso** (con el motivo y un enlace para revisar el correo). Los avisos de TikTok no paran al bot: quedan en *Administración* y te llega un correo informativo.
- **Cola:** cuántas personas esperan su mensaje, cuánto lleva esperando la más antigua y **«Todas atendidas en ~X»**: lo que tardará el bot en atenderlas a la velocidad y con el máximo al día elegidos (si la cola es más grande que el máximo de un día, cuenta un día por cada máximo). El cálculo es prudente: no cuenta con el extra para seguidores, porque no se sabe de antemano quién te sigue.
- **Velocidad de respuesta:** el bot trabaja **exactamente** con lo que eliges aquí. Arriba de la tarjeta ves lo que usa ahora:
  - **Escribe cada ~X:** el tiempo medio entre un mensaje (o respuesta pública) y el siguiente: ~7,5 min, ~4 min, ~2,5 min, **~1,5 min (recomendada, con la que empieza)**, ~1 min o ~40 s. Cada pausa varía un poco al azar para parecer una persona. Las dos más rápidas están en rojo: pueden hacer que TikTok frene o bloquee la cuenta, y para guardarlas hay que marcar «Entiendo el riesgo».
  - **Descansos:** además, cada 50 personas atendidas descansa 10 minutos (cuenta personas, no acciones: con «A todos» el privado y la respuesta pública a la misma persona cuentan una vez), y cada noche descansa 5 horas seguidas (empieza entre la 1:00 y las 2:00 de la madrugada, hora de Utah, y acaba entre las 6:00 y las 7:00).
  - **Con lo que trae de serie** (~1,5 min, 300 + 100 al día, «A todos»): unas **300 personas al día** a quien no te sigue y, si parte de la gente te sigue, hasta unas **350** (el tope de la velocidad: 700 acciones al día, dos por persona). Con «Solo a quien tiene los mensajes cerrados» llega a las 300 + el extra de seguidores.
  - **20 comentarios en ~X:** cuánto tarda en atender a 20 personas con esa velocidad, contando los descansos cortos. Depende también de cómo responde (*Ajustes*): con «A todos» cada persona lleva dos acciones (privado y respuesta pública), así que tarda más que solo con el privado.
  - **Máximo al día A + B:** el máximo de mensajes privados al día a quien no te sigue (A) y el extra para quien te sigue (B). Si con la velocidad elegida no da tiempo a llegar a ese máximo, debajo dice cuántos caben de verdad («a esta velocidad, unos N»).
  - Cada velocidad tiene además un tope por hora (para que no haga muchos seguidos) y uno por día; ningún tipo de acción (privados o respuestas públicas) puede gastar más de tres cuartas partes del tope por hora.
  - Todas estas cifras salen de las mismas cuentas que usa el bot para decidir cuándo escribe. Si TikTok avisa, el bot **no** baja el ritmo solo: si quieres ir más despacio, elige aquí una velocidad más lenta o pausa el bot.
- **Máximo de mensajes privados al día:** 40, 60, 100, 150, 250, **300 (recomendado, con el que empieza)** o 400. Quien no entra hoy queda en la cola para mañana. Por encima de 300 está en rojo y hay que marcar «Entiendo el riesgo»: lo que más vigila TikTok es el total de mensajes al día a gente que no te sigue.
- **Además, a quien sigue tu cuenta:** Apagado, +50, **+100 (recomendado, con el que empieza)** o +200 (rojo). Son mensajes extra al día solo para quien sigue tu cuenta: les llega a la bandeja normal (no a «Solicitudes») y TikTok los vigila menos. El bot lo sabe al abrir el perfil de la persona, justo antes de escribirle. Si el cupo general se llena, sigue escribiendo a los seguidores y deja a los demás **en su sitio** de la cola para el día siguiente; para saber quién sigue la cuenta mira perfiles al mismo ritmo elegido.
- **Textos:** escribe **3 o más versiones** de cada mensaje. El bot las va alternando; mandar siempre el mismo texto es lo que TikTok detecta antes como spam.

Si arriba ves la franja amarilla **«Modo de prueba activo»**, el bot hace todo menos pulsar «enviar» y «publicar». Se desactiva en *Ajustes*. Al quitarlo, las personas atendidas durante la prueba vuelven a la cola y reciben su mensaje de verdad (nadie se queda sin él, tampoco quien el bot estaba atendiendo justo en ese momento).

### Textos

![Textos](docs/capturas/panel-textos.png)

- Públicos (en los comentarios): **respuesta pública**, **respuesta alternativa** (mensajes cerrados, o TikTok no dejó que le llegara el privado), **recordatorio** (ya tenía la info y vuelve a comentar), **ya estamos en contacto** (ya dejó su número) y **comentario fijado**. Nunca pueden llevar un número de teléfono.
- Privados: **mensaje con el enlace**, **cuando deja su número**, **cuando pregunta o duda**, **ánimo** (cuando se muestra interesado), **seguimiento** (`{vendedor}` = quien habló con la persona) y **bienvenida** (`{youtube}` = tu video de YouTube).
- Escribe **varias versiones** de cada uno; el bot va alternándolas.
- Puedes usar `{nombre}` (el nombre de la persona; si no se sabe, se quita solo) y `{landing}` (tu landing, con el seguimiento de qué reel trae a cada persona).
- Debajo de cada texto ves cómo quedará. Apaga el interruptor **«Activa»** para dejar de usar una versión sin borrarla, y pulsa **«Guardar»**.

### Ajustes

![Ajustes](docs/capturas/panel-ajustes.png)

- **Respuesta pública:**
  - *Solo a quien tiene los mensajes cerrados* (recomendado): un mensaje privado a cada persona; respuesta pública solo si no se le puede escribir. Además, en cada reel nuevo **publicas tú y fijas** un comentario (por ejemplo «¿Quieres info? Escríbenos por mensaje»): desde la app tarda unos segundos. El bot no lo hace porque abrir la página del vídeo hace que TikTok pida captchas.
  - *A todos*: mensaje privado **y** respuesta pública a cada persona. Gasta más acciones, así que se atiende a menos gente al día.
  - *Solo respuestas públicas*: sin mensajes privados. Úsalo solo si TikTok te limita los mensajes.
- **Si el mensaje privado no sale, intentarlo… veces** (de 1 a 5; recomendado 3): cuántas veces prueba el bot el privado con una persona antes de contestarle en público pidiéndole que te escriba.
- **Enlace de tu página (landing)**: la página de la academia a la que el bot manda a cada persona (por ejemplo, la de la clase gratis). **Palabras ofensivas** (esas personas reciben el mensaje privado pero nunca una respuesta pública) y **cuentas del equipo** (sus comentarios se ignoran).

### Correo

![Correo](docs/capturas/panel-correo.png)

Aquí eliges **desde qué correo** te escribe el bot y **a quién** avisa. Lo configuras tú y lo puedes cambiar cuando quieras (por ejemplo, para añadir otro correo que reciba los avisos). Una vez hecho, la página muestra desde qué correo envía, a quién avisa y un botón **«Enviar correo de prueba»** para comprobar cuando quieras que los avisos llegan.

Pasos (la página te lleva de la mano, con un botón para cada paso en Google):

1. **Ten un Gmail para el bot** (mejor uno nuevo solo para esto, por ejemplo `alertas.academia@gmail.com`).
2. **Activa la «Verificación en 2 pasos»** en ese Gmail.
3. **Crea una «contraseña de aplicación»** (16 letras) y pégala en la página. No es la contraseña con la que entras a Gmail.
4. Escribe **a quién avisar** (uno por línea): tú y quien te da soporte. Si lo dejas vacío, avisa al mismo correo del bot.
5. Pulsa **«Guardar y enviar correo de prueba»**. Si todo está bien, llega un correo de prueba (si no se ve, mirar en Spam). Si algo falla, no se guarda nada y la página dice qué corregir. Si Gmail rechaza la contraseña, casi siempre es que la contraseña de aplicación se creó en **otra** cuenta de Google.

Para cambiarlo después, pulsa **«Cambiar»**: la contraseña guardada se mantiene si no cambias de correo.

Si en **Inicio** ves el aviso rojo **«Falta configurar el correo de alertas»**, es que todavía no está hecho.

- **Orden y comentarios repetidos**: por orden de llegada (recomendado, con el que empieza) o video más reciente primero; cada cuántos días, como mucho, se le responde en público a quien vuelve a comentar.
- **Conversación por mensaje privado**: encender o apagar la lectura de mensajes, **palabras que pasan la conversación a tu equipo** (precio, queja…), palabras de interés y cuántas respuestas automáticas como mucho por persona.
- **Leads**: correos que reciben cada número y, si usas GoHighLevel, el enlace de su «Inbound Webhook» para que cada lead entre solo (tiene que empezar por `https://`; no se aceptan direcciones internas de la computadora o de la red). Horas de espera antes del «¿cómo te fue?».
- **Bienvenida a seguidores nuevos**: encenderla y el enlace del video de YouTube (sin enlace no se manda).

### Leads

- Cada persona que dejó su número (te llega también un correo **📞 Lead nuevo: @usuario**; el número va dentro del correo, no en el asunto, para que no salga en las notificaciones del móvil): cuándo, su @, el número (con botón **«Abrir en WhatsApp»**), de qué video vino y su palabra clave. Se descarga para Excel.
- Cuando alguien del equipo hable con ella, escribe quién fue (opcional) y pulsa **«Ya hablé con la persona»**: el bot le escribirá el seguimiento.
- Arriba salen las personas que **esperan que alguien del equipo les conteste** (preguntaron precios, se quejaron…). Contéstales desde la app de TikTok y pulsa «Ya le contesté», o «Que la atienda el bot» para que vuelva a contestarle él.

### Registro y Reels

![Registro](docs/capturas/panel-registro.png)

- **Registro:** los últimos 500 comentarios y qué se hizo con cada uno. Puedes filtrar por estado, **buscar** por @usuario o texto y **exportar a CSV** (se abre con Excel). Con **«Descargar actividad (para soporte)»** bajas un .csv con todo lo que hizo el bot en los últimos 7 días (cada acción con su resultado y lo que tardó, avisos de TikTok, errores, cortes de internet, descansos y el estado de la cola). Si algo no va bien, descárgalo y mándaselo a soporte: con él se ve dónde se atasca.
- **«Enviar mensaje privado ahora»:** sale en cada persona a la que no le llegó el mensaje privado (TikTok no lo dejó pasar, tenía los mensajes cerrados o solo se le contestó en público). Al pulsarlo, el bot le manda **en unos segundos** el mensaje privado de *Textos* (sin esperar su turno) y la fila dice cómo fue: enviado, o que TikTok tampoco lo dejó pasar. Si el bot está en pausa o parado, sale cuando vuelva a trabajar. Úsalo con cabeza: cada intento que TikTok rechaza puede alargar su bloqueo.
- **Reels:** los reels que el bot vigila y la **palabra clave** de cada uno (sale sola del texto del video, «Comenta "VENTAS"…»; la puedes cambiar). El bot responde a todos los comentarios igual: la palabra solo sirve para saber de qué video vino cada lead. Cuando fijes el comentario en uno, pulsa «Ya lo fijé» para llevar la cuenta.

### Usuarios

Debajo de la cabecera ves con qué usuario has entrado, y los enlaces **Administración**, **Usuarios** y **Salir**.

- Al instalar (o al actualizar desde una versión anterior), la contraseña del panel es la del usuario **«Dueño»**. Mientras haya un solo usuario se entra como siempre, solo con la contraseña.
- En **Usuarios** el dueño puede dar de alta a más personas, cada una con su nombre, su contraseña y un rol:
  - **Dueño** y **Soporte:** pueden hacerlo todo.
  - **Equipo:** Inicio (ver, pausar y reanudar), Leads, Textos, Registro y Reels. No puede tocar Ajustes, Correo, la cuenta de TikTok, la velocidad, los usuarios ni Administración.
- También se cambia el rol o la contraseña de alguien y se da de baja a quien ya no debe entrar. Siempre tiene que quedar al menos un Dueño.
- Con varios usuarios, la pantalla de entrada pide **usuario y contraseña**. Tras 5 contraseñas incorrectas de un usuario, ese usuario espera un poco antes de volver a probar (los fallos de otro no te bloquean).
- **Salir** cierra el panel solo en ese navegador. Para cerrarlo en **todos** los navegadores (por ejemplo, si alguien dejó una sesión abierta en otra computadora), el dueño pulsa **«Cerrar todas las sesiones»** en Usuarios.

### Administración

Solo para Dueño y Soporte. Muestra **todo lo que pasa** en la instalación:

- **Línea de tiempo:** lo que hace cada usuario en el panel (quién, qué y cuándo; en Ajustes y Textos, el valor de antes y el de después) y lo que hace el bot, por fecha. Se filtra por usuario, nivel (info, aviso, error, crítico), días o texto, y se exporta a CSV.
- **Errores y fallos:** agrupados, con cuántas veces pasó, la primera y la última vez y la captura si la hay.
- **Avisos de TikTok:** cada aviso que mostró TikTok (con su captura; el bot siguió trabajando), captchas, sesión cerrada y privados que no llegan.
- **Salud:** estado del bot, última señal de vida, cola, versión, sistema y espacio en disco.
- **Usuarios y accesos:** quién entró, contraseñas incorrectas e intentos de entrar donde su rol no le deja.

Las contraseñas, las claves y el enlace del webhook nunca quedan escritos en el registro (tampoco si una acción falla o el panel la rechaza: también queda apuntada). Se guarda 180 días (se limpia solo cada día). Las descargas a CSV van preparadas para que Excel no ejecute fórmulas escritas en nombres o comentarios.

Las capturas de pantalla de los errores (se guardan 30 días y la última va en algunos correos) salen **borrosas** cuando son de un chat o de la bandeja de mensajes, para que no lleven teléfonos ni conversaciones.

#### Aviso a soporte por internet

Para que soporte vea a tiempo si algo falla, la instalación puede mandar un aviso técnico a nuestro servidor de soporte, aunque el bot esté parado (mientras el panel siga abierto).

- **Qué se envía:** lo que hace el bot (avisos de TikTok, errores, pausas), el registro de Administración, una señal de vida cada 5 minutos (estado, cola, versión, sistema y espacio en disco) y el resumen de cada mañana.
- **Qué no se envía nunca:** mensajes privados, comentarios, teléfonos, contraseñas, cookies ni capturas. Los @usuario de quienes comentan van cambiados por un código, para poder contar sin saber quiénes son.
- **Cómo se activa:** lo conecta soporte en **Administración › Salud**, con un código de alta de un solo uso y su clave de soporte. Hasta entonces no sale nada. Si un día no hay internet, no se pierde nada: se envía cuando vuelve.
- **Cómo se apaga:** soporte lo puede apagar o desconectar desde el mismo sitio, también con su clave de soporte. Salud enseña siempre si está conectado y encendido.

## 5. Los emails del bot

Todos llegan de **«Bot de TikTok»** y el asunto empieza con un color, para encontrarlos de un vistazo entre muchos correos:

- 🔴 **Te necesita:** tienes que hacer algo (el correo dice qué, paso a paso).
- 🟠 **Avisa a soporte.**
- 🟡 **Solo para que lo sepas:** se arregla solo.
- 📊 **Resumen** de cada mañana.

| Asunto (empieza por «Bot de TikTok ·») | Qué significa | Qué hacer |
|---|---|---|
| 📊 **Ayer: N mensajes y N respuestas** (9:00 a. m., hora de Utah) | Lo que hizo ayer y cómo está la cola. | Nada. **Si una mañana no llega**, la computadora o el bot están apagados. |
| 🟡 **TikTok mostró un aviso: el bot sigue trabajando** | TikTok enseñó un aviso (ir demasiado rápido, cuenta restringida, una ventana o un aviso que el bot no conoce…). El bot lo apuntó con una captura y **sigue trabajando**; no se para ni baja el ritmo. Si hay más avisos en las 6 horas siguientes, no llega otro correo: los ves en *Administración*. | Nada obligatorio. Mira la captura: si habla de tu cuenta (bloqueo, límite, normas) y prefieres no arriesgar, **pausa el bot** desde Inicio y avisa a soporte. |
| 🟡 **El bot está teniendo errores: sigue intentándolo** | Fallaron varias acciones seguidas (una página que no cargó, un botón que no apareció…). El bot **no se para**: sigue con lo siguiente y reintenta esas acciones más tarde. Como mucho un correo cada 6 horas. | Nada. Si llega todos los días, avisa a soporte. |
| 🟡 **Estuvo N sin internet: ya sigue solo** | La computadora se quedó 30 minutos o más sin internet. Mientras tanto el bot no hizo nada y los comentarios esperaron en la cola. | Nada. Si pasa a menudo, revisa el wifi y que la computadora no se duerma. |
| 🟡 **N personas esperan respuesta** | Entran más comentarios de los que se pueden atender. | Opcional: elegir una velocidad más rápida en *Inicio* (más riesgo) o limitar los días de antigüedad en *Ajustes*. |
| 🔴 **Te necesita: TikTok pide un captcha / verificar la cuenta** | El bot no lo resuelve solo. | Abre la ventana de Chrome del bot, resuélvelo tú y pulsa **Reanudar** en el panel. |
| 🟠 **TikTok no dejó escribir un privado con la cuenta de empresa: el bot sigue** | La cuenta es de empresa y esta vez TikTok llevó al bot al «Centro para empresas» en lugar de abrir el chat. A esa persona se le contesta en público y el bot **sigue** con las demás. Como mucho un correo cada 6 horas. | Si llega a menudo, reenvíalo a soporte (lleva la captura). |
| 🔴 **Te necesita: vuelve a iniciar sesión en TikTok** | TikTok cerró la sesión del bot. | En el panel, **Tu cuenta de TikTok → «Volver a iniciar sesión»** (sección 3), una sola vez con QR, y después **Reanudar**. |
| 🔴 **Te necesita: falta configurar algo en el panel** | Por ejemplo, no hay textos o falta el enlace de tu página. | Abre el panel: en Inicio está la lista de lo que falta. |
| 🔴 **No responde desde hace N min** | El bot no da señales de vida. | Comprueba que la computadora está encendida, despierta y con internet, y que Chrome del bot sigue abierto. Si no se arregla, reiníciala. |
| 🟠 **La revisión diaria de pantallas falló** | TikTok cambió algo en su página. | Avisa a soporte. |
| 🟠 **El mismo fallo se repitió N veces: avisa a soporte** | El mismo fallo (por ejemplo, «No aparece el botón Mensaje») salió 5 veces en un día. El bot sigue trabajando, pero suele ser que TikTok cambió esa página. Lleva la captura de la última vez. | Reenvía el correo a soporte. |
| 🟠 **El bot se trabó N veces hoy y se reinició solo** | Se quedó trabado 3 veces en un día. Cada vez se reinició solo y sigue trabajando, pero algo no va bien. | Reenvía el correo a soporte. |

Al final de algunos correos hay un «Detalle técnico (para soporte)»: no hace falta entenderlo, solo reenviarlo si soporte lo pide.

## 6. Reglas para que la cuenta esté tranquila

- **Mientras el bot esté encendido, nadie responde comentarios ni manda mensajes a mano desde la cuenta.** Atended solo los mensajes que llegan (o que lo haga ManyChat). TikTok también cuenta lo que se hace a mano.
- No uses ni cierres la ventana de Chrome del bot (minimizada está bien).
- Desactiva otras respuestas automáticas a comentarios (por ejemplo, GoHighLevel) para que nadie reciba dos mensajes.
- El bot lee los mensajes que llegan: a quien escribe le manda el enlace o le pide su número, y los números quedan en **Leads**. Quien pregunta algo que el bot no sabe contestar aparece en Leads para que lo atienda alguien del equipo.
- **Los primeros días, ve despacio:** si la cuenta nunca ha enviado tantos mensajes, la primera semana puedes usar ~2,5 min y después pasar a la recomendada (~1,5 min, con la que empieza). No empieces en las rojas. El primer día, pide a 3–5 personas del equipo que comenten un reel y comprueba que les llega el mensaje privado.
- Usa la cuenta con normalidad (sube reels como siempre). Un mensaje privado corto y natural, sin muchos emojis, pasa mejor que uno largo de venta.

## 7. Actualizar (lo hace el soporte)

1. Se copia la versión nueva **en una carpeta nueva**, al lado de la actual. La anterior no se toca.
2. En la carpeta nueva, haz doble clic en `MAC › ACTUALIZAR` o `WINDOWS › ACTUALIZAR`. Para el bot, hace una copia de seguridad de los datos, actualiza y vuelve a arrancar el bot con la versión nueva. Si algo falla por el camino, la base de datos vuelve a como estaba y se vuelve a arrancar la versión anterior.
3. **Para volver atrás:** desde la carpeta anterior, `scripts/actualizar.command` o `scripts\actualizar.bat` con `--restaurar "<copia>"`. La ruta exacta de la copia aparece al terminar la actualización.

Tus datos (comentarios, textos, ajustes, sesión de TikTok) no están en esta carpeta, sino aquí:

- Mac: `~/Library/Application Support/BotTikTok`
- Windows: `%LOCALAPPDATA%\BotTikTok`

Las copias de seguridad están dentro, en `copias/`.

**Limpieza automática:** una vez al día, en el descanso, el bot borra lo que solo es registro: eventos, conversaciones y el registro de Administración de más de 180 días, el historial de acciones de más de 400 días, las copias de seguridad de más de 90 días (siempre quedan las 5 más recientes) y, a los 7 días, el perfil de Chrome que se aparta al desconectar una cuenta. Las personas atendidas, sus comentarios, los leads, los textos y los ajustes no se borran nunca: sin ellos el bot volvería a escribir a quien ya tiene el enlace.

## 8. Desinstalar

1. Abre la carpeta del bot (Mac: `Aplicaciones › Bot TikTok › BOT-TIKTOK-APP-…`; Windows: `%LOCALAPPDATA%\Programs\Bot TikTok\BOT-TIKTOK-APP-…`; en los dos, la más reciente).
2. Doble clic en `MAC › DESINSTALAR` o `WINDOWS › DESINSTALAR`.
3. Pregunta si quieres **apartar tus datos**:
   - **No** (lo normal): los datos se quedan donde están. Si vuelves a instalar, el bot sigue como estaba (misma cuenta, textos y ajustes).
   - **Sí**: la carpeta de datos se renombra a `BotTikTok-desinstalado-<fecha>` (**no se borra nada**). Una instalación nueva empieza vacía. Para recuperarlos, devuélvele el nombre `BotTikTok` antes de instalar.
4. El bot y el panel se paran, ya no arrancan solos y desaparecen los accesos directos del Escritorio. Después puedes llevar la carpeta del programa a la papelera.

## 9. Acceso remoto para soporte (AnyDesk)

1. Descarga AnyDesk desde **anydesk.com** e instálalo.
2. Cuando el soporte te lo pida, abre AnyDesk y dicta el número de **«Este escritorio»**.
3. Acepta la conexión cuando aparezca el aviso. Puedes cortarla cuando quieras cerrando AnyDesk.
4. No compartas ese número con nadie más.

## 10. Problemas frecuentes

- **El panel no abre:** reinicia la computadora y entra en tu usuario (el panel arranca al iniciar sesión). En Mac, comprueba también que «python3.12» sigue activado en *Ítems de inicio* (sección 2). Si sigue igual, avisa al soporte.
- **Abres INICIAR-SESION desde la carpeta descargada y no desde la instalada:** funciona igual.
- **Alguien del equipo olvidó su contraseña:** el dueño le pone una nueva en **Usuarios**.
- **El dueño olvidó la contraseña del panel:** avisa al soporte. La contraseña no se puede leer (en el archivo `.env` de la carpeta de datos solo hay un resumen cifrado): soporte escribe una contraseña nueva en la línea `PANEL_CONTRASENA=` y, al abrir el panel, esa pasa a ser la del usuario «Dueño» (y se guarda cifrada). Los textos, ajustes, usuarios y la cuenta de TikTok no se tocan.
- **El panel vuelve a pedir la contraseña:** pasa cada 30 días, después de pulsar «Salir» en ese navegador (debajo de la cabecera o al final de Ajustes), si el dueño pulsó «Cerrar todas las sesiones», y una vez al actualizar a la versión con usuarios. Es normal.
- **No llegan los emails:** revisa la carpeta de spam. (Si la contraseña del correo lleva ñ o acentos y tu servidor no la acepta, el panel lo explica al probar el correo.) En el panel, en **Correo**, pulsa otra vez **«Guardar y enviar correo de prueba»**: si algo falla, te dice qué es.

---

## Para desarrollo

Requisitos: [uv](https://docs.astral.sh/uv/) y Google Chrome.

```bash
uv sync                               # Python 3.12 y dependencias exactas (uv.lock)
uv run pytest                         # tests
uv run python -m bot --help           # órdenes: iniciar-sesion, panel, instalar, desinstalar, actualizar
uv run python -m bot instalar --solo-mostrar
uv run python scripts/probar_alertas.py tu@email.com   # envía las 5 alertas de prueba (SMTP del .env)
uv run python -m bot clave-soporte    # crea o cambia la clave de soporte (la pide Administración para el servidor de soporte)
```

Variable `BOT_TIKTOK_DATOS` para usar otra carpeta de datos (tests). El código no guarda nada dentro de esta carpeta.
