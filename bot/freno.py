"""Freno (PLAN-OFICIAL §7.3). Nunca resuelve nada solo; desde el 1 dic, el bot solo se para si de verdad no puede seguir.

| Situación                                        | Qué hace                                          |
|--------------------------------------------------|---------------------------------------------------|
| Aviso (demasiado rápido, restringido), ventana   | 1 dic: sigue trabajando; queda en el registro y   |
| o aviso que el bot no conoce, aviso bajo un chat | sale un correo informativo (como mucho 1 cada 6 h)|
| Cuenta de empresa sin acceso a los mensajes      | 1 dic: igual, con su propio correo (1 cada 6 h)   |
| Captcha o verificación                           | parado_revision inmediato                         |
| Sesión cerrada                                   | sesion_cerrada                                    |
| Errores técnicos (5 o más seguidos)              | 1 dic: sigue; correo informativo (1 cada 6 h)     |
| Error y no hay internet (D68)                    | sin_internet: no cuenta como error; sigue solo    |

1 dic (decisión del usuario, aceptada por el cliente): el bot funciona 24/7 y NUNCA se para solo salvo por lo que
necesita a una persona o a la red: captcha o verificación (parado_revision), sesión cerrada (sesion_cerrada) y sin
internet (sin_internet, sigue solo al volver). Antes un aviso de ritmo lo frenaba 24/48 h y bajaba el nivel, 3 avisos
en 7 días lo paraban, una ventana o un aviso desconocidos lo paraban al primero, la cuenta de empresa lo dejaba en
revisión y 5 errores seguidos lo pausaban 30 min. Nada de eso existe ya: el modo `frenado` no lo pone nadie (se
conserva por compatibilidad con bases de una versión anterior; `quitar_frenos_viejos` lo quita al arrancar).
Para no martillar una página rota, cada acción fallida espera su reintento (ejecutor) y cada lectura fallida su turno
normal del ritmo (bucle).

"Esperar" = ninguna acción ni lectura en TikTok (lo hace cumplir el bucle).
Cada caso devuelve una `Alerta` para el email (la envía alertas.py, tarea F2).
"""

from __future__ import annotations

import logging
import re
import sqlite3
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta

from bot import config, ritmo
from bot import redaccion as r
from bot.ritmo import _fecha, iso

log = logging.getLogger("bot.freno")

# 1 dic: avisos con los que el bot sigue trabajando (cualquier clase que no sea de las que paran cuenta como estas,
# también `cuenta_empresa`).
AVISOS_QUE_NO_FRENAN = ("demasiado_rapido", "restringido", "desconocido", "aviso_chat", "cuenta_empresa")
AVISOS_DE_PERSONA = ("captcha", "verificacion")
# 1 dic: las únicas clases de aviso que paran al bot (necesitan a una persona).
AVISOS_QUE_PARAN = (*AVISOS_DE_PERSONA, "sesion_cerrada")
# 1 dic: con estos errores seguidos sale un correo informativo; el bot no se pausa (antes, pausa de 30 min).
ERRORES_SEGUIDOS = 5
# 1 dic: el correo informativo de un aviso de TikTok, de la cuenta de empresa o de errores seguidos sale como mucho
# una vez en este tiempo, cada uno con su contador (no llenar la bandeja).
CORREO_AVISO_CADA = timedelta(hours=6)
# D68: sin internet, se vuelve a mirar cada minuto; si el corte duró al menos esto, al volver se avisa por correo.
ESPERA_RED = timedelta(minutes=1)
AVISAR_CORTE_DESDE = timedelta(minutes=30)
MENSAJE_SIN_INTERNET = "Sin internet: sigue solo cuando vuelva la conexión"
# Modos en que el bot no toca TikTok hasta que pase algo (una persona, internet). «Apagar» y «Encender» no los borran:
# si no, apagar y encender saltaría un captcha sin resolver (revisión 29 nov). 1 dic: «frenado» ya no lo pone nadie;
# sigue en la lista solo por una base de una versión anterior (al arrancar, `quitar_frenos_viejos` lo quita).
MODOS_PARADO = ("frenado", "parado_revision", "sesion_cerrada", "sin_internet")
# 1 dic: mensajes de las paradas que ponía una versión anterior y que ya no existen (las quita `quitar_frenos_viejos`).
PARADAS_VIEJAS = (r"avisos de TikTok en 7 días", r"ventana que el bot no conoce", r"aviso que el bot no conoce",
                  r"errores técnicos repetidos", r"errores seguidos", r"cuenta de empresa", r"Centro para empresas")


