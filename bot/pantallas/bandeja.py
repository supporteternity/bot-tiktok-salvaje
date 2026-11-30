"""Bandeja de mensajes y notificaciones de seguidores (PLAN-OFICIAL §17, P7 y P8). Solo lee, salvo aceptar una
solicitud de mensajes cuando se pide (y nunca en modo de prueba).

- `leer_lista`: conversaciones de /messages (y, si hay, las de «Solicitudes de mensajes»), sin abrirlas.
- `leer_chat`: abre una conversación, lee el @usuario de la cabecera y sus mensajes (nuestros o de la persona).
- `seguidores_nuevos`: panel de notificaciones → «Seguidores» → @usuarios de los avisos.

CONFIRMADO: lista, conversación, nombre, cabecera y mensajes (fixtures chat_*.html). POR CALIBRAR: la entrada de
solicitudes y la lista de notificaciones (ver selectores.py).
"""

from __future__ import annotations

import logging
import re
import time
from urllib.parse import urlparse

from bot.pantallas import ChatEnLista, ChatLeido, ErrorPantalla, MensajeChat
from bot.pantallas.comun import Contexto, normalizar
from bot.selectores import RE_BOTON_ACEPTAR, TEXTOS_SEGUIDOR_NUEVO, sel, url_mensajes

log = logging.getLogger("bot.pantallas.bandeja")

MAX_CHATS = 30  # solo los de arriba: la lista va del más reciente al más viejo
MAX_SEGUIDORES = 50
# D66 (TikTok real, 28 nov): la lista sale enseguida pero con barras grises y se rellena después. Cuánto se espera,
# como mucho, a que salga alguna conversación o la entrada «Solicitudes de mensajes» (una bandeja vacía no la tiene).
ESPERA_LISTA_MS = 10_000


def _ir_a_mensajes(ctx: Contexto) -> None:
    ctx.ir(url_mensajes(ctx.empresa))  # cuenta de empresa (30 nov): con la escena de empresa
    if not ctx.aparece(ctx.loc(sel("bandeja_lista")), ctx.carga_ms):
        ctx.revisar()
        raise ctx.error("No carga la lista de mensajes")
    # Hasta que salga lo de dentro (no basta con la caja de la lista: al principio solo trae barras grises).
    ctx.aparece(ctx.loc(sel("chat_conversacion")).or_(ctx.loc(sel("bandeja_solicitudes"))), ESPERA_LISTA_MS)
    ctx.revisar()


def _chats_visibles(ctx: Contexto, solicitud: bool) -> list[ChatEnLista]:
    chats = []
    items = ctx.loc(sel("chat_conversacion"))
    for i in range(min(items.count(), MAX_CHATS)):
        item = items.nth(i)
        conv_id = item.get_attribute("data-conv-id")
        if not conv_id:
            continue
        nombre = item.locator(sel("bandeja_chat_nombre").css)
        chats.append(ChatEnLista(conv_id=conv_id, nombre=normalizar(nombre.first.inner_text()) if nombre.count() else "",
                                 vista_previa=normalizar(item.inner_text()), solicitud=solicitud))
    return chats


def _abrir_solicitudes(ctx: Contexto, espera_ms: int = 0) -> bool:
    """Pulsa «Solicitudes de mensajes» y espera a que salgan. `espera_ms`: cuánto esperar a que aparezca la entrada
    (al abrir una solicitud que ya se vio en la lista, tiene que estar: se espera más)."""
    entrada = ctx.loc(sel("bandeja_solicitudes"))
    hay = ctx.aparece(entrada, espera_ms) if espera_ms else (entrada.count() > 0 and entrada.first.is_visible())
    if not hay:
        return False
    antes = _ids_visibles(ctx)
    entrada.first.click()
    ctx.revisar()
    ctx.pagina.wait_for_timeout(ctx.rng.uniform(800, 1500))
    # Auditoría 28 nov: esperar a que CAMBIE la lista (las conversaciones normales ya estaban a la vista: esperar a
    # «alguna conversación» volvía al instante y, con TikTok lento, se leía la lista vieja).
    # Con el reloj de verdad y su propio margen (como la carga de la lista): contando vueltas, con el equipo
    # cargado la espera real se quedaba corta.
    fin = time.monotonic() + ESPERA_LISTA_MS / 1000
    while _ids_visibles(ctx) == antes and time.monotonic() < fin:
        ctx.pagina.wait_for_timeout(250)
    return True


def _ids_visibles(ctx: Contexto) -> list[str]:
    items = ctx.loc(sel("chat_conversacion"))
    return [items.nth(i).get_attribute("data-conv-id") or "" for i in range(min(items.count(), MAX_CHATS))]


def leer_lista(ctx: Contexto) -> list[ChatEnLista]:
    _ir_a_mensajes(ctx)
    ctx.pagina.wait_for_timeout(ctx.rng.uniform(800, 1500))
    chats = _chats_visibles(ctx, solicitud=False)
    if _abrir_solicitudes(ctx):
        vistos = {c.conv_id for c in chats}
        chats += [c for c in _chats_visibles(ctx, solicitud=True) if c.conv_id not in vistos]
    return chats


def _mensajes(ctx: Contexto) -> tuple[MensajeChat, ...]:
    items = ctx.loc(sel("chat_mensaje"))
    propios = f'a[href="/@{ctx.cuenta}" i]'
    salida = []
    for i in range(items.count()):
        item = items.nth(i)
        texto = item.locator(sel("chat_mensaje_texto").css)
        salida.append(MensajeChat(propio=item.locator(propios).count() > 0,
                                  texto=normalizar(texto.first.inner_text()) if texto.count() else ""))
    return tuple(salida)


