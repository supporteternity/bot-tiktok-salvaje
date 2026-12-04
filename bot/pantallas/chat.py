"""Chat (PLAN-OFICIAL §9 P4, tarea D2): abrir el chat desde el perfil, escribir a ritmo humano, enviar y
VERIFICAR que el mensaje aparece como nuestro. En modo de prueba se escribe y se borra: nunca se envía.

Auditoría 28 nov (ideas del repositorio 11AnJo/tiktok_dm):
- Enlace directo al chat (`url_chat`) cuando se sabe el número interno de la persona y su perfil no está ya
  abierto: una página menos. Solo se escribe si se confirma que el chat es el suyo; si no, se vuelve al perfil.
  Tras FALLOS_ATAJO fallos seguidos se deja de usar hasta que se reabre el bot.
- Cuenta de empresa: si TikTok lleva al «Centro para empresas», AvisoTikTok cuenta_empresa. Desde el 30 nov (la
  cuenta del cliente es de empresa) `PantallasTikTok` lo apunta y repite con `ctx.empresa`: el chat se abre SIEMPRE
  con el enlace directo y la escena de empresa (`url_chat(..., empresa=True)`, como 11AnJo/tiktok_dm); el número
  interno, si no se sabe, se lee del perfil. Si ni así se puede, el aviso sube y el bot para (no escribe a ciegas).
- Avisos de TikTok (rojo bajo nuestro mensaje): se lanza AvisoTikTok y el núcleo lo apunta. Desde el 1 dic (decisión
  del usuario) un aviso ya no para el bot ni pausa los privados; aquí no se espera ni se cierra nada por un aviso.

Cómo se sabe que un mensaje es nuestro (visto en fixtures reales): el avatar de cada mensaje enlaza al
perfil de quien lo envió (`a[href="/@cuenta"]`).
"""

from __future__ import annotations

import logging
import re
import time
from dataclasses import dataclass
from urllib.parse import urlparse

from bot.pantallas import AvisoTikTok, ChatSinConfirmar, ErrorPantalla, ResultadoEnvio
from bot.pantallas import perfil as pantalla_perfil
from bot.pantallas.comun import Contexto, empieza_igual, es_trozo_de, escrito_bien, normalizar, teclear, vaciar
from bot.selectores import AVISOS_CHAT, RUTA_CENTRO_EMPRESAS, sel, url_chat, url_perfil

log = logging.getLogger("bot.pantallas.chat")

FALLOS_ATAJO = 3  # fallos seguidos del enlace directo al chat antes de dejar de usarlo
PASO_ESPERA_MS = 250  # cada cuánto se mira, mientras se espera el chat, si TikTok llevó al Centro para empresas
ESPERA_CHAT_NUEVO_MS = 4_000  # cuenta de empresa: margen antes de dar por nuevo un chat con la cabecera vacía
# 30 nov: antes de teclear, a que salga la lista de mensajes (como mucho) y un momento para que el chat se asiente.
ESPERA_LISTA_MS = 3_000
ASENTAR_ANTES_DE_ESCRIBIR_MS = 800
INTENTOS_ESCRIBIR = 2  # si el texto no queda bien, se borra y se teclea otra vez una sola vez
PREFIJO_VERIFICAR = 30  # caracteres del principio del texto que tienen que verse en el mensaje enviado
# Un enlace en un mensaje: «https://…», «www.…» o un dominio suelto («academia.com/clase»).
_ENLACE = re.compile(r"https?://|www\.|\b[\w-]+\.(?:com|net|org|io|co|mx|us|app|link|ly|me|info|site|online|page)\b", re.I)


# Rechazo de TikTok al enviar un privado (visto el 26 nov grabando la respuesta del servidor): status_code 7195,
# «no se envió para proteger nuestra comunidad», escena «sending_ban». No depende del idioma de la página.
CODIGO_RECHAZO = 7195
_RECHAZO = re.compile(rf'"status_code"\s*:\s*{CODIGO_RECHAZO}\b|sending_ban')


class _OidoRechazo:
    """Mientras se envía, guarda las respuestas JSON que llegan; `rechazado()` dice si alguna es el 7195.
    Solo escucha: no cambia nada de lo que se envía."""

    def __init__(self, pagina):
        self.pagina, self.respuestas = pagina, []

    def _al_responder(self, respuesta) -> None:
        try:
            if "json" in (respuesta.headers.get("content-type") or ""):
                self.respuestas.append(respuesta)
        except Exception:  # noqa: BLE001
            pass

    def __enter__(self):
        self.pagina.on("response", self._al_responder)
        return self

    def __exit__(self, *_exc) -> None:
        self.pagina.remove_listener("response", self._al_responder)

    def rechazado(self) -> bool:
        for respuesta in self.respuestas:
            try:
                if _RECHAZO.search(respuesta.text()):
                    return True
            except Exception:  # noqa: BLE001 — respuesta ya descartada por el navegador
                continue
        return False


