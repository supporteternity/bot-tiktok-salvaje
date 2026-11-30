"""Vigilante de cuelgues (D68, mejora 2 de ANALISIS-REPO; idea de taktik-bot: salir a la fuerza cuando ya no hay
nada que esperar, para que el sistema lo vuelva a arrancar).

Si el bot se cierra, el arranque automático ya lo vuelve a abrir (launchd en Mac, Programador de tareas en Windows).
Lo que no cubría nadie: que se quede **colgado** (abierto pero sin avanzar, p. ej. una espera de Chrome que no
termina nunca). Antes solo llegaba el correo «no responde» a los 15 min y alguien tenía que reiniciar la computadora.

Cómo funciona:
- El bot da un «toque» (`latido()`) en cada vuelta del bucle, mientras duerme entre vueltas y en cada paso dentro de
  TikTok (cada vez que el vigía revisa la página). Una lectura larga pero viva no para de dar toques.
- Un hilo aparte mira cada 30 s. Si pasan `LIMITE` (10 min) sin ningún toque, el bot está colgado: apunta en la base
  dónde estaba atascado (para soporte), cierra su Chrome y sale. El sistema lo vuelve a abrir en un minuto.
- No duplica mensajes: un privado cortado a medias se queda en `dm_enviando` y al volver se comprueba en el chat
  sin reenviar (como tras cualquier corte).
- Si pasa 3 veces en 24 h, el panel avisa a soporte por correo (alertas.revisar_cuelgues).
"""

from __future__ import annotations

import logging
import os
import signal
import sqlite3
import subprocess
import sys
import threading
import time
import traceback
from collections.abc import Callable
from datetime import UTC, datetime

from bot.procesos import sin_ventana

log = logging.getLogger("bot.vigilante")

LIMITE = 10 * 60  # segundos sin ningún toque = colgado (la acción real más larga medida: ~100 s, 29 nov)
CADA = 30  # cada cuánto mira el hilo
CODIGO_SALIDA = 3  # «reiniciado por cuelgue» (2 = Chrome cerrado, 1 = error al abrir)
ESPERA_CIERRE_S = 10  # lo que se deja a Chrome para cerrarse bien (guarda las cookies) antes de forzarlo


class Vigilante:
    def __init__(self, limite: float = LIMITE, reloj: Callable[[], float] = time.monotonic):
        self.limite, self.reloj = limite, reloj
        self._ultimo = reloj()
        self._hilo: threading.Thread | None = None

    def latido(self) -> None:
        self._ultimo = self.reloj()

    def sin_toques(self) -> float:
        """Segundos desde el último toque."""
        return self.reloj() - self._ultimo

    def colgado(self) -> bool:
        return self.sin_toques() > self.limite

    def empezar(self, al_colgarse: Callable[[str], None], cada: float = CADA, dormir=time.sleep) -> None:
        """Arranca el hilo vigilante (una sola vez). `al_colgarse(pila)` recibe dónde estaba atascado el bot."""
        if self._hilo is not None:
            return
        self.latido()
        hilo_principal = threading.main_thread()

        def vigilar() -> None:
            while True:
                antes = self.reloj()
                dormir(cada)
                if self.reloj() - antes > self.limite:
                    # Una espera de 30 s que duró más de 10 min = la computadora estuvo dormida (en Windows ese tiempo
                    # cuenta; en Mac no). No es un cuelgue: el bot también estaba dormido. Se empieza a contar de nuevo.
                    self.latido()
                    continue
                if self.colgado():
                    al_colgarse(pila_de(hilo_principal))
                    return

        self._hilo = threading.Thread(target=vigilar, name="vigilante-cuelgues", daemon=True)
        self._hilo.start()


VIGILANTE = Vigilante()  # el que usan el bucle y las pantallas (sin arrancar no hace nada: solo apunta la hora)


def latido() -> None:
    VIGILANTE.latido()