@dataclass(frozen=True)
class Alerta:
    tipo: str  # necesita_persona | aviso (1 dic: solo informativo) | frenado (solo «estuvo X sin internet»)
    asunto: str
    cuerpo: str
    captura: str | None = None


@dataclass(frozen=True)
class Resultado:
    modo: str  # activo | parado_revision | sesion_cerrada | sin_internet (1 dic: nada devuelve ya «frenado»)
    hasta: datetime | None = None
    alerta: Alerta | None = None


PASOS_REVISION = (
    "Qué tienes que hacer:\n"
    "1. Ve a la computadora donde corre el bot y abre la ventana de Chrome del bot "
    "(está minimizada, en el Dock o en la barra de tareas).\n"
    "2. Resuelve tú lo que pide TikTok.\n"
    "3. Abre «Panel del bot» y pulsa «Reanudar»."
)
PASOS_SESION = (
    "Qué tienes que hacer:\n"
    "1. En la computadora del bot, abre «Iniciar sesión del bot» (está en el Escritorio).\n"
    "2. Entra a TikTok una sola vez, con el código QR desde la app del celular. "
    "Si TikTok dice que hay demasiados intentos, espera unas horas y no insistas.\n"
    "3. Cierra esa ventana, abre «Panel del bot» y pulsa «Reanudar»."
)


def _con_captura(captura: str | None) -> str:
    return "\n\nVa adjunta una captura de lo que se veía en la pantalla." if captura else ""


