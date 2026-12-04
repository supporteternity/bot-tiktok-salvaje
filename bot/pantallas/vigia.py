"""Vigía (PLAN-OFICIAL §9 P5/P6, tarea B2): tras CADA paso en el navegador se revisa la pantalla.
Si hay algo que no sea normal, se lanza AvisoTikTok y el núcleo decide qué hacer. Desde el 1 dic (decisión del
usuario y del cliente) un aviso de TikTok (demasiado_rapido, restringido, desconocido) ya no para el bot: se apunta
como evento y el bot sigue. Solo paran captcha, verificación, sesión cerrada y cuenta de empresa (TikTok tapa la
página y no se puede seguir). Aun así, cada aviso interrumpe lo que se estaba haciendo: por eso las frases y las
zonas de aviso tienen que ser estrictas (revisión 1 dic, falsos avisos).

Señales (de más a menos fiables):
- Sesión: el JSON que trae la propia página (`webapp.app-context.user`) dice qué cuenta está dentro.
  Sin `user`, con botón/ventana de inicio de sesión o en /login → sesion_cerrada. Otra cuenta → también para.
- Captcha: elementos con "captcha" en id/clase/data-e2e o iframes de verificación.
- Avisos (demasiado rápido, restringido, verificación): textos dentro de ZONAS DE AVISO (role alert/status/
  dialog, aria-live, clases toast/modal/notice…). Nunca en el resto de la página, donde están los
  comentarios de la gente («vas demasiado rápido» en un comentario no es un aviso), ni en scripts, ni en el
  contenido de la gente aunque esté dentro de una zona (comentarios, descripciones, mensajes, nombres, bios), ni en
  los tooltips (textos de ayuda al pasar el ratón: repiten el texto recortado de un comentario o de un título).
- Ventana modal (aria-modal / alertdialog) que no está en la lista de conocidas → desconocido.

Los textos de P5 están sacados de avisos conocidos de TikTok; se confirman con capturas reales
cuando aparezcan (cada aviso real se guarda con captura y HTML).
"""

from __future__ import annotations

import html as html_lib
import json
import logging
import re
from html.parser import HTMLParser
from urllib.parse import urlparse

from bot.pantallas import AvisoTikTok

log = logging.getLogger("bot.vigia")
from bot.selectores import AVISOS, DIALOGOS_CONOCIDOS, JSON_AMBITO, JSON_SESION, MARCAS_SIN_SESION, RUTA_CENTRO_EMPRESAS
from bot.selectores import RE_JSON_REHIDRATACION as _REHIDRATACION

_SCRIPT = re.compile(r"<(script|style|noscript|template)\b.*?</\1>", re.S | re.I)
_ETIQUETA = re.compile(r"<[^>]+>")


def _marcado(html: str) -> str:
    """HTML sin scripts ni estilos (solo lo que forma la página)."""
    return _SCRIPT.sub(" ", html)


def texto_visible(html: str) -> str:
    return re.sub(r"\s+", " ", html_lib.unescape(_ETIQUETA.sub(" ", _marcado(html)))).casefold()


_VACIAS = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source", "track", "wbr"}
# Revisión 1 dic: sin «tooltip». Un tooltip es el texto de ayuda que sale al pasar el ratón (en las capturas reales:
# «Publicar video», «Ver las ofertas de Black Friday») o el texto entero de un comentario o un título recortado de
# Studio, que es de la gente. Los avisos de TikTok salen en toasts y ventanas, no ahí.
_CLASES_AVISO = re.compile(r"toast|snackbar|notice|alert|modal|banner|popup", re.I)
# Freno falso del 30 nov (cliente 1, «demasiado rápido»): clases que llevan esas palabras pero NO son un aviso.
# «TUXTooltip-reference» y «Tooltip__root» envuelven el elemento normal sobre el que sale un tooltip (el menú, títulos
# y textos recortados de Studio…); «TUXAlertBadgeDot» es el punto rojo de «hay novedades». Leer lo de dentro como
# aviso hacía que el texto de cualquiera («hablas demasiado rápido») frenara el bot 24 h.
_CLASES_NO_AVISO = re.compile(r"reference|tooltip__root|badge", re.I)
# Contenido de la gente (comentarios, descripciones de vídeos, mensajes): nunca es un aviso, aunque TikTok lo meta
# dentro de una ventana o un tooltip. Revisión 1 dic: también nombres, bios y la vista previa de cada chat de la lista
# y de las notificaciones (`data-e2e`), y los comentarios de TikTok Studio, que no llevan `data-e2e` sino `data-tt`
# («components_CommentList_…», «components_MessageCell_…», «components_TUXTextWithMention_…»; studio_comentarios.html).
_CONTENIDO_DE_GENTE = re.compile(r"comment|desc|dm-new-message|chat-item|message-text|caption|user-bio|user-title|"
                                 r"user-subtitle|nickname|uniqueid|conversation-item|inbox-title|inbox-content", re.I)
