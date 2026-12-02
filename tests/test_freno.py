from datetime import timedelta

import pytest

from bot import config, freno
from bot.ritmo import iso
from conftest import AHORA


def estado(conn):
    return conn.execute("SELECT * FROM estado_bot WHERE id = 1").fetchone()


def eventos(conn, tipo):
    return conn.execute("SELECT * FROM eventos WHERE tipo = ? ORDER BY id", (tipo,)).fetchall()


# ---------------------------------------------------------------- los 6 casos de §7.3


@pytest.mark.parametrize("clase", ["demasiado_rapido", "restringido", "desconocido", "aviso_chat"])
def test_1dic_un_aviso_de_tiktok_no_frena_el_bot(conn, clase):
    """1 dic (decisión del usuario): ningún aviso de TikTok frena al bot. Sigue `activo`, no baja el nivel, no cuenta
    para nada y no crea evento `freno`. Queda un `aviso_tiktok` (con clase, detalle y captura) y un correo 🟡."""
    config.guardar(conn, "nivel_ritmo", 3)
    r = freno.Freno(conn).aviso(clase, "Estás yendo demasiado rápido", "c.png", AHORA)
    assert r.modo == "activo" and r.hasta is None
    assert config.leer(conn, "nivel_ritmo") == 3
    e = estado(conn)
    assert e["modo"] == "activo" and e["frenado_hasta"] is None
    assert eventos(conn, "freno") == [] and eventos(conn, "cambio_nivel") == []
    [ev] = eventos(conn, "aviso_tiktok")
    assert ev["captura"] == "c.png" and ev["detalle"].startswith(f"{clase}: ")
    assert r.alerta.tipo == "aviso" and r.alerta.captura == "c.png"
    assert r.alerta.asunto.startswith("🟡") and "sigue trabajando" in r.alerta.asunto
    assert "No tienes que hacer nada" in r.alerta.cuerpo
    assert freno.Freno(conn).estado(AHORA + timedelta(minutes=1)).modo == "activo"


def test_1dic_el_correo_de_aviso_sale_como_mucho_uno_cada_6_h(conn):
    f = freno.Freno(conn)
    assert f.aviso("demasiado_rapido", "", None, AHORA).alerta is not None
    assert f.aviso("restringido", "", None, AHORA + timedelta(hours=2)).alerta is None
    assert f.aviso("desconocido", "", None, AHORA + timedelta(hours=5, minutes=59)).alerta is None
    # 6 h sin ningún aviso: el siguiente vuelve a avisar por correo.
    assert f.aviso("demasiado_rapido", "", None, AHORA + timedelta(hours=12)).alerta is not None
    assert len(eventos(conn, "aviso_tiktok")) == 4  # todos quedan en el registro, con o sin correo


def test_1dic_muchos_avisos_en_7_dias_no_paran_el_bot(conn):
    """Antes, 3 avisos en 7 días → parado_revision. Ya no: sigue activo con cualquier número de avisos."""
    config.guardar(conn, "nivel_ritmo", 2)
    f = freno.Freno(conn)
    for i in range(6):
        r = f.aviso("demasiado_rapido", "", None, AHORA + timedelta(hours=i))
        assert r.modo == "activo"
    assert estado(conn)["modo"] == "activo" and config.leer(conn, "nivel_ritmo") == 2
    assert f.estado(AHORA + timedelta(days=1)).modo == "activo"


def test_4_captcha_o_verificacion_parado_revision_inmediato(conn):
    config.guardar(conn, "nivel_ritmo", 2)
    r = freno.Freno(conn).aviso("captcha", "", "cap.png", AHORA)
    assert r.modo == "parado_revision" and r.alerta.tipo == "necesita_persona"
    assert config.leer(conn, "nivel_ritmo") == 2  # no baja nivel: no es un aviso de ritmo
    assert len(eventos(conn, "captcha")) == 1
    assert freno.Freno(conn).aviso("verificacion", "", None, AHORA).modo == "parado_revision"