def aceptar_solicitud(ctx: Contexto) -> bool:
    """Pulsa «Aceptar» en el recuadro de la solicitud abierta y comprueba que se aceptó (el recuadro se va y sale el
    cuadro de texto). D66: antes se pulsaba el recuadro entero (en el centro, sobre el texto) y se daba por aceptada
    sin comprobarlo; TikTok real no la aceptaba. Si no está el botón «Aceptar» (texto exacto), no se pulsa nada."""
    botones = ctx.loc(sel("chat_solicitud_botones")).filter(has_text=re.compile(RE_BOTON_ACEPTAR, re.I))
    if botones.count() != 1:
        raise ctx.error("No se encontró el botón «Aceptar» de la solicitud de mensajes")
    botones.first.click()
    ctx.revisar()
    try:
        ctx.loc(sel("chat_solicitud")).first.wait_for(state="hidden", timeout=ctx.elemento_ms)
    except Exception:  # noqa: BLE001 — TimeoutError de Playwright
        log.warning("Se pulsó «Aceptar» pero la solicitud sigue sin aceptar")
        return False
    ctx.aparece(ctx.loc(sel("chat_editor")), ctx.elemento_ms)
    ctx.revisar()
    return True


def leer_chat(ctx: Contexto, chat: ChatEnLista, aceptar: bool) -> ChatLeido:
    _ir_a_mensajes(ctx)
    if chat.solicitud and not _abrir_solicitudes(ctx, ctx.elemento_ms):
        raise ctx.error("No se encontró «Solicitudes de mensajes» para abrir una solicitud")
    conv_id = chat.conv_id.replace("\\", "").replace('"', "")
    item = ctx.pagina.locator(f'{sel("chat_conversacion").css}[data-conv-id="{conv_id}"]')
    if not ctx.aparece(item):
        raise ctx.error(f"No aparece la conversación {chat.conv_id} en la lista")
    item.first.click()
    ctx.revisar()
    cabecera = ctx.loc(sel("chat_usuario"))
    if not ctx.aparece(ctx.loc(sel("chat_lista_mensajes")), ctx.carga_ms):
        ctx.revisar()
        raise ctx.error(f"No se abrió la conversación {chat.conv_id}")
    ctx.aparece(ctx.loc(sel("chat_mensaje")), 3_000)
    usuario = None
    if cabecera.count():
        m = re.match(r"^\s*@(\S+)\s*$", cabecera.first.inner_text() or "")
        usuario = m.group(1) if m else None

    aceptada = False
    recuadro = ctx.loc(sel("chat_solicitud"))
    if aceptar and recuadro.count() and recuadro.first.is_visible():
        try:
            aceptada = aceptar_solicitud(ctx)
        except ErrorPantalla as e:
            # Auditoría 28 nov: sin esto, una solicitud que no se puede aceptar cortaba la lectura de TODA la bandeja
            # en cada vuelta (y los chats de detrás no se leían nunca). Se leen sus mensajes igualmente.
            log.warning("No se pudo aceptar la solicitud de %s: %s", chat.conv_id, e.detalle)
    mensajes = _mensajes(ctx)
    ctx.revisar()
    return ChatLeido(usuario=usuario, mensajes=mensajes, aceptada=aceptada)


def seguidores_nuevos(ctx: Contexto) -> list[str]:
    # Solo /messages de verdad: /business-suite/messages (cuenta de empresa) también lleva «/messages» y allí no hay
    # barra de arriba (revisión 30 nov).
    if urlparse(ctx.pagina.url or "").path.rstrip("/") != "/messages":
        _ir_a_mensajes(ctx)  # cualquier página con la barra de arriba sirve; esta ya está mapeada
    abrir = ctx.loc(sel("notificaciones_abrir")).filter(visible=True)  # «Actividad» o la campana, la que se vea
    if not ctx.aparece(abrir):
        raise ctx.error("No aparece el botón de notificaciones («Actividad»)")
    abrir.first.click()
    ctx.revisar()
    pestana = ctx.loc(sel("notificaciones_seguidores")).filter(visible=True)
    if not ctx.aparece(pestana):
        raise ctx.error("No aparece la pestaña «Seguidores» de las notificaciones")
    pestana.first.click()
    ctx.revisar()
    ctx.pagina.wait_for_timeout(ctx.rng.uniform(1200, 2000))
    avisos = ctx.loc(sel("notificaciones_aviso")).filter(visible=True)
    leidos = []
    for i in range(min(avisos.count(), MAX_SEGUIDORES * 3)):
        aviso = avisos.nth(i)
        titulo, texto = aviso.locator(sel("notificaciones_aviso_usuario").css), aviso.locator(sel("notificaciones_aviso_texto").css)
        leidos.append((titulo.first.get_attribute("href") if titulo.count() else None,
                       texto.first.inner_text() if texto.count() else ""))
    ctx.pagina.keyboard.press("Escape")
    ctx.revisar()
    return usuarios_que_siguen(leidos, ctx.cuenta)


def usuarios_que_siguen(avisos: list[tuple[str | None, str]], cuenta: str) -> list[str]:
    """@usuarios de los avisos «empezó a seguirte» (enlace del título, texto del aviso), sin repetir ni la cuenta propia.
    Se mira el texto aunque se esté en la pestaña «Seguidores», por si la pestaña no se llegó a cambiar."""
    usuarios: list[str] = []
    for href, texto in avisos:
        m = re.match(r"^/@([^/?#]+)", href or "")
        if not m or not any(t in normalizar(texto).casefold() for t in TEXTOS_SEGUIDOR_NUEVO):
            continue
        if m.group(1).casefold() != cuenta.casefold() and m.group(1) not in usuarios:
            usuarios.append(m.group(1))
    return usuarios[:MAX_SEGUIDORES]