_CONTENIDO_DE_GENTE_STUDIO = re.compile(r"^components_(?:CommentList|CommentCell|MessageCell|TUXTextWithMention)_")


def _clase_de_aviso(clases: str) -> bool:
    # Basta una clase de envoltorio («TUXTooltip-reference css-…--StyledTUXTooltip»): el elemento entero no es aviso.
    return bool(_CLASES_AVISO.search(clases)) and not _CLASES_NO_AVISO.search(clases)


def _es_contenido_de_gente(atributos: dict[str, str]) -> bool:
    return bool(_CONTENIDO_DE_GENTE.search(atributos.get("data-e2e") or "")
                or _CONTENIDO_DE_GENTE_STUDIO.search(atributos.get("data-tt") or ""))


def _es_zona_aviso(atributos: dict[str, str]) -> bool:
    if (atributos.get("aria-label") or "").casefold() in DIALOGOS_CONOCIDOS:
        return False  # el panel de notificaciones enseña comentarios de la gente: no es un aviso
    rol = (atributos.get("role") or "").lower()
    if rol == "log":
        return False  # lista de mensajes del chat (aria-live): son mensajes de la gente o nuestros, no avisos
    vivo = (atributos.get("aria-live") or "").lower() in ("polite", "assertive")  # «off» = no anuncia nada
    return (rol in ("alert", "alertdialog", "status", "dialog") or vivo
            or atributos.get("aria-modal") == "true" or _clase_de_aviso(atributos.get("class") or ""))