def test_1dic_cuenta_de_empresa_no_para_el_bot(conn):
    """1 dic (decisión del usuario): si ni con la vía de empresa TikTok deja abrir el chat (lleva al «Centro para
    empresas»), el bot ya no se para: sigue `activo`, al mismo nivel, queda el evento `cuenta_empresa` con su captura y
    sale un correo informativo para soporte. El ejecutor lo trata como un privado fallido (responde en público)."""
    config.guardar(conn, "nivel_ritmo", 2)
    r = freno.Freno(conn).aviso("cuenta_empresa", "llevó a /business-suite/messages", "e.png", AHORA)
    assert r.modo == "activo" and r.hasta is None
    assert estado(conn)["modo"] == "activo" and config.leer(conn, "nivel_ritmo") == 2
    assert r.alerta.tipo == "aviso" and r.alerta.captura == "e.png"
    assert "empresa" in r.alerta.asunto and "sigue" in r.alerta.asunto and "soporte" in r.alerta.cuerpo
    assert eventos(conn, "aviso_tiktok") == [] and len(eventos(conn, "cuenta_empresa")) == 1


def test_1dic_correo_de_cuenta_de_empresa_como_mucho_uno_cada_6_h_con_su_propio_contador(conn):
    f = freno.Freno(conn)
    assert f.aviso("demasiado_rapido", "", None, AHORA).alerta is not None
    # Un aviso de ritmo reciente no tapa el de la cuenta de empresa (cada uno con su contador).
    assert f.aviso("cuenta_empresa", "", None, AHORA + timedelta(minutes=1)).alerta is not None
    assert f.aviso("cuenta_empresa", "", None, AHORA + timedelta(hours=5)).alerta is None
    assert f.aviso("cuenta_empresa", "", None, AHORA + timedelta(hours=12)).alerta is not None
    assert len(eventos(conn, "cuenta_empresa")) == 3 and estado(conn)["modo"] == "activo"


@pytest.mark.parametrize("clase", ["demasiado_rapido", "restringido", "desconocido", "aviso_chat", "cuenta_empresa",
                                   "una_clase_nueva"])
def test_1dic_solo_captcha_verificacion_y_sesion_paran(conn, clase):
    """Contrato con el ejecutor: `aviso` solo devuelve un modo distinto de `activo` para captcha, verificación y
    sesión cerrada."""
    assert freno.Freno(conn).aviso(clase, "", None, AHORA).modo == "activo"
    assert estado(conn)["modo"] == "activo"


def test_5_sesion_cerrada(conn):
    r = freno.Freno(conn).aviso("sesion_cerrada", "", None, AHORA)
    assert r.modo == "sesion_cerrada" and r.alerta.tipo == "necesita_persona"
    assert "Iniciar sesión del bot" in r.alerta.cuerpo
    assert len(eventos(conn, "sesion_cerrada")) == 1


def test_6_1dic_los_errores_nunca_paran_ni_pausan_el_bot(conn):
    """1 dic (decisión del usuario): ya no hay pausa de 30 min tras 5 errores seguidos (ni, antes, parado_revision a
    la 3.ª). El bot sigue `activo`; con 5 o más seguidos sale un correo informativo 🟡, como mucho uno cada 6 h."""
    f = freno.Freno(conn)
    for i in range(4):
        assert f.error_tecnico(f"fallo {i}", None, AHORA) is None
    r = f.error_tecnico("fallo 4", "e.png", AHORA)
    assert r.modo == "activo" and r.hasta is None
    assert r.alerta.tipo == "aviso" and r.alerta.asunto.startswith("🟡") and "errores" in r.alerta.asunto
    assert r.alerta.captura == "e.png" and "5 veces seguidas" in r.alerta.cuerpo
    assert estado(conn)["modo"] == "activo" and estado(conn)["frenado_hasta"] is None

    t = AHORA
    for _ in range(50):  # muchos más errores en las horas siguientes: nunca para, nunca otro correo antes de 6 h
        t += timedelta(minutes=6)
        r = f.error_tecnico("otra vez", None, t)
        assert r is None or (r.modo == "activo" and t - AHORA >= freno.CORREO_AVISO_CADA)
        assert estado(conn)["modo"] == "activo"
    assert eventos(conn, "pausa_errores") == []
    assert len(eventos(conn, "errores_seguidos")) == 1  # 5 h de errores: un solo correo
    r = f.error_tecnico("y otra", None, AHORA + timedelta(hours=7))
    assert r is not None and r.modo == "activo" and r.alerta is not None
    assert f.estado(AHORA + timedelta(hours=7)).modo == "activo"