@dataclass
class Atajo:
    """¿Funciona el enlace directo al chat? Lo comparten todas las pantallas mientras el bot está abierto.
    Con FALLOS_ATAJO fallos seguidos se deja de usar (vuelve a probarse al reabrir el bot)."""

    fallos: int = 0

    def usable(self) -> bool:
        return self.fallos < FALLOS_ATAJO

    def acierto(self) -> None:
        self.fallos = 0

    def fallo(self, usuario: str, motivo: str) -> None:
        self.fallos += 1
        log.info("Enlace directo al chat con @%s: %s; se abre desde su perfil", usuario, motivo)
        if self.fallos == FALLOS_ATAJO:
            log.warning("El enlace directo al chat falló %d veces seguidas: hasta reabrir el bot, los chats se abren "
                        "desde el perfil", FALLOS_ATAJO)


def _si_centro_empresas(ctx: Contexto, usuario: str) -> None:
    """Cuenta de empresa: TikTok lleva los mensajes al Centro para empresas y el bot no sabe escribir ahí → para.
    (El vigía también lo mira tras cada paso; aquí se mira además MIENTRAS se espera el chat.)"""
    if not urlparse(ctx.pagina.url).path.startswith(RUTA_CENTRO_EMPRESAS):
        return
    captura = None
    try:
        captura = str(ctx.nav.captura("centro-empresas")[0])
    except Exception as e:  # noqa: BLE001 — sin captura también hay que parar
        log.warning("No se pudo guardar la captura: %s", e)
    raise AvisoTikTok("cuenta_empresa", f"Al abrir el chat con @{usuario}, TikTok llevó a {ctx.pagina.url}", captura)


def _esperar(ctx: Contexto, usuario: str, loc, ms: int) -> bool:
    """Como `ctx.aparece`, pero si mientras tanto TikTok lleva al Centro para empresas, para enseguida."""
    fin = time.monotonic() + ms / 1000
    while True:
        _si_centro_empresas(ctx, usuario)
        if ctx.aparece(loc, PASO_ESPERA_MS):
            return True
        if time.monotonic() >= fin:
            _si_centro_empresas(ctx, usuario)
            return False


def _cabeceras(ctx: Contexto, usuario: str):
    """(la suya, vacía «@», con cualquier nombre)."""
    todas = ctx.loc(sel("chat_usuario"))
    return (todas.filter(has_text=re.compile(rf"^\s*@{re.escape(usuario)}\s*$", re.I)),
            todas.filter(has_text=re.compile(r"^\s*@\s*$")),  # conversación nueva: TikTok la deja vacía (25 nov)
            todas.filter(has_text=re.compile(r"@\S")))


def _con_enlace(propios) -> bool:
    """¿Alguno de nuestros mensajes del chat lleva un enlace? (D36 afinada, 26 nov)."""
    textos = propios.locator(sel("chat_mensaje_texto").css).all_inner_texts()
    return any(_ENLACE.search(t) for t in textos)


def abrir(ctx: Contexto, usuario: str, solo_mirar: bool = False, user_id: str | None = None,
          aceptar: bool = False) -> bool:
    """Abre el chat con la persona: con el enlace directo si se sabe su número interno (`user_id`) y su perfil no
    está ya abierto; si no (o si no se puede confirmar que es su chat), pulsando «Mensaje» en su perfil.
    True = se puede escribir (hay editor); False = mensajes cerrados. ErrorPantalla si no carga.
    `solo_mirar`: para comprobar un envío (no se escribe nada), con la cabecera vacía basta con que la página
    traiga el perfil de esa persona aunque el chat ya tenga mensajes (los nuestros, recién enviados).
    `aceptar` (D66): si el chat es una solicitud de mensajes sin aceptar (la persona escribió primero), se acepta."""
    usuario = usuario.strip().lstrip("@")
    if ctx.empresa:
        _abrir_empresa(ctx, usuario, user_id, solo_mirar)
        return _editor_o_cerrado(ctx, usuario, aceptar)
    if _atajo_usable(ctx, user_id) and not pantalla_perfil.en_perfil(ctx, usuario):
        if _abrir_directo(ctx, usuario, user_id):
            ctx.atajo.acierto()
            return _editor_o_cerrado(ctx, usuario, aceptar)

    if not pantalla_perfil.en_perfil(ctx, usuario):
        ctx.ir(url_perfil(usuario))

    boton = ctx.loc(sel("boton_mensaje"))
    if not ctx.aparece(boton):
        ctx.revisar()
        raise ctx.error(f"No aparece el botón «Mensaje» en el perfil de @{usuario}")
    boton.first.click()
    ctx.revisar()

    cabecera, vacia, llena = _cabeceras(ctx, usuario)
    if not _esperar(ctx, usuario, cabecera.or_(vacia), ctx.carga_ms):
        ctx.revisar()
        raise ctx.error(f"No se abrió el chat con @{usuario}")
    if not cabecera.count():
        # Puede ser que aún esté cargando: se da un margen a que salga el nombre.
        if ctx.aparece(llena, 3_000) and not cabecera.count():
            ctx.revisar()
            raise ctx.error(f"Se abrió el chat de otra persona en lugar del de @{usuario}", ChatSinConfirmar)
        if not cabecera.count() and not _chat_nuevo_con(ctx, usuario, solo_mirar):
            ctx.revisar()
            raise ctx.error(f"No se pudo confirmar que el chat abierto es el de @{usuario}", ChatSinConfirmar)
    return _editor_o_cerrado(ctx, usuario, aceptar)