def pila_de(hilo: threading.Thread) -> str:
    """Dónde está ahora mismo ese hilo (las últimas líneas de su pila): lo que soporte necesita para arreglarlo."""
    marco = sys._current_frames().get(hilo.ident) if hilo.ident is not None else None
    if marco is None:
        return "(no se pudo leer dónde estaba)"
    return "".join(traceback.format_stack(marco)[-12:])


# ---------------------------------------------------------------- salir a la fuerza (bot de verdad)


def apuntar_cuelgue(ruta_db, minutos: float, pila: str, ahora: datetime | None = None) -> None:
    """Evento `reinicio_cuelgue` con la pila, desde una conexión nueva (la del bot puede estar a medias)."""
    from bot.ritmo import iso

    detalle = f"sin avanzar {minutos:.0f} min; estaba en:\n{pila}"[:4000]
    try:
        conn = sqlite3.connect(ruta_db, timeout=10)
        try:
            with conn:
                conn.execute("INSERT INTO eventos (tipo, detalle, creado_en) VALUES ('reinicio_cuelgue', ?, ?)",
                             (detalle, iso(ahora or datetime.now(UTC))))
        finally:
            conn.close()
    except sqlite3.Error as e:  # sin apuntarlo también hay que reiniciar
        log.error("No se pudo apuntar el cuelgue en la base: %s", e)


def _descendientes(pid: int) -> list[int]:
    """Procesos hijos, nietos… de `pid` (Mac/Linux, con pgrep). Así se cierra SOLO el Chrome del bot."""
    todos, pendientes = [], [pid]
    while pendientes:
        r = subprocess.run(["pgrep", "-P", str(pendientes.pop())], capture_output=True, text=True)
        hijos = [int(x) for x in r.stdout.split() if x.isdigit()]
        todos += hijos
        pendientes += hijos
    return todos


def _vivo(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def cerrar_procesos_del_bot(espera_s: float = ESPERA_CIERRE_S) -> None:
    """Cierra el Chrome del bot (y el resto de sus procesos hijos) para que el reinicio no lo encuentre ocupado.
    Nunca toca el Chrome personal del cliente: solo procesos que cuelgan de este."""
    if sys.platform == "win32":
        # /T = el árbol entero de este proceso (Chrome del bot incluido, y este mismo). Sin /F primero: cierre normal.
        subprocess.run(["taskkill", "/T", "/PID", str(os.getpid())], capture_output=True, **sin_ventana())
        time.sleep(espera_s)
        subprocess.run(["taskkill", "/T", "/F", "/PID", str(os.getpid())], capture_output=True, **sin_ventana())
        return
    hijos = _descendientes(os.getpid())
    for pid in hijos:
        try:
            os.kill(pid, signal.SIGTERM)  # cierre normal: Chrome guarda las cookies (la sesión de TikTok)
        except OSError:
            pass
    limite = time.monotonic() + espera_s
    while time.monotonic() < limite and any(_vivo(p) for p in hijos):
        time.sleep(0.5)
    for pid in hijos:
        if _vivo(pid):
            try:
                os.kill(pid, signal.SIGKILL)
            except OSError:
                pass


def reiniciar_por_cuelgue(ruta_db) -> Callable[[str], None]:
    """Lo que hace el bot de verdad al colgarse: apuntar, cerrar su Chrome y salir (el servicio lo reabre)."""

    def al_colgarse(pila: str) -> None:
        minutos = VIGILANTE.sin_toques() / 60
        log.error("El bot lleva %.0f min sin avanzar: se reinicia solo. Estaba en:\n%s", minutos, pila)
        apuntar_cuelgue(ruta_db, minutos, pila)
        # El registro se deja escrito ANTES de cerrar: en Windows, taskkill /T cierra también este proceso.
        logging.shutdown()
        try:
            cerrar_procesos_del_bot()
        except Exception:  # noqa: BLE001 — salir es lo importante
            pass
        os._exit(CODIGO_SALIDA)

    return al_colgarse