def test_una_accion_correcta_reinicia_los_errores_seguidos(conn):
    f = freno.Freno(conn)
    for _ in range(4):
        f.error_tecnico("x", None, AHORA)
    f.accion_ok()
    for _ in range(4):
        assert f.error_tecnico("x", None, AHORA) is None


# ---------------------------------------------------------------- vuelta al trabajo


def test_un_frenado_viejo_vuelve_solo_cuando_pasa_la_espera(conn):
    """Compatibilidad: un `frenado` que dejó una versión anterior (pausa por errores) sigue volviendo solo."""
    f = freno.Freno(conn)
    with conn:
        conn.execute("UPDATE estado_bot SET modo = 'frenado', frenado_hasta = ? WHERE id = 1",
                     (iso(AHORA + timedelta(minutes=30)),))
    assert f.estado(AHORA + timedelta(minutes=29)).modo == "frenado"
    assert f.estado(AHORA + timedelta(minutes=30, seconds=1)).modo == "activo"
    assert estado(conn)["frenado_hasta"] is None
    assert len(eventos(conn, "reanudar")) == 1


def test_reanudar_a_mano_desde_el_panel(conn):
    f = freno.Freno(conn)
    f.aviso("captcha", "", None, AHORA)
    f.reanudar_manual(AHORA + timedelta(hours=2))
    assert f.estado(AHORA + timedelta(hours=2)).modo == "activo"
    assert len(eventos(conn, "reanudar")) == 1


def poner_freno_viejo(conn, nivel_previo=3, nivel_ahora=2):
    """Lo que dejaba una versión anterior tras un aviso de ritmo: `frenado` 24 h, nivel bajado y evento `freno`."""
    config.guardar(conn, "nivel_ritmo", nivel_ahora)
    with conn:
        conn.execute("INSERT INTO eventos (tipo, detalle, creado_en) VALUES ('aviso_tiktok', 'demasiado_rapido: x', ?)",
                     (iso(AHORA),))
        conn.execute("INSERT INTO eventos (tipo, detalle, creado_en) VALUES ('freno', ?, ?)",
                     (f"demasiado_rapido: espera hasta {iso(AHORA + timedelta(hours=24))} · nivel previo {nivel_previo}",
                      iso(AHORA)))
        conn.execute("UPDATE estado_bot SET modo = 'frenado', frenado_hasta = ?, mensaje = 'TikTok mostró x' WHERE id = 1",
                     (iso(AHORA + timedelta(hours=24)),))


def test_soporte_quita_una_falsa_alarma_de_un_freno_viejo(conn):
    """El panel aún lo usa: solo sirve para un freno que dejó una versión anterior (1 dic: un aviso ya no frena)."""
    poner_freno_viejo(conn)
    f = freno.Freno(conn)
    assert f.quitar_falsa_alarma(AHORA + timedelta(minutes=5)) is True
    e = estado(conn)
    assert e["modo"] == "activo" and e["frenado_hasta"] is None and e["frenos_7d"] == 0
    assert config.leer(conn, "nivel_ritmo") == 3  # vuelve al nivel de antes del aviso
    assert eventos(conn, "aviso_tiktok") == [] and len(eventos(conn, "aviso_falso")) == 1


def test_quitar_falsa_alarma_solo_si_esta_frenado(conn):
    f = freno.Freno(conn)
    f.aviso("captcha", "", None, AHORA)
    assert f.quitar_falsa_alarma(AHORA) is False
    assert estado(conn)["modo"] == "parado_revision"


# ---------------------------------------------------------------- 1 dic: al arrancar, fuera los frenos de antes