def _id_para_empresa(ctx: Contexto, usuario: str, user_id: str | None) -> str:
    """Número interno de la persona (con cuenta de empresa el chat solo se abre con él). Si no viene («u:usuario» es
    una ficha provisional), se lee del JSON de su perfil; se recuerda mientras el bot está abierto."""
    if user_id and user_id.isdigit():
        return user_id
    if usuario.casefold() in ctx.ids:
        return ctx.ids[usuario.casefold()]
    if not pantalla_perfil.en_perfil(ctx, usuario):
        ctx.ir(url_perfil(usuario))
    datos = pantalla_perfil.leer_datos(ctx.pagina.content())
    if datos is None:
        # Auditoría 3 dic: la página aún no traía sus datos (carga lenta o una redirección a medias). Se espera a que
        # salga el perfil y se lee otra vez; si sigue sin datos, se recarga UNA vez.
        ctx.aparece(ctx.loc(sel("perfil_pagina")), ctx.elemento_ms)
        datos = pantalla_perfil.leer_datos(ctx.pagina.content())
        if datos is None:
            ctx.ir(url_perfil(usuario))
            datos = pantalla_perfil.leer_datos(ctx.pagina.content())
    if not (datos and datos.existe and datos.user_id and datos.user_id.isdigit()
            and (datos.usuario or "").casefold() == usuario.casefold()):
        ctx.revisar()
        if datos is None:
            motivo = "la página no trae sus datos"
        elif not datos.existe:
            motivo = "TikTok dice que esa cuenta no existe (¿cambió de @ o la borró?)"
        else:
            motivo = f"el perfil abierto es el de @{datos.usuario}"
        raise ctx.error(f"No se pudo leer el número interno de @{usuario} en su perfil (hace falta con cuenta de "
                        f"empresa): {motivo}")
    ctx.ids[usuario.casefold()] = datos.user_id
    return datos.user_id


def _abrir_empresa(ctx: Contexto, usuario: str, user_id: str | None, solo_mirar: bool) -> None:
    """Cuenta de empresa (30 nov): el chat con la escena de empresa. Nunca por el botón «Mensaje» del perfil (lleva al
    Centro para empresas) y sin perfil al que volver: si no se puede confirmar que el chat es el suyo, ErrorPantalla.
    Se confirma igual que con el enlace directo normal (su @ en la cabecera o la conversación seleccionada lleva su
    número) y, además, una conversación NUEVA: cabecera vacía, nada seleccionado en la lista y el chat sin mensajes
    (el enlace lleva su número; un chat de otra persona tendría su @ o sus mensajes)."""
    uid = _id_para_empresa(ctx, usuario, user_id)
    ctx.ir(url_chat(uid, empresa=True))
    cabecera, vacia, llena = _cabeceras(ctx, usuario)
    if not _esperar(ctx, usuario, llena.or_(vacia), ctx.carga_ms):
        ctx.revisar()
        raise ctx.error(f"No se abrió el chat con @{usuario} (cuenta de empresa)")
    if cabecera.count() or ctx.aparece(cabecera, 3_000):
        return
    if llena.count():
        ctx.revisar()
        raise ctx.error(f"Se abrió el chat de otra persona en lugar del de @{usuario} (cuenta de empresa)", ChatSinConfirmar)
    if _conversacion_abierta_es_de(ctx, uid):
        return
    # Revisión 30 nov: la lista y los mensajes cargan aparte (y despacio). Antes de dar el chat por NUEVO se espera a
    # que salga cualquiera de ellos o un nombre en la cabecera; si sale, se vuelve a mirar de quién es.
    abierta, mensajes = ctx.loc(sel("chat_conversacion_abierta")), ctx.loc(sel("chat_mensaje"))
    if ctx.aparece(llena.or_(abierta).or_(mensajes), ESPERA_CHAT_NUEVO_MS):
        if cabecera.count() or _conversacion_abierta_es_de(ctx, uid):
            return
        # Auditoría 3 dic (13 «No se pudo confirmar… (cuenta de empresa)» + 29 invitados en público): con la escena de
        # empresa la cabecera se queda en «@» y la lista no marca la conversación aunque el chat sea el suyo. Dos
        # pruebas más, las dos sin escribir nada: sus mensajes llevan su avatar (enlace a su perfil) y su
        # conversación de la lista (su número va en data-conv-id) se puede pulsar para que TikTok la abra marcada.
        if not llena.count() and _avatares_son_de(ctx, usuario):
            log.info("Chat con @%s confirmado por el avatar de sus mensajes (cuenta de empresa)", usuario)
            return
        if not llena.count() and _abrir_desde_lista(ctx, usuario, uid):
            log.info("Chat con @%s confirmado abriéndolo desde la lista (cuenta de empresa)", usuario)
            return
        if solo_mirar and not llena.count() and not abierta.count() and f"u={uid}" in ctx.pagina.url:
            # Auditoría 30 nov (M2): tras enviar el PRIMER mensaje a alguien, la cabecera puede seguir en «@» y la
            # lista sin marcar nada (visto el 27 nov). Solo se va a MIRAR: el enlace lleva su número y no hay ni
            # otro @ ni otra conversación seleccionada; `_guardado` busca además nuestro texto. Sin esto, cada
            # primer privado contaba como «no llegó».
            return
    elif not solo_mirar:
        log.info("Chat nuevo con @%s (cuenta de empresa): cabecera vacía, nada seleccionado y sin mensajes", usuario)
        return
    ctx.revisar()
    raise ctx.error(f"No se pudo confirmar que el chat abierto es el de @{usuario} (cuenta de empresa)",
                    ChatSinConfirmar)