class Freno:
    def __init__(self, conn: sqlite3.Connection, hay_internet: Callable[[], bool] | None = None):
        self.conn = conn
        # D68: cómo saber si hay internet (bot.red.hay_internet en el bot de verdad). None = no se mira (pruebas y
        # panel): todo error cuenta como antes.
        self.hay_internet = hay_internet
        self.errores_seguidos = 0
        # ¿Alguno de los errores seguidos fue al actuar (privado, respuesta)? Entonces una lectura buena no basta
        # para darlos por arreglados: solo un envío bueno (27 nov).
        self.error_al_actuar = False

    # ------------------------------------------------------------ guardar

    def _evento(self, tipo: str, detalle: str, captura: str | None, ahora: datetime) -> None:
        self.conn.execute(
            "INSERT INTO eventos (tipo, detalle, captura, creado_en) VALUES (?, ?, ?, ?)",
            (tipo, detalle, captura, iso(ahora)),
        )

    def _poner_modo(self, modo: str, hasta: datetime | None, mensaje: str) -> None:
        self.conn.execute(
            "UPDATE estado_bot SET modo = ?, frenado_hasta = ?, mensaje = ? WHERE id = 1",
            (modo, iso(hasta) if hasta else None, mensaje),
        )

    def _contar(self, tipo: str, desde: datetime) -> int:
        return self.conn.execute(
            "SELECT COUNT(*) FROM eventos WHERE tipo = ? AND creado_en > ?", (tipo, iso(desde))
        ).fetchone()[0]

    # ------------------------------------------------------------ casos

    def aviso(self, clase: str, detalle: str, captura: str | None, ahora: datetime) -> Resultado:
        """`clase`: demasiado_rapido | restringido | desconocido | aviso_chat | captcha | verificacion | sesion_cerrada |
        cuenta_empresa. Solo paran captcha, verificación y sesión cerrada (1 dic): cualquier otra devuelve `activo`."""
        with self.conn:
            if clase == "sesion_cerrada":
                self._evento("sesion_cerrada", detalle, captura, ahora)
                self._poner_modo("sesion_cerrada", None, "Sesión de TikTok cerrada: hay que iniciarla a mano")
                return Resultado("sesion_cerrada", None, Alerta(
                    "necesita_persona", r.asunto(r.TE_NECESITA, "Te necesita: vuelve a iniciar sesión en TikTok"),
                    "TikTok cerró la sesión del bot y el bot se paró. No hará nada hasta que vuelvas a entrar.\n\n"
                    f"{PASOS_SESION}{_con_captura(captura)}{r.tecnico(detalle)}", captura))

            if clase in AVISOS_DE_PERSONA:
                self._evento("captcha", f"{clase}: {detalle}", captura, ahora)
                self._poner_modo("parado_revision", None, f"Parado: TikTok pide {clase}")
                return Resultado("parado_revision", None, Alerta(
                    "necesita_persona",
                    r.asunto(r.TE_NECESITA, "Te necesita: TikTok pide " + ("un captcha" if clase == "captcha" else "verificar la cuenta")),
                    f"TikTok pidió {r.aviso(clase)} y el bot se paró. No lo resuelve solo: lo tiene que hacer una persona.\n\n"
                    f"{PASOS_REVISION}{_con_captura(captura)}{r.tecnico(detalle)}", captura))

            if clase == "cuenta_empresa":
                # 1 dic (decisión del usuario): ya no para. Ni con la vía de empresa (30 nov) dejó TikTok abrir el chat:
                # queda en el registro con su captura (para soporte) y el ejecutor lo trata como un privado que no se
                # pudo enviar (a esa persona se le responde en público). Correo como mucho una vez cada 6 h, con su
                # propio contador: un aviso de ritmo no lo tapa.
                reciente = self._contar("cuenta_empresa", ahora - CORREO_AVISO_CADA) > 0
                self._evento("cuenta_empresa", detalle, captura, ahora)
            else:
                # 1 dic (decisión del usuario): demasiado rápido, restringido, ventana o aviso desconocidos y aviso bajo
                # un chat ya no frenan. No cambia el modo, no baja el nivel ni cuenta para nada: queda en el registro
                # (con su captura, para que soporte lo vea) y se avisa por correo, como mucho una vez cada 6 h.
                reciente = self._contar("aviso_tiktok", ahora - CORREO_AVISO_CADA) > 0
                self._evento("aviso_tiktok", f"{clase}: {detalle}", captura, ahora)
        if reciente:
            return Resultado("activo")
        if clase == "cuenta_empresa":
            return Resultado("activo", None, Alerta(
                "aviso", r.asunto(r.REVISAR, "TikTok no dejó escribir un privado con la cuenta de empresa: el bot sigue"),
                "La cuenta es de empresa y el bot abre los mensajes privados por la vía para cuentas de empresa. Esta vez "
                "TikTok no lo dejó: llevó al bot al «Centro para empresas», donde el bot no escribe. El bot no escribió "
                "nada a ciegas: a esa persona le responde en público y sigue trabajando con normalidad.\n\n"
                "Qué tienes que hacer: reenvía este correo a soporte (lleva la captura que necesitan). Si vuelve a pasar "
                "en las próximas 6 horas, no te llegará otro correo: lo verás en el registro del panel."
                f"{_con_captura(captura)}{r.tecnico(detalle)}", captura))
        return Resultado("activo", None, Alerta(
            "aviso", r.asunto(r.SOLO_AVISO, "TikTok mostró un aviso: el bot sigue trabajando"),
            f"TikTok mostró {r.aviso(clase)}. El bot lo deja apuntado en el registro y sigue trabajando a su ritmo "
            "normal: lo que estaba haciendo en ese momento lo vuelve a intentar más tarde.\n\n"
            "No tienes que hacer nada. Si vuelve a pasar en las próximas 6 horas, no te llegará otro correo: lo verás "
            f"en el registro del panel.{_con_captura(captura)}{r.tecnico(detalle)}",
            captura))

    def error_tecnico(self, detalle: str, captura: str | None, ahora: datetime,
                      al_actuar: bool = True) -> Resultado | None:
        """Un error que no es de TikTok (selector, red...). Nunca para al bot (1 dic): devuelve None o, con
        `ERRORES_SEGUIDOS` o más seguidos, un `Resultado` activo con un correo informativo (como mucho uno cada 6 h).
        `al_actuar=False`: fallo al leer o al cargar una página fuera de un envío (p. ej. la red tardó más de 20 s).
        D68: si en ese momento no hay internet, no cuenta (ver `sin_internet`)."""
        if self.sin_internet(detalle, ahora):
            return None
        self.errores_seguidos += 1
        self.error_al_actuar |= al_actuar
        with self.conn:
            self._evento("error", detalle, captura, ahora)
        if self.errores_seguidos < ERRORES_SEGUIDOS:
            return None
        # 1 dic (decisión del usuario): ya no hay pausa de 30 min. El bot sigue: cada acción fallida espera su
        # reintento (ejecutor) y cada lectura fallida su turno del ritmo (bucle), así que no martillea una página rota.
        # Solo se avisa, como mucho una vez cada 6 h (evento `errores_seguidos`, que el panel enseña en el registro).
        if self._contar("errores_seguidos", ahora - CORREO_AVISO_CADA) > 0:
            return None
        with self.conn:
            self._evento("errores_seguidos", f"{self.errores_seguidos} errores seguidos; último: {detalle}"[:1000],
                         captura, ahora)
        return Resultado("activo", None, Alerta(
            "aviso", r.asunto(r.SOLO_AVISO, "El bot está teniendo errores: sigue intentándolo"),
            f"El bot falló {self.errores_seguidos} veces seguidas. No se para: lo que falló lo vuelve a intentar más "
            "tarde y sigue con lo demás a su ritmo normal.\n\n"
            "No tienes que hacer nada. Si vuelve a pasar en las próximas 6 horas, no te llegará otro correo: lo verás "
            "en el registro del panel. Si te llegan correos como este varios días seguidos, avisa a soporte."
            f"{_con_captura(captura)}{r.tecnico(detalle)}", captura))

    def sin_internet(self, detalle: str, ahora: datetime) -> bool:
        """D68 (idea de taktik-bot: «red perdida» es un motivo propio, no un fallo de la página). Tras un fallo, ¿es
        porque no hay internet? Entonces no cuenta como error técnico (antes, un corte de 2 h acababa en «parado,
        avisa a soporte»): el bot pasa a `sin_internet`, no toca TikTok, mira cada minuto y sigue solo al volver.
        Sin correo al empezar (sin internet no saldría): se avisa al volver si duró `AVISAR_CORTE_DESDE` o más."""
        if self.hay_internet is None or self.hay_internet():
            return False
        actual = self.conn.execute("SELECT modo FROM estado_bot WHERE id = 1").fetchone()[0]
        if actual in ("frenado", "parado_revision", "sesion_cerrada"):
            return True  # no cuenta, pero un freno o una parada para una persona mandan más que el corte de red
        with self.conn:
            if actual != "sin_internet":
                self._evento("sin_internet", detalle[:500], None, ahora)
            self._poner_modo("sin_internet", ahora + ESPERA_RED, MENSAJE_SIN_INTERNET)
        return True

    def _vuelve_internet(self, ahora: datetime) -> Resultado:
        inicio = self.conn.execute("SELECT MAX(creado_en) FROM eventos WHERE tipo = 'sin_internet'").fetchone()[0]
        desde = _fecha(inicio) if inicio else ahora
        segundos = max(0.0, (ahora - desde).total_seconds())
        with self.conn:
            self._evento("internet_vuelve", f"sin internet {r.duracion(segundos)}", None, ahora)
            self._poner_modo("activo", None, "Activo")
        self.errores_seguidos, self.error_al_actuar = 0, False
        if ahora - desde < AVISAR_CORTE_DESDE:
            return Resultado("activo")
        return Resultado("activo", None, Alerta(
            "frenado", r.asunto(r.SOLO_AVISO, f"Estuvo {r.duracion(segundos)} sin internet: ya sigue solo"),
            f"La computadora del bot se quedó sin internet desde las {r.hora(desde)} hasta las {r.hora(ahora)} (Utah). "
            "Mientras tanto el bot no hizo nada en TikTok: los comentarios esperaron en la cola y ahora los atiende.\n\n"
            "No tienes que hacer nada. Si pasa a menudo, revisa el wifi de la computadora y que no se duerma."))

    def accion_ok(self) -> None:
        self.errores_seguidos, self.error_al_actuar = 0, False

    def lectura_ok(self) -> None:
        """Una lectura de TikTok salió bien: los cortes de red sueltos de antes ya no cuentan como «seguidos»
        (visto el 26–27 nov: páginas que tardan más de 20 s de vez en cuando). Si alguno de esos errores fue al
        enviar un privado o una respuesta, siguen contando: leer bien no arregla un envío que falla."""
        if not self.error_al_actuar:
            self.errores_seguidos = 0

    # ------------------------------------------------------------ estado

    def estado(self, ahora: datetime) -> Resultado:
        """Modo actual. Si la espera de un freno ya pasó, vuelve a `activo` (y lo apunta). 1 dic: `frenado` solo puede
        venir de una versión anterior (y `quitar_frenos_viejos` lo quita al arrancar); se deja por si acaso."""
        e = self.conn.execute("SELECT modo, frenado_hasta FROM estado_bot WHERE id = 1").fetchone()
        if e["modo"] == "frenado" and e["frenado_hasta"] and ahora >= _fecha(e["frenado_hasta"]):
            with self.conn:
                self._evento("reanudar", "fin de la espera del freno", None, ahora)
                self._poner_modo("activo", None, "Activo")
            return Resultado("activo")
        if e["modo"] == "sin_internet" and (not e["frenado_hasta"] or ahora >= _fecha(e["frenado_hasta"])):
            if self.hay_internet is not None and not self.hay_internet():
                hasta = ahora + ESPERA_RED
                with self.conn:
                    self._poner_modo("sin_internet", hasta, MENSAJE_SIN_INTERNET)
                return Resultado("sin_internet", hasta)
            return self._vuelve_internet(ahora)
        hasta = _fecha(e["frenado_hasta"]) if e["frenado_hasta"] else None
        return Resultado(e["modo"], hasta)

    def quitar_falsa_alarma(self, ahora: datetime) -> bool:
        """Soporte (con su clave, desde el panel) vio que el último freno fue una falsa alarma: TikTok no avisó
        de nada. Deshace ese freno: vuelve a trabajar, al nivel de antes, y el aviso deja de contar para
        «3 avisos en 7 días». Solo vale con el bot en `frenado` (un captcha o una revisión no se quitan así).
        1 dic: un aviso ya no frena, así que esto solo sirve para un freno que dejó una versión anterior (el panel aún
        lo importa); al arrancar, `quitar_frenos_viejos` ya los quita solo."""
        if self.conn.execute("SELECT modo FROM estado_bot WHERE id = 1").fetchone()[0] != "frenado":
            return False
        origen = self.conn.execute("SELECT tipo FROM eventos WHERE tipo IN ('freno', 'pausa_errores') "
                                   "ORDER BY id DESC LIMIT 1").fetchone()
        if origen is None or origen[0] != "freno":
            return False  # es una pausa por errores (vuelve sola): no hay aviso de TikTok que deshacer (revisión 29 nov)
        aviso = self.conn.execute("SELECT id FROM eventos WHERE tipo = 'aviso_tiktok' ORDER BY id DESC LIMIT 1").fetchone()
        freno = self.conn.execute("SELECT detalle FROM eventos WHERE tipo = 'freno' ORDER BY id DESC LIMIT 1").fetchone()
        previo = re.search(r"nivel previo (\d+)", freno[0]) if freno else None
        with self.conn:
            if aviso:
                self.conn.execute("UPDATE eventos SET tipo = 'aviso_falso' WHERE id = ?", (aviso[0],))
            avisos_7d = self._contar("aviso_tiktok", ahora - timedelta(days=7))
            self.conn.execute("UPDATE estado_bot SET frenos_7d = ? WHERE id = 1", (avisos_7d,))
            self._evento("reanudar", "soporte quitó el freno: falsa alarma", None, ahora)
            self._poner_modo("activo", None, "Activo")
        if previo and int(previo.group(1)) != config.leer(self.conn, "nivel_ritmo"):
            ritmo.cambiar_nivel(self.conn, int(previo.group(1)), ahora, "falsa alarma: vuelve al nivel de antes")
        self.errores_seguidos, self.error_al_actuar = 0, False
        return True

    def reanudar_manual(self, ahora: datetime) -> None:
        """Una persona pulsa «Reanudar» en el panel (tras resolver captcha, sesión, etc.)."""
        with self.conn:
            self._evento("reanudar", "reanudado a mano desde el panel", None, ahora)
            self._poner_modo("activo", None, "Activo")
        self.errores_seguidos, self.error_al_actuar = 0, False

    def quitar_frenos_viejos(self, ahora: datetime) -> bool:
        """1 dic (decisión del usuario): al arrancar, deshace lo que una versión anterior dejó parado por un aviso de
        TikTok, por errores o por la cuenta de empresa, porque ahora eso ya no para al bot:
        - `frenado`, venga de lo que venga → activo. Si fue por un aviso (el último de 'freno'/'pausa_errores' es
          'freno') y ese freno bajó el nivel, vuelve al «nivel previo» que apuntó. Una pausa de 30 min por errores
          también se quita (ya no existe).
        - `parado_revision` por «N avisos de TikTok en 7 días», ventana o aviso que el bot no conoce, errores técnicos
          o la cuenta de empresa («TikTok no deja abrir los mensajes de la cuenta de empresa…») → activo.
        Captcha, verificación y sesión cerrada no se tocan (de verdad hace falta una persona).
        Se puede llamar cada vez que arranca: si no hay nada que quitar, no hace nada. Devuelve si quitó algo."""
        e = self.conn.execute("SELECT modo, mensaje FROM estado_bot WHERE id = 1").fetchone()
        if e is None:
            return False
        previo = None
        if e["modo"] == "frenado":
            origen = self.conn.execute("SELECT tipo, detalle FROM eventos WHERE tipo IN ('freno', 'pausa_errores') "
                                       "ORDER BY id DESC LIMIT 1").fetchone()
            if origen is not None and origen["tipo"] == "freno":
                m = re.search(r"nivel previo (\d+)", origen["detalle"] or "")
                previo = int(m.group(1)) if m else None
                motivo = "frenado por un aviso de TikTok"
            else:
                motivo = "en pausa por errores seguidos"
        elif e["modo"] == "parado_revision" and any(re.search(p, e["mensaje"] or "") for p in PARADAS_VIEJAS):
            motivo = f"«{e['mensaje']}»"
        else:
            return False
        with self.conn:
            self._evento("reanudar", "1 dic: los avisos de TikTok, la cuenta de empresa y los errores ya no paran al "
                                     f"bot; estaba {motivo} y sigue trabajando", None, ahora)
            self._poner_modo("activo", None, "Activo")
        if previo and previo != config.leer(self.conn, "nivel_ritmo"):
            ritmo.cambiar_nivel(self.conn, previo, ahora, "1 dic: los avisos ya no bajan el nivel; vuelve al de antes")
        self.errores_seguidos, self.error_al_actuar = 0, False
        log.info("Quitada una parada de una versión anterior (%s): el bot sigue trabajando", motivo)
        return True