def test_al_arrancar_quita_un_freno_viejo_por_aviso_y_devuelve_el_nivel(conn):
    poner_freno_viejo(conn, nivel_previo=3, nivel_ahora=2)
    f = freno.Freno(conn)
    assert f.quitar_frenos_viejos(AHORA + timedelta(hours=1)) is True
    e = estado(conn)
    assert e["modo"] == "activo" and e["frenado_hasta"] is None
    assert config.leer(conn, "nivel_ritmo") == 3 and e["nivel_ritmo"] == 3
    [ev] = eventos(conn, "reanudar")
    assert "1 dic" in ev["detalle"] and "aviso" in ev["detalle"]
    # Idempotente: arrancar otra vez no hace nada más.
    assert f.quitar_frenos_viejos(AHORA + timedelta(hours=2)) is False
    assert len(eventos(conn, "reanudar")) == 1 and len(eventos(conn, "cambio_nivel")) == 1


def test_al_arrancar_quita_tambien_una_pausa_por_errores(conn):
    """1 dic: `frenado` venga de lo que venga (también la pausa de 30 min por errores, que ya no existe) → activo."""
    f = freno.Freno(conn)
    poner_freno_viejo(conn)
    f.quitar_frenos_viejos(AHORA)
    with conn:  # lo que dejaba la versión anterior tras 5 errores seguidos
        conn.execute("INSERT INTO eventos (tipo, detalle, creado_en) VALUES ('pausa_errores', 'x', ?)", (iso(AHORA),))
        conn.execute("UPDATE estado_bot SET modo = 'frenado', frenado_hasta = ?, "
                     "mensaje = 'Pausa de 30 min por errores seguidos' WHERE id = 1", (iso(AHORA + timedelta(minutes=30)),))
    nivel = config.leer(conn, "nivel_ritmo")
    assert f.quitar_frenos_viejos(AHORA + timedelta(minutes=1)) is True
    e = estado(conn)
    assert e["modo"] == "activo" and e["frenado_hasta"] is None
    assert config.leer(conn, "nivel_ritmo") == nivel  # una pausa por errores no toca el nivel
    assert "errores" in eventos(conn, "reanudar")[-1]["detalle"]
    assert f.quitar_frenos_viejos(AHORA + timedelta(minutes=2)) is False  # idempotente


def test_al_arrancar_quita_un_frenado_sin_evento_de_origen(conn):
    with conn:
        conn.execute("UPDATE estado_bot SET modo = 'frenado', frenado_hasta = ? WHERE id = 1",
                     (iso(AHORA + timedelta(hours=3)),))
    assert freno.Freno(conn).quitar_frenos_viejos(AHORA) is True
    assert estado(conn)["modo"] == "activo"


@pytest.mark.parametrize("mensaje", [
    "Parado: 3 avisos de TikTok en 7 días",
    "Parado: TikTok enseñó una ventana que el bot no conoce",
    "Parado: TikTok puso un aviso que el bot no conoce",
    "Parado: errores técnicos repetidos",
    "Parado: TikTok no deja abrir los mensajes de la cuenta de empresa fuera del Centro para empresas",
    "Parado: los mensajes de la cuenta van al Centro para empresas",
])
def test_al_arrancar_quita_las_paradas_viejas_por_avisos_errores_o_cuenta_de_empresa(conn, mensaje):
    with conn:
        conn.execute("UPDATE estado_bot SET modo = 'parado_revision', mensaje = ? WHERE id = 1", (mensaje,))
    f = freno.Freno(conn)
    assert f.quitar_frenos_viejos(AHORA) is True
    assert estado(conn)["modo"] == "activo" and len(eventos(conn, "reanudar")) == 1
    assert f.quitar_frenos_viejos(AHORA) is False


@pytest.mark.parametrize("clase", ["captcha", "verificacion", "sesion_cerrada"])
def test_al_arrancar_no_toca_captcha_verificacion_ni_sesion(conn, clase):
    f = freno.Freno(conn)
    modo = f.aviso(clase, "", None, AHORA).modo
    assert modo in ("parado_revision", "sesion_cerrada")
    assert f.quitar_frenos_viejos(AHORA + timedelta(hours=1)) is False
    assert estado(conn)["modo"] == modo and eventos(conn, "reanudar") == []