def _atajo_usable(ctx: Contexto, user_id: str | None) -> bool:
    """Hay número interno de TikTok (solo cifras; «u:usuario» es una ficha provisional) y el enlace directo no
    se ha dado por roto."""
    return bool(user_id and user_id.isdigit() and ctx.atajo is not None and ctx.atajo.usable())


def _abrir_directo(ctx: Contexto, usuario: str, user_id: str) -> bool:
    """Enlace directo al chat. True solo si se confirma que el chat abierto es el de esa persona: su @ en la
    cabecera o, con la cabecera vacía, la conversación seleccionada lleva su número. Si no, False (se apunta el
    fallo y se va por el perfil): aquí nunca se escribe en un chat sin confirmar."""
    try:
        ctx.ir(url_chat(user_id))
        cabecera, vacia, llena = _cabeceras(ctx, usuario)
        # Se espera a CUALQUIER cabecera (también la de otra persona): así un chat equivocado se ve enseguida y no
        # al cabo de `carga_ms`. Luego se da un margen a que salga su @ (la vacía «@» puede rellenarse).
        if not _esperar(ctx, usuario, llena.or_(vacia), ctx.carga_ms):
            motivo = "no se abrió ningún chat"
        elif cabecera.count() or ctx.aparece(cabecera, 3_000):
            return True
        elif llena.count():
            motivo = "se abrió el chat de otra persona"
        elif _conversacion_abierta_es_de(ctx, user_id):
            return True
        elif not ctx.loc(sel("chat_conversacion_abierta")).count():
            # Auditoría 28 nov: conversación nueva (nunca habíais hablado): cabecera vacía y nada seleccionado en la
            # lista. No se puede confirmar, pero no es que el enlace falle: se va por el perfil sin contar fallo
            # (si no, tres bienvenidas seguidas apagaban el atajo para todo el día).
            log.info("Enlace directo al chat con @%s: conversación nueva, se abre desde su perfil", usuario)
            return False
        else:
            motivo = "no se pudo confirmar que el chat abierto es el suyo"
    except AvisoTikTok:
        raise
    except Exception as e:  # noqa: BLE001 — página que no carga, etc.: se prueba por el perfil
        motivo = f"falló ({e})"
    ctx.atajo.fallo(usuario, motivo)
    return False


def _editor_o_cerrado(ctx: Contexto, usuario: str, aceptar: bool = False) -> bool:
    editor, cerrado, solicitud = ctx.loc(sel("chat_editor")), ctx.loc(sel("chat_cerrado")), ctx.loc(sel("chat_solicitud"))
    if not ctx.aparece(editor.or_(cerrado).or_(solicitud)):
        ctx.revisar()
        raise ctx.error(f"El chat con @{usuario} no muestra ni el cuadro de texto ni el aviso de cerrado")
    if not editor.count() and solicitud.count() and solicitud.first.is_visible():
        # D66 (TikTok real, 28 nov): la persona escribió primero y su solicitud sigue sin aceptar: no hay cuadro de
        # texto hasta aceptarla. Se acepta solo cuando se va a escribir de verdad (nunca en modo de prueba).
        if not aceptar:
            ctx.revisar()
            raise ctx.error(f"El chat con @{usuario} es una solicitud de mensajes sin aceptar")
        from bot.pantallas.bandeja import aceptar_solicitud

        if not aceptar_solicitud(ctx):
            raise ctx.error(f"No se pudo aceptar la solicitud de mensajes de @{usuario}")
        ctx.acepto_solicitud = True  # el ejecutor la apunta como acción (cuenta para el ritmo; auditoría 28 nov)
        log.info("Solicitud de mensajes de @%s aceptada para poder contestarle", usuario)
    ctx.revisar()
    return editor.count() > 0 and editor.first.is_visible()


