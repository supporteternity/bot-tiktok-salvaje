"""Auditoría 29 nov #25: nada se podaba. Tablas de registro, copias de seguridad y perfiles de Chrome desconectados
(con las cookies de TikTok) crecían sin tope. Lo que sostiene las reglas del negocio no se toca nunca."""

import os
from datetime import timedelta

from bot import config, limpieza
from bot.ritmo import iso
from conftest import AHORA, meter_comentario


def _viejo_y_nuevo(conn, dias_viejo):
    viejo, nuevo = iso(AHORA - timedelta(days=dias_viejo)), iso(AHORA - timedelta(days=1))
    with conn:
        for cuando in (viejo, nuevo):
            conn.execute("INSERT INTO eventos (tipo, detalle, creado_en) VALUES ('error', 'x', ?)", (cuando,))
            conn.execute("INSERT INTO mensajes (user_id, de, texto, clase, creado_en) "
                         "VALUES ('u:ana', 'persona', 'mi cel 8015551234', 'x', ?)", (cuando,))
            conn.execute("INSERT INTO acciones (tipo, resultado, hecho_en) VALUES ('dm', 'ok', ?)", (cuando,))
            for estado in ("enviado", "cancelado", "pendiente"):
                conn.execute("INSERT INTO envios (user_id, usuario, tipo, estado, creado_en, listo_desde, actualizado_en) "
                             "VALUES ('u:ana', 'ana', 'dm', ?, ?, ?, ?)", (estado, cuando, cuando, cuando))
            conn.execute("INSERT INTO auditoria (usuario, accion, ruta, creado_en) VALUES ('Dueño', 'x', '/x', ?)",
                         (cuando,))


def contar(conn, tabla):
    return conn.execute(f"SELECT COUNT(*) FROM {tabla}").fetchone()[0]


def test_se_podan_los_registros_viejos_y_se_queda_lo_reciente(conn):
    meter_comentario(conn, "c1", "ana")
    _viejo_y_nuevo(conn, dias_viejo=200)
    borrados = limpieza.podar_base(conn, AHORA)
    assert contar(conn, "eventos") == 1 and contar(conn, "mensajes") == 1 and contar(conn, "auditoria") == 1
    assert contar(conn, "acciones") == 2  # se guardan 400 días: el historial de un año sigue completo
    # De los envíos solo se borra el cancelado viejo. Los enviados se quedan: la bandeja los mira para no repetirle a
    # nadie el «ánimo» o «pídeme tu número». Uno pendiente nunca se borra.
    assert [e for (e,) in conn.execute("SELECT estado FROM envios ORDER BY id")] == [
        "enviado", "pendiente", "enviado", "cancelado", "pendiente"]
    assert borrados["eventos"] == 1 and borrados["envios"] == 1


def test_las_acciones_se_podan_pasado_mas_de_un_anio(conn):
    _viejo_y_nuevo(conn, dias_viejo=420)
    limpieza.podar_base(conn, AHORA)
    assert contar(conn, "acciones") == 1


def test_lo_que_sostiene_las_reglas_nunca_se_borra(conn):
    """Las personas atendidas, sus comentarios y los leads se quedan: sin ellos el bot volvería a escribir a quien
    ya tiene el enlace o trataría un comentario viejo como nuevo."""
    meter_comentario(conn, "c1", "ana", estado="completado")
    with conn:
        conn.execute("UPDATE comentarios SET comentado_en = ?, actualizado_en = ?",
                     (iso(AHORA - timedelta(days=900)),) * 2)
        conn.execute("UPDATE contactos SET contactado = 1, resultado = 'dm_enviado', contactado_en = ?",
                     (iso(AHORA - timedelta(days=900)),))
        conn.execute("INSERT INTO leads (user_id, usuario, telefono, creado_en) VALUES ('u:ana', 'ana', '1', ?)",
                     (iso(AHORA - timedelta(days=900)),))
    limpieza.podar_base(conn, AHORA)
    assert (contar(conn, "comentarios"), contar(conn, "contactos"), contar(conn, "leads"), contar(conn, "reels")) == (1, 1, 1, 1)


def _carpeta(ruta, dias):
    ruta.mkdir(parents=True)
    (ruta / "Cookies").write_text("sesion de TikTok")
    t = (AHORA - timedelta(days=dias)).timestamp()
    os.utime(ruta, (t, t))
    return ruta


def _copia(carpeta, nombre, dias):
    archivo = carpeta / nombre
    archivo.write_bytes(b"x")
    t = (AHORA - timedelta(days=dias)).timestamp()
    os.utime(archivo, (t, t))
    return archivo


def test_se_borran_los_perfiles_desconectados_y_las_copias_viejas(conn):
    datos = config.carpeta_datos()
    perfil = _carpeta(datos / "perfil", 400)  # el perfil en uso nunca se toca, sea de cuando sea
    viejo = _carpeta(datos / "perfil-desconectado-20261101-120000", 20)
    reciente = _carpeta(datos / "perfil-desconectado-20261128-120000", 2)
    copias = datos / "copias"
    copias.mkdir()
    antiguas = [_copia(copias, f"bot-2026060{i}-actualizar.db", 150 + i) for i in range(1, 8)]
    nueva = _copia(copias, "bot-20261128-actualizar.db", 1)
    otro = _copia(copias, "notas.txt", 300)  # algo que no es una copia del bot: no se toca
    borrados = limpieza.podar_carpetas(AHORA)
    assert perfil.exists() and reciente.exists() and not viejo.exists()
    # siempre quedan las 5 más recientes, aunque sean viejas
    quedan = sorted(p.name for p in copias.iterdir())
    assert nueva.name in quedan and otro.name in quedan and len(quedan) == 6
    assert sum(not a.exists() for a in antiguas) == 3
    assert borrados["perfiles"] == 1 and borrados["copias"] == 3


def test_sin_carpetas_no_falla(conn):
    assert limpieza.podar_carpetas(AHORA) == {"perfiles": 0, "copias": 0}