class _TextoDeAvisos(HTMLParser):
    """Junta el texto que está dentro de zonas de aviso (anidadas en cualquier nivel)."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.pila: list[tuple[bool, bool]] = []  # por cada etiqueta abierta: (¿abre zona de aviso?, ¿de la gente?)
        self.zonas = 0
        self.gente = 0
        self.ignorar = 0
        self.trozos: list[str] = []

    def handle_starttag(self, tag, attrs):
        if tag in _VACIAS:
            return
        if tag in ("script", "style", "noscript", "template"):
            self.ignorar += 1
        atributos = {k: v or "" for k, v in attrs}
        zona, gente = _es_zona_aviso(atributos), _es_contenido_de_gente(atributos)
        self.pila.append((zona, gente))
        self.zonas += zona
        self.gente += gente

    def handle_endtag(self, tag):
        if tag in _VACIAS or not self.pila:
            return
        if tag in ("script", "style", "noscript", "template"):
            self.ignorar = max(0, self.ignorar - 1)
        zona, gente = self.pila.pop()
        self.zonas -= zona
        self.gente -= gente

    def handle_data(self, data):
        if self.zonas > 0 and not self.ignorar and not self.gente:
            self.trozos.append(data)


def texto_de_avisos(html: str) -> str:
    lector = _TextoDeAvisos()
    lector.feed(html)
    return re.sub(r"\s+", " ", " ".join(lector.trozos)).casefold()


def usuario_en_sesion(html: str) -> str | None:
    """@usuario de la cuenta con la sesión iniciada, según el JSON de la página. None si no hay sesión
    (o si la página no trae ese JSON; ver `hay_dato_de_sesion`)."""
    m = _REHIDRATACION.search(html)
    if not m:
        return None
    try:
        app = json.loads(m.group(1))[JSON_AMBITO].get(JSON_SESION, {})
    except (ValueError, KeyError, AttributeError):
        return None
    user = app.get("user")
    return user.get("uniqueId") if isinstance(user, dict) else None


def uid_en_sesion(html: str) -> str | None:
    """Número interno de la cuenta con la sesión iniciada (`webapp.app-context.user.uid`). None si no se sabe."""
    m = _REHIDRATACION.search(html)
    if not m:
        return None
    try:
        user = json.loads(m.group(1))[JSON_AMBITO].get(JSON_SESION, {}).get("user")
    except (ValueError, KeyError, AttributeError):
        return None
    uid = str(user.get("uid") or "") if isinstance(user, dict) else ""
    return uid if uid.isdigit() else None


# Cookies con las que TikTok guarda la sesión iniciada en el navegador. Al cerrar la sesión, TikTok las borra.
COOKIES_SESION = ("sessionid", "sessionid_ss", "sid_tt")
SIN_CUENTA_EN_JSON = "La página no tiene ninguna cuenta con sesión iniciada"


def hay_cookie_de_sesion(pagina) -> bool:
    """¿Chrome sigue guardando la sesión de TikTok? False si no se puede saber (así manda lo que diga la página)."""
    try:
        cookies = pagina.context.cookies("https://www.tiktok.com")
    except Exception:  # noqa: BLE001 — navegador de prueba sin cookies, o la pestaña está cambiando
        return False
    try:
        return any(c.get("name") in COOKIES_SESION and c.get("value") for c in cookies)
    except (AttributeError, TypeError):
        return False


def analizar(html: str, url: str, cuenta: str = "", json_sin_cuenta_es_cerrada: bool = True) -> tuple[str, str] | None:
    """(clase, detalle) si algo no es normal; None si la pantalla es normal.
    `json_sin_cuenta_es_cerrada=False`: una página con el JSON pero sin cuenta no cuenta como sesión cerrada (ver
    `revisar`)."""
    if "/login" in url.split("?")[0]:
        return "sesion_cerrada", f"TikTok ha llevado al bot a la página de inicio de sesión ({url})"
    if urlparse(url).path.startswith(RUTA_CENTRO_EMPRESAS):
        # D65: cuenta de empresa. Aquí lo ven TODAS las pantallas (bandeja, autoprueba…), no solo el chat.
        return "cuenta_empresa", f"TikTok ha llevado al bot al Centro para empresas ({url})"

    marcado = _marcado(html)
    if any(m in marcado for m in MARCAS_SIN_SESION):
        return "sesion_cerrada", "La página muestra el botón o la ventana de «Iniciar sesión»"

    tiene_json = _REHIDRATACION.search(html) is not None
    usuario = usuario_en_sesion(html)
    if tiene_json and usuario is None and json_sin_cuenta_es_cerrada:
        return "sesion_cerrada", SIN_CUENTA_EN_JSON
    if usuario and cuenta and usuario.casefold() != cuenta.strip().lstrip("@").casefold():
        return "sesion_cerrada", f"Hay otra cuenta iniciada (@{usuario}) en lugar de @{cuenta}"

    if re.search(r'<[^>]+(?:id|class|data-e2e)="[^"]*captcha[^"]*"', marcado, re.I) or re.search(
        r'<iframe[^>]+src="[^"]*(?:captcha|verify)[^"]*"', marcado, re.I
    ):
        return "captcha", "TikTok muestra un captcha"

    avisos = texto_de_avisos(html)
    for clase, frases in AVISOS.items():
        for frase in frases:
            if frase in avisos:
                return clase, f"Aviso de TikTok: «{frase}»"

    for m in re.finditer(r'<[^>]+(?:aria-modal="true"|role="alertdialog")[^>]*>', marcado):
        etiqueta = m.group(0)
        if re.search(r'class="[^"]*--exiting', etiqueta):
            continue  # ventana en plena animación de cierre: ya se va (caso real del 25 nov)
        # Sin nombre en la propia ventana: el primer data-e2e de dentro (TikTok lo pone en el contenido).
        nombre = (re.search(r'aria-label="([^"]*)"', etiqueta) or re.search(r'data-e2e="([^"]*)"', etiqueta)
                  or re.search(r'data-e2e="([^"]*)"', marcado[m.end():m.end() + 1500]))
        nombre = nombre.group(1) if nombre else "sin nombre"
        if nombre.casefold() not in DIALOGOS_CONOCIDOS:
            return "desconocido", f"Ventana desconocida en pantalla: «{nombre}»"
    return None


def revisar(nav, cuenta: str) -> None:
    """Revisa la página actual del navegador del bot. Lanza AvisoTikTok (con captura) si algo no es normal; el núcleo
    decide si se para (captcha, verificación, sesión, cuenta de empresa) o solo se apunta (avisos: 1 dic)."""
    pagina = nav.pagina
    try:
        html = pagina.content()
    except Exception:  # noqa: BLE001 — «la página está navegando» justo tras un clic: se espera y se mira otra vez
        pagina.wait_for_timeout(1_500)
        html = pagina.content()
    resultado = analizar(html, pagina.url, cuenta)
    if resultado == ("sesion_cerrada", SIN_CUENTA_EN_JSON) and hay_cookie_de_sesion(pagina):
        # Auditoría 3 dic: dos «TikTok cerró la sesión» falsos en el registro del cliente (uno justo al volver internet);
        # con «Reanudar» el bot siguió sin volver a entrar. Una página que llega a medias (o una de error) trae el JSON
        # sin la cuenta y sin el botón de «Iniciar sesión». Si Chrome sigue guardando la sesión, no se para por eso:
        # se mira el resto (captcha, avisos) y lo que falte en la página fallará como un error normal (se reintenta).
        log.warning("La página no trae la cuenta, pero Chrome sigue con la sesión iniciada: no se para (%s)", pagina.url)
        resultado = analizar(html, pagina.url, cuenta, json_sin_cuenta_es_cerrada=False)
    if resultado is None:
        return
    clase, detalle = resultado
    try:
        png, _ = nav.captura(f"vigia-{clase}")
        captura = str(png)
    except Exception as e:  # noqa: BLE001 — sin captura el aviso se lanza igual: lo importante es que quede apuntado
        log.warning("No se pudo guardar la captura del aviso: %s", e)
        captura = None
    raise AvisoTikTok(clase, detalle, captura)