def _chat_nuevo_con(ctx: Contexto, usuario: str, solo_mirar: bool = False) -> bool:
    """Cabecera vacía: es el chat correcto si estamos en Mensajes, la página aún trae el perfil de esa persona
    (se llegó pulsando «Mensaje» en su perfil) y el chat está vacío. Una conversación ya existente (de otra
    persona) tendría mensajes y nombre en la cabecera: entonces NO se escribe."""
    if "/messages" not in ctx.pagina.url:
        return False
    datos = pantalla_perfil.leer_datos(ctx.pagina.content())
    if not (datos and datos.existe and (datos.usuario or "").casefold() == usuario.casefold()):
        return False
    if not ctx.loc(sel("chat_mensaje")).count() or solo_mirar:
        return True
    # Ya hay mensajes y la cabecera sigue vacía (visto el 27 nov con @persona.dos: un «Hola» nuestro del día antes).
    # Se escribe solo si la conversación seleccionada en la lista es la de esa persona (su id va en data-conv-id).
    return _conversacion_abierta_es_de(ctx, datos.user_id)


def _conversacion_abierta_es_de(ctx: Contexto, user_id: str | None) -> bool:
    if not user_id:
        return False
    abierta = ctx.loc(sel("chat_conversacion_abierta"))
    if abierta.count() != 1:
        return False
    conv = abierta.first.get_attribute("data-conv-id") or ""
    return user_id in conv.split(":")


MAX_AVATARES = 60  # mensajes que se miran como mucho para saber de quién es el chat


def _avatares_son_de(ctx: Contexto, usuario: str) -> bool:
    """Auditoría 3 dic: cada mensaje del chat lleva el avatar de quien lo envió, con enlace a su perfil (`/@cuenta`).
    Es el chat de `usuario` si alguno de sus mensajes lleva SU avatar y ninguno el de una tercera cuenta (ni la
    nuestra ni la suya). Si solo hay mensajes nuestros, no se puede saber: False."""
    enlaces = ctx.loc(sel("chat_mensaje")).locator('a[href^="/@"]')
    suyo, propia = usuario.casefold(), (ctx.cuenta or "").casefold()
    visto_suyo = False
    for i in range(min(enlaces.count(), MAX_AVATARES)):
        href = (enlaces.nth(i).get_attribute("href") or "").split("?")[0]
        cuenta = href[2:].strip("/").casefold()
        if not cuenta:
            continue  # avatar sin cuenta (cabecera vacía de TikTok): no dice nada
        if cuenta == suyo:
            visto_suyo = True
        elif cuenta != propia:
            return False  # el avatar de otra persona: no es su chat
    return visto_suyo


def _abrir_desde_lista(ctx: Contexto, usuario: str, uid: str) -> bool:
    """Auditoría 3 dic: la conversación de la persona en la lista (su número interno en data-conv-id, «0:1:<id>:<id>»)
    se pulsa para que TikTok la abra marcada. True solo si después sale su @ en la cabecera o la conversación marcada
    es la suya. Pulsar una conversación no escribe nada."""
    item = ctx.pagina.locator(f'{sel("chat_conversacion").css}[data-conv-id$=":{uid}"], '
                              f'{sel("chat_conversacion").css}[data-conv-id*=":{uid}:"]')
    if item.count() != 1:
        return False
    try:
        item.first.click()
    except Exception as e:  # noqa: BLE001 — lista redibujada: no se puede confirmar así
        log.info("No se pudo pulsar la conversación de @%s en la lista: %s", usuario, e)
        return False
    ctx.revisar()
    cabecera, _vacia, llena = _cabeceras(ctx, usuario)
    if ctx.aparece(cabecera, 3_000):
        return True
    if llena.count():
        return False
    return _conversacion_abierta_es_de(ctx, uid)


def _propios(ctx: Contexto):
    return ctx.loc(sel("chat_mensaje_propio"), cuenta=ctx.cuenta)


def enviar(ctx: Contexto, usuario: str, texto: str, simulado: bool, solo_si_nuevo: bool = False,
           user_id: str | None = None) -> ResultadoEnvio:
    """`solo_si_nuevo` (D36): si en el chat ya hay un mensaje nuestro CON ENLACE (ya tiene la info), no se escribe
    nada → «ya_hablado». Un saludo nuestro sin enlace (p. ej. alguien del equipo escribió «hola» a mano) no cuenta:
    se le manda el enlace igual (visto en la prueba real del 26 nov)."""
    try:
        return _enviar(ctx, usuario, texto, simulado, solo_si_nuevo, user_id)
    except (ErrorPantalla, AvisoTikTok) as e:
        if not getattr(e, "tras_enviar", False):
            e.sin_enviar = True  # falló antes de pulsar enviar: seguro que no salió nada (se puede reintentar)
        raise
    except Exception as e:  # noqa: BLE001 — Playwright (clic tapado, tiempo agotado…) antes de pulsar enviar
        err = ErrorPantalla(f"Fallo antes de enviar a @{usuario}: {e}")
        err.sin_enviar = True
        raise err from e


