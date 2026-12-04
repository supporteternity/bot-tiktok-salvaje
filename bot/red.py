"""¿Hay internet? (D68, mejora 1 de ANALISIS-REPO). Sirve para no confundir «se cayó el wifi» con «TikTok cambió algo».

Solo se pregunta cuando algo ya falló: se intenta abrir una conexión (sin enviar nada) con dos direcciones públicas
muy estables y, si las dos fallan, con TikTok. Si alguna responde, hay internet y el fallo cuenta como un error normal.
Las dos primeras van en número (sin buscar el nombre); la de TikTok sí lo busca, con un límite de tiempo propio: así
la comprobación nunca se queda esperando al DNS cuando no hay red.
"""

from __future__ import annotations

import socket
import threading

# Cloudflare y Google (solo se abre la conexión; no se manda ningún dato). TikTok al final: si una red bloquea
# las dos primeras pero TikTok funciona, no se dice «sin internet» por error.
DESTINOS = (("1.1.1.1", 443), ("8.8.8.8", 53), ("www.tiktok.com", 443))
ESPERA_S = 3


def hay_internet(destinos=DESTINOS, espera_s: float = ESPERA_S, conectar=socket.create_connection) -> bool:
    for destino in destinos:
        try:
            if not _con_limite(lambda d=destino: conectar(d, timeout=espera_s).close(), espera_s * 2):
                continue  # buscar el nombre (DNS) no respeta `timeout`: sin red podía quedarse esperando mucho
            return True
        except OSError:
            continue
    return False


def _con_limite(hacer, segundos: float) -> bool:
    """Hace `hacer()` en un hilo aparte y espera como mucho `segundos`. True si terminó bien; sus errores se relanzan."""
    resultado: list = []

    def tarea() -> None:
        try:
            hacer()
            resultado.append(None)
        except BaseException as e:  # noqa: BLE001
            resultado.append(e)

    hilo = threading.Thread(target=tarea, name="comprobar-internet", daemon=True)
    hilo.start()
    hilo.join(segundos)
    if not resultado:
        return False  # sigue esperando al DNS: se da por fallida (el hilo termina solo, sin molestar)
    if isinstance(resultado[0], BaseException):
        raise resultado[0]
    return True


# Auditoría 3 dic (registro del cliente): fallos de Playwright que no son «TikTok cambió la página» sino una página que
# cambió o tardó en ese momento. Se reintentan solos en la vuelta o el turno siguiente; solo si se repiten muchas veces
# seguidas cuentan como error (ver bucle.py).
# - «Execution context was destroyed, most likely because of a navigation»: la página cambió mientras se la miraba.
# - «Element is not attached to the DOM»: la lista se redibujó y el elemento ya no está.
# - «Timeout NNNNms exceeded» al abrir una página (Page.goto / Page.reload): la red o TikTok iban lentos.
# - «net::ERR_…» (red cambiada, sin red, DNS): si de verdad no hay internet, lo trata antes `sin_internet` del freno.
# - «Target page, context or browser has been closed» NO: es que cerraron Chrome (lo trata el bucle aparte).
_TRANSITORIOS = (
    "execution context was destroyed",
    "because of a navigation",
    "element is not attached to the dom",
    "net::err_",
)
_TIEMPO_AGOTADO_AL_CARGAR = ("page.goto: timeout", "page.reload: timeout", "timeouterror: page.goto",
                             "timeouterror: page.reload")


def es_transitorio(error: BaseException | str | None) -> bool:
    """¿Es un fallo pasajero de la página (se reintenta sin contarlo como error)? Acepta la excepción o su texto."""
    texto = str(error or "").casefold()
    return any(t in texto for t in _TRANSITORIOS) or any(t in texto for t in _TIEMPO_AGOTADO_AL_CARGAR)
