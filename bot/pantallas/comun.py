"""Piezas comunes de las pantallas reales (Playwright): contexto, tecleo humano, escucha de JSON y errores."""

from __future__ import annotations

import logging
import random
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from playwright.sync_api import Locator, Page, Response
from playwright.sync_api import TimeoutError as PlaywrightTimeout

from bot.pantallas import ErrorPantalla
from bot.selectores import Selector

log = logging.getLogger("bot.pantallas")


@dataclass
class Contexto:
    """Lo que necesita cada pantalla. `revisar` = vigía (se llama tras CADA paso; lanza AvisoTikTok)."""

    nav: Any  # bot.navegador.Navegador (o uno de prueba con .pagina y .captura)
    cuenta: str  # cuenta propia, sin @
    revisar: Callable[[], None]
    tecleo_ms: tuple[int, int] = (60, 160)
    rng: random.Random = field(default_factory=random.Random)
    # Esperas máximas (ms). Son esperas POR CONDICIÓN: se sigue en cuanto aparece lo esperado.
    carga_ms: int = 20_000
    elemento_ms: int = 10_000
    verificar_ms: int = 15_000
    # Tras enviar, cuánto se deja a TikTok para guardar el mensaje antes de reabrir el chat y comprobarlo.
    asentar_ms: int = 5_000
    atajo: Any = None  # chat.Atajo: si el enlace directo al chat funciona (lo comparten todas las pantallas)
    acepto_solicitud: bool = False  # al ir a escribir, se aceptó una solicitud de mensajes (es otra acción)
    # Cuenta de empresa (30 nov): chats y bandeja con la escena de empresa; nunca el botón «Mensaje» del perfil.
    empresa: bool = False
    ids: dict = field(default_factory=dict)  # @usuario → número interno leído de su perfil (cuenta de empresa)

    @property
    def pagina(self) -> Page:
        return self.nav.pagina

    def loc(self, s: Selector, **valores: str) -> Locator:
        return self.pagina.locator(s.con(**valores) if valores else s.css)

    def ir(self, url: str) -> None:
        try:
            self.pagina.goto(url, wait_until="domcontentloaded", timeout=self.carga_ms)
        except PlaywrightTimeout:
            # 1 dic (auditoría): «Page.goto: Timeout 20000ms» en el registro del cliente. TikTok a veces tarda en
            # dar el «domcontentloaded» (scripts pesados) aunque la página ya está en la dirección pedida y pintando.
            # Si ya se llegó, se sigue: cada pantalla espera después a SU elemento (y falla con captura si no sale).
            # Si no se llegó, el error de siempre.
            if _sin_query(self.pagina.url) != _sin_query(url):
                raise
            log.warning("La página tardó más de %s ms en cargar; se sigue: %s", self.carga_ms, _sin_query(url))
        self.revisar()

    def error(self, detalle: str, clase: type[ErrorPantalla] = ErrorPantalla) -> ErrorPantalla:
        """ErrorPantalla (o `clase`) con captura (PNG + HTML) para revisar a distancia. Se usa con `raise ctx.error(...)`."""
        captura = None
        try:
            png, _ = self.nav.captura("error-" + detalle[:40])
            captura = str(png)
        except Exception as e:  # noqa: BLE001 — sin captura también hay que avisar
            log.warning("No se pudo guardar la captura: %s", e)
        return clase(detalle, captura)

    def aparece(self, loc: Locator, ms: int | None = None) -> bool:
        try:
            loc.first.wait_for(state="visible", timeout=self.elemento_ms if ms is None else ms)
            return True
        except Exception:  # noqa: BLE001 — TimeoutError de Playwright
            return False


def _sin_query(url: str) -> str:
    return (url or "").split("#")[0].split("?")[0].rstrip("/").casefold()


def normalizar(texto: str) -> str:
    return re.sub(r"\s+", " ", texto or "").strip()


def teclear(ctx: Contexto, campo: Locator, texto: str) -> None:
    """Escribe con el teclado (no con el portapapeles), carácter a carácter a ritmo humano.
    Nunca se pulsa Intro: los saltos de línea se escriben como un espacio (ver abajo)."""
    campo.click()
    pagina = ctx.pagina
    # 1 dic (cliente): en el chat de TikTok Mayús+Intro también ENVÍA. Con un texto de dos párrafos salía el primero
    # suelto (una vez por intento) y en el cuadro quedaba solo el enlace. Cada salto de línea (y los blancos que lo
    # rodean) se escribe como un espacio: el mensaje sale entero, en un solo bloque.
    texto = re.sub(r"[ \t]*[\r\n]+[ \t]*", " ", texto).strip()
    for caracter in texto:
        pagina.keyboard.type(caracter)
        pagina.wait_for_timeout(ctx.rng.uniform(*ctx.tecleo_ms))


def acercar(loc: Locator) -> None:
    """Lleva un elemento a la vista para que la lista cargue más. Es solo una ayuda (luego va la rueda del ratón): si
    la lista se redibujó y el elemento ya no está («not attached to the DOM», 1 dic), se sigue sin él."""
    try:
        loc.scroll_into_view_if_needed(timeout=3_000)
    except Exception as e:  # noqa: BLE001 — Playwright: elemento quitado o sin asentarse
        log.debug("No se pudo acercar el elemento: %s", e)


def vaciar(ctx: Contexto, campo: Locator) -> None:
    campo.click()
    ctx.pagina.keyboard.press("ControlOrMeta+a")
    ctx.pagina.keyboard.press("Backspace")


def escrito_bien(campo: Locator, texto: str) -> bool:
    return normalizar(campo.inner_text()) == normalizar(texto)


class Escucha:
    """Guarda las respuestas de la página cuya URL contiene alguno de los trozos (page.on("response")).
    El JSON se lee después, fuera del evento (Playwright no deja leer el cuerpo dentro del aviso)."""

    def __init__(self, pagina: Page, *trozos: str):
        self.pagina, self.trozos = pagina, trozos
        self.respuestas: list[Response] = []
        self._leidas = 0

    def _al_responder(self, respuesta: Response) -> None:
        if any(t in respuesta.url for t in self.trozos):
            self.respuestas.append(respuesta)

    def __enter__(self) -> Escucha:
        self.pagina.on("response", self._al_responder)
        return self

    def __exit__(self, *_exc) -> None:
        self.pagina.remove_listener("response", self._al_responder)

    def nuevos_json(self) -> list[dict]:
        """JSON de las respuestas que aún no se habían leído (las que no son JSON se ignoran)."""
        datos = []
        for respuesta in self.respuestas[self._leidas:]:
            try:
                cuerpo = respuesta.json()
                if isinstance(cuerpo, dict):
                    datos.append(cuerpo)
            except Exception:  # noqa: BLE001
                log.debug("Respuesta sin JSON: %s", respuesta.url)
        self._leidas = len(self.respuestas)
        return datos