def _enviar(ctx: Contexto, usuario: str, texto: str, simulado: bool, solo_si_nuevo: bool = False,
            user_id: str | None = None) -> ResultadoEnvio:
    if not abrir(ctx, usuario, user_id=user_id, aceptar=not simulado):
        return "cerrado"

    # 30 nov / 1 dic: antes de mirar nada, a que salga la lista de mensajes y un momento para que el chat se asiente
    # (con la cuenta de empresa termina de cargar tarde). Así lo que se cuenta aquí ya es el chat entero.
    ctx.aparece(ctx.loc(sel("chat_lista_mensajes")), ESPERA_LISTA_MS)
    ctx.pagina.wait_for_timeout(ASENTAR_ANTES_DE_ESCRIBIR_MS)
    propios = _propios(ctx)
    if solo_si_nuevo:
        ctx.aparece(ctx.loc(sel("chat_mensaje")), 3_000)  # la lista de mensajes puede tardar un poco en salir
        if propios.count() and _con_enlace(propios):
            log.info("Ya le mandamos un enlace a @%s: no se le manda otra vez", usuario)
            return "ya_hablado"
        if propios.count():
            log.info("Hay mensajes nuestros con @%s pero ninguno con enlace: se le manda el enlace", usuario)
    antes = propios.count()
    editor = ctx.loc(sel("chat_editor")).first
    try:
        _escribir(ctx, editor, texto, propios, antes)
    except SalioAMedias:
        # 1 dic: algo salió ya. Nunca se vuelve a escribir ni a reintentar: «dudoso» (el ejecutor no lo reenvía y le
        # contesta en público para que escriba; cuando escriba, recibe el enlace en esa conversación).
        log.warning("Mientras se escribía a @%s salió un trozo del mensaje: no se vuelve a escribir", usuario)
        return "dudoso"

    if simulado:  # modo de prueba: todo menos pulsar enviar
        vaciar(ctx, editor)
        ctx.revisar()
        return "enviado"

    boton = ctx.loc(sel("chat_boton_enviar"))
    oido = _OidoRechazo(ctx.pagina)
    try:
        with oido:
            try:
                if boton.count() and boton.first.is_visible():
                    boton.first.click()
                else:
                    ctx.pagina.keyboard.press("Enter")
            except Exception as e:  # noqa: BLE001 — pudo salir: no se puede asegurar que no se envió
                err = ErrorPantalla(f"Fallo al pulsar enviar a @{usuario}: {e}")
                err.tras_enviar = True
                raise err from e
            resultado = _verificar(ctx, usuario, texto, propios, antes)
            if resultado == "enviado":
                # El momento que se deja a TikTok para guardarlo, con la escucha abierta: su respuesta llega aquí.
                ctx.pagina.wait_for_timeout(ctx.asentar_ms)
        if oido.rechazado():
            log.warning("TikTok no dejó pasar el mensaje a @%s (código %s: «para proteger nuestra comunidad»)",
                        usuario, CODIGO_RECHAZO)
            return "bloqueado"
        if resultado != "enviado":
            return resultado
        resultado = _guardado(ctx, usuario, texto, user_id)
    except (ErrorPantalla, AvisoTikTok) as e:
        e.tras_enviar = True
        raise
    except Exception as e:  # noqa: BLE001 — ya se pulsó enviar: no se sabe si salió
        err = ErrorPantalla(f"Fallo al comprobar el envío a @{usuario}: {e}")
        err.tras_enviar = True
        raise err from e
    if resultado == "dudoso":
        # Salió en pantalla pero al reabrir el chat no se ve: TikTok no lo guardó (visto el 26 nov: lo rechaza con
        # «no se envió para proteger nuestra comunidad» a algunos desconocidos). Nunca se reenvía (D46); el
        # ejecutor le contesta en público para que escriba (D47).
        log.warning("El mensaje a @%s salió en pantalla pero TikTok no lo guardó: se le invitará en público a escribir",
                    usuario)
    return resultado


class SalioAMedias(Exception):
    """Mientras se tecleaba salió al chat un trozo del texto (1 dic). `_enviar` lo convierte en «dudoso»."""


def _texto_de(mensaje) -> str:
    caja = mensaje.locator(sel("chat_mensaje_texto").css)
    return normalizar(caja.first.inner_text()) if caja.count() else ""


def _ultimo_propio(propios) -> str:
    n = propios.count()
    return _texto_de(propios.nth(n - 1)) if n else ""


