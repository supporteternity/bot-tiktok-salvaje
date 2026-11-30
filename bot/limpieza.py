"""Poda diaria de lo que solo es registro (auditoría 29 nov #25). Lo llama el bucle una vez al día, en el descanso,
junto a la limpieza de capturas.

Se borra:
- `eventos`, `mensajes` y `auditoria`: a los 180 días (los mensajes llevan teléfonos).
- `envios` cancelados, con error final o simulados repuestos: a los 180 días. Los enviados se quedan: la bandeja los
  mira para no repetirle a nadie el «ánimo» o «pídeme tu número».
- `acciones`: a los 400 días (el historial de un año sigue completo).
- `copias/`: las de más de 90 días, pero siempre quedan las 5 más recientes.
- `perfil-desconectado-*` (perfil de Chrome apartado al desconectar la cuenta, con las cookies de TikTok): a los 7 días.

Nunca se borra lo que sostiene las reglas: `contactos` («una sola vez por persona»), `comentarios` (si se borraran,
el bot volvería a leer comentarios viejos como nuevos), `leads`, `reels`, `textos`, `config` ni `usuarios`.
"""

from __future__ import annotations

import logging
import re
import shutil
import sqlite3
from datetime import datetime, timedelta

from bot import config, db
from bot.ritmo import iso

log = logging.getLogger("bot.limpieza")

REGISTROS = timedelta(days=180)
ACCIONES = timedelta(days=400)
COPIAS = timedelta(days=90)
COPIAS_MINIMO = 5
PERFILES_DESCONECTADOS = timedelta(days=7)
# Envíos que ya no cuentan para nada (bandeja.py tampoco los mira al decidir qué contestar).
ENVIOS_TERMINADOS = ("cancelado", "error_final", "simulado_repuesto")
_COPIA = re.compile(r"^bot-\d{8}.*\.db$")  # las de actualizar.copia_seguridad


def podar_base(conn: sqlite3.Connection, ahora: datetime) -> dict[str, int]:
    """Borra los registros viejos. Devuelve cuántas filas por tabla."""
    registros, acciones = iso(ahora - REGISTROS), iso(ahora - ACCIONES)
    marcas = ",".join("?" * len(ENVIOS_TERMINADOS))
    with db.junto(conn):
        borrados = {
            "eventos": conn.execute("DELETE FROM eventos WHERE creado_en < ?", (registros,)).rowcount,
            "mensajes": conn.execute("DELETE FROM mensajes WHERE creado_en < ?", (registros,)).rowcount,
            "auditoria": conn.execute("DELETE FROM auditoria WHERE creado_en < ?", (registros,)).rowcount,
            "envios": conn.execute(f"DELETE FROM envios WHERE actualizado_en < ? AND estado IN ({marcas})",
                                   (registros, *ENVIOS_TERMINADOS)).rowcount,
            "acciones": conn.execute("DELETE FROM acciones WHERE hecho_en < ?", (acciones,)).rowcount,
        }
    if any(borrados.values()):
        log.info("Registros viejos borrados: %s", borrados)
    return borrados


def podar_carpetas(ahora: datetime) -> dict[str, int]:
    """Borra las copias de seguridad viejas (quedan siempre las más recientes) y los perfiles desconectados."""
    datos = config.carpeta_datos()
    borrados = {"perfiles": 0, "copias": 0}
    limite = (ahora - PERFILES_DESCONECTADOS).timestamp()
    for perfil in datos.glob("perfil-desconectado-*") if datos.is_dir() else ():
        try:
            if perfil.is_dir() and perfil.stat().st_mtime < limite:
                shutil.rmtree(perfil)
                borrados["perfiles"] += 1
        except OSError as e:  # Windows con algún archivo abierto: se intenta otro día
            log.warning("No se pudo borrar el perfil desconectado %s: %s", perfil.name, e)
    carpeta = datos / "copias"
    if carpeta.is_dir():
        copias = sorted((c for c in carpeta.iterdir() if c.is_file() and _COPIA.match(c.name)),
                        key=lambda c: c.stat().st_mtime, reverse=True)
        limite = (ahora - COPIAS).timestamp()
        for copia in copias[COPIAS_MINIMO:]:
            try:
                if copia.stat().st_mtime < limite:
                    copia.unlink()
                    borrados["copias"] += 1
            except OSError as e:
                log.warning("No se pudo borrar la copia %s: %s", copia.name, e)
    if any(borrados.values()):
        log.info("Carpetas viejas borradas: %s", borrados)
    return borrados