def _salio_un_trozo(propios, antes: int, ultimo_antes: str, texto: str, editor) -> bool:
    """¿Salió ya al chat un trozo de `texto`? Sí solo si hay más mensajes nuestros que antes de teclear Y en el cuadro ya
    no está el texto entero (lo que sale, se va del cuadro) Y el último mensaje nuestro es un trozo del texto Y no es el
    mismo que ya era el último antes. Un mensaje viejo que carga tarde no cuenta (auditoría 1 dic)."""
    if propios is None or propios.count() <= antes or escrito_bien(editor, texto):
        return False
    ultimo = _ultimo_propio(propios)
    return bool(ultimo) and ultimo != ultimo_antes and es_trozo_de(ultimo, texto)


def _escribir(ctx: Contexto, editor, texto: str, propios=None, antes: int = 0) -> None:
    """Escribe el texto en el chat y comprueba que quedó tal cual. 30 nov (primer día con el cliente, cuenta de
    empresa): el chat termina de cargar mientras se teclea y se pierden letras (la espera a que se asiente la hace
    `_enviar`, antes de contar los mensajes). Si no coincide, se borra y se teclea otra vez UNA vez. Si sigue sin
    coincidir, el error dice qué quedó escrito (para soporte).
    1 dic (mensajes repetidos del cliente): si mientras se tecleaba salió al chat un trozo del texto, se lanza
    `SalioAMedias`: no se vuelve a teclear NUNCA (a nadie le llega el mismo mensaje dos veces). Se mira antes que el
    vigía (un aviso de TikTok no puede taparlo) y antes de cada tecleo nuevo."""
    ultimo_antes = _ultimo_propio(propios) if propios is not None else ""

    def comprobar() -> None:
        if _salio_un_trozo(propios, antes, ultimo_antes, texto, editor):
            try:
                vaciar(ctx, editor)  # lo que quede en el cuadro no se manda
            except Exception as e:  # noqa: BLE001 — da igual: lo que importa es no volver a escribir
                log.warning("No se pudo vaciar el cuadro tras salir un trozo: %s", e)
            raise SalioAMedias()

    for intento in range(INTENTOS_ESCRIBIR):
        comprobar()
        if normalizar(editor.inner_text()):
            vaciar(ctx, editor)  # borrador de otra vez (o el intento anterior): fuera
        teclear(ctx, editor, texto)
        comprobar()
        ctx.revisar()
        if escrito_bien(editor, texto):
            return
        quedo = normalizar(editor.inner_text())
        log.warning("Intento %s: el texto del chat no coincide (quedó «%s»)", intento + 1, quedo[:80])
        vaciar(ctx, editor)
        ctx.pagina.wait_for_timeout(ASENTAR_ANTES_DE_ESCRIBIR_MS)
    raise ctx.error("El texto escrito en el chat no coincide con el que había que escribir "
                    f"(quedó «{_recorte(quedo)}» y tenía que ser «{_recorte(normalizar(texto))}»)")


def _recorte(t: str, n: int = 60) -> str:
    return t if len(t) <= n else t[:n] + "…"


def _guardado(ctx: Contexto, usuario: str, texto: str, user_id: str | None = None) -> ResultadoEnvio:
    """Casos reales del 25–26 nov: TikTok enseña el mensaje nada más enviarlo, pero a veces no lo guarda y
    no le llega a la persona. Para saberlo se le da un momento, se vuelve a abrir el chat desde cero y se
    busca el mensaje entre los nuestros (la espera la hace `_enviar`). «dudoso» = no se vio (no prueba que no
    llegara: el chat puede ir lento). Si se ve, se mira también si ahora tiene aviso rojo debajo (D65: a veces sale
    pasados unos segundos, ya fuera de `_verificar`)."""
    ctx.revisar()  # el momento para que TikTok lo guarde ya pasó en `_enviar` (escuchando su respuesta)
    # Recarga de verdad (por el enlace directo o por el perfil): lo que salga ahora viene de TikTok, no de la pantalla.
    if not ctx.empresa and not _atajo_usable(ctx, user_id):  # con cuenta de empresa, `abrir` ya recarga el chat
        ctx.ir(url_perfil(usuario))
    try:
        abrir(ctx, usuario, solo_mirar=True, user_id=user_id)
    except ErrorPantalla as e:
        if not ctx.empresa:
            raise
        # Cuenta de empresa (revisión 30 nov): sin perfil que lo confirme, la cabecera puede seguir en «@» tras enviar.
        # El mensaje ya salió de pantalla: «dudoso» (nunca se reenvía), no un error técnico (pausa de 30 min).
        log.warning("No se pudo confirmar el chat con @%s al comprobar el envío: %s", usuario, e.detalle)
        return "dudoso"
    propios = _propios(ctx)
    if not ctx.aparece(propios, ctx.verificar_ms):
        return "dudoso"
    for i in range(propios.count() - 1, -1, -1):
        mensaje = propios.nth(i)
        caja = mensaje.locator(sel("chat_mensaje_texto").css)
        if caja.count() and empieza_igual(caja.first.inner_text(), texto, PREFIJO_VERIFICAR):
            return _por_aviso(ctx, usuario, mensaje) or "enviado"
    return "dudoso"


def _verificar(ctx: Contexto, usuario: str, texto: str, propios, antes: int) -> ResultadoEnvio:

    nuevo = propios.nth(antes)
    if not ctx.aparece(nuevo, ctx.verificar_ms):
        ctx.revisar()  # si hay un aviso, que mande el aviso (el comentario queda en dm_enviando)
        log.warning("Enviado a @%s sin confirmación visible", usuario)
        return "dudoso"
    ctx.revisar()

    texto_visto = nuevo.locator(sel("chat_mensaje_texto").css).first.inner_text()
    if not empieza_igual(texto_visto, texto, PREFIJO_VERIFICAR):
        log.warning("El último mensaje propio a @%s no coincide con el enviado", usuario)
        return "dudoso"

    return _por_aviso(ctx, usuario, nuevo) or "enviado"


def _captura(ctx: Contexto, nombre: str) -> str | None:
    try:
        return str(ctx.nav.captura(nombre)[0])
    except Exception as e:  # noqa: BLE001 — sin captura también hay que seguir
        log.warning("No se pudo guardar la captura del aviso: %s", e)
        return None


def _por_aviso(ctx: Contexto, usuario: str, mensaje) -> ResultadoEnvio | None:
    """Qué significa el aviso rojo bajo NUESTRO mensaje (None = no hay aviso: le llegó)."""
    texto_aviso = _aviso_de(mensaje)
    if not texto_aviso:
        return None
    clase = clasificar_aviso(texto_aviso)
    if clase in ("demasiado_rapido", "restringido"):
        # Es un aviso sobre NUESTRA cuenta: sube como los avisos del vigía (auditoría 28 nov). Desde el 1 dic el núcleo
        # solo lo apunta y el bot sigue (decisión del usuario).
        raise AvisoTikTok(clase, f"Aviso de TikTok bajo el mensaje a @{usuario}: «{texto_aviso}»",
                          _captura(ctx, f"aviso-chat-{clase}"))
    if clase == "rechazado":
        log.warning("TikTok rechazó el mensaje a @%s: %s", usuario, texto_aviso)
        return "bloqueado"
    if clase == "desconocido":
        # D67: un aviso que el bot no conoce puede ser sobre NUESTRA cuenta: sube al PRIMERO, con captura. Desde el
        # 1 dic (decisión del usuario y del cliente) el núcleo lo apunta como evento y el bot sigue; ya no se para a
        # esperar a una persona.
        log.warning("Aviso desconocido bajo el mensaje a @%s: %s", usuario, texto_aviso)
        raise AvisoTikTok("aviso_chat", f"Aviso que el bot no conoce bajo el mensaje a @{usuario}: «{texto_aviso}»",
                          _captura(ctx, "aviso-chat-desconocido"))
    log.info("Mensaje a @%s no entregado: %s", usuario, texto_aviso)
    return "cerrado"


def _aviso_de(mensaje) -> str:
    """Texto del aviso rojo bajo un mensaje del chat ('' si no hay)."""
    aviso = mensaje.locator(sel("chat_aviso_mensaje").css)
    return normalizar(aviso.first.inner_text()) if aviso.count() else ""


def clasificar_aviso(texto: str) -> str:
    """demasiado_rapido | restringido | rechazado | cerrado | desconocido (ver AVISOS_CHAT en selectores.py)."""
    buscado = normalizar(texto).casefold().replace("’", "'")
    for clase, frases in AVISOS_CHAT.items():
        if any(frase in buscado for frase in frases):
            return clase
    return "desconocido"


def ya_enviado(ctx: Contexto, usuario: str, user_id: str | None = None) -> bool | None:
    """Tras un corte en `dm_enviando`: ¿hay ya un mensaje nuestro en el chat? None = no se puede comprobar
    (el ejecutor lo deja «dudoso»). False = el chat abrió y no hay ningún mensaje nuestro que llegara, también si
    está vacío (auditoría 29 nov #7: el ejecutor lo trata como «no llegó», sin reenviar)."""
    try:
        if not abrir(ctx, usuario, user_id=user_id):
            return None
    except AvisoTikTok:
        raise
    except Exception as e:  # noqa: BLE001
        log.warning("No se pudo abrir el chat con @%s para comprobar: %s", usuario, e)
        return None
    propios = _propios(ctx)
    if ctx.aparece(propios, ctx.verificar_ms):
        # Nuestro último mensaje con aviso rojo debajo (p. ej. el corte fue por ese aviso): no le llegó.
        if _aviso_de(propios.nth(propios.count() - 1)):
            return False
        # Auditoría 1 dic: un mensaje nuestro cualquiera (un trozo sin enlace, un «hola» del equipo) no prueba que le
        # llegara el privado. Solo cuenta si alguno lleva el enlace; si no, «no llegó» (nunca se reenvía a ciegas).
        return _con_enlace(propios)
    return False
