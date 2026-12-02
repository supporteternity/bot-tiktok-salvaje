import json
import random
from datetime import timedelta

import pytest

from bot import config, ritmo
from bot.ritmo import NIVELES, iso
from conftest import AHORA

PASO = timedelta(seconds=10)


def registrar(conn, tipo, cuando, resultado="ok"):
    with conn:
        conn.execute("INSERT INTO acciones (tipo, resultado, hecho_en) VALUES (?, ?, ?)", (tipo, resultado, iso(cuando)))


def simular(conn, horas, tipos=("dm",), semilla=7, desde=AHORA):
    """Cola infinita: en cada paso de 10 s intenta el siguiente tipo de la rotación. Devuelve [(tipo, hora)]."""
    r = ritmo.Ritmo(conn, random.Random(semilla))
    hechas, t, i = [], desde, 0
    while t < desde + timedelta(hours=horas):
        tipo = tipos[i % len(tipos)]
        if r.puede(tipo, t).ok:
            registrar(conn, tipo, t)
            r.hecho(tipo, t)
            hechas.append((tipo, t))
            i += 1
        t += PASO
    return hechas, r


def max_en_ventana(momentos, ventana):
    momentos = sorted(momentos)
    mejor, j = 0, 0
    for i, m in enumerate(momentos):
        while momentos[j] <= m - ventana:
            j += 1
        mejor = max(mejor, i - j + 1)
    return mejor


@pytest.mark.parametrize("nivel", [1, 2, 3, 4, 5, 6])
def test_simulacion_24h_respeta_topes_pausas_y_descansos(conn, nivel):
    config.guardar(conn, "nivel_ritmo", nivel)
    config.guardar(conn, "tope_dm_dia", 10_000)  # aquí se mide la capacidad de cada velocidad, sin el tope diario
    # Privado y respuesta pública (privados cerrados) alternos: cada tipo tiene su cupo del 75 % por hora, así que con
    # uno solo no se llega al tope del nivel. Los dos cuentan como persona para el descanso corto.
    hechas, r = simular(conn, 24, tipos=("dm", "respuesta_alt"))
    momentos = [t for _, t in hechas]
    por_hora, por_dia = NIVELES[nivel]

    assert len(momentos) <= por_dia
    assert max_en_ventana(momentos, timedelta(hours=1)) <= por_hora
    huecos = [(b - a).total_seconds() for a, b in zip(momentos, momentos[1:])]
    assert min(huecos) >= config.leer(conn, "pausa_min_seg")

    # descanso diario: ninguna acción dentro de la ventana
    for dia in (AHORA, AHORA + timedelta(days=1)):
        ini, fin = r.descanso_diario(dia)
        assert (fin - ini) == timedelta(hours=5)  # 1 dic: 5 h seguidas de noche
        assert not [m for m in momentos if ini <= m < fin]

    # 1 dic: descanso corto de 10 min cada 50 personas (aquí cada privado es una persona), igual en todos los niveles
    minimo = config.leer(conn, "descanso_duracion_min")[0] * 60
    largos = [h for h in huecos if h >= minimo]
    assert len(largos) >= len(momentos) // 50

    # capacidad: llega al menos al 85 % del tope del día (≈18 h efectivas: 24 − 5 de noche − descansos cortos)
    assert len(momentos) >= min(por_dia, por_hora * 18) * 0.85


@pytest.mark.parametrize("nivel", [3, 4, 6])
def test_simulacion_24h_no_pasa_del_tope_diario_de_mensajes(conn, nivel):
    config.guardar(conn, "nivel_ritmo", nivel)
    config.guardar(conn, "tope_dm_seguidores_dia", 0)
    hechas, _ = simular(conn, 24)
    assert len(hechas) == 300  # 1 dic: máximo por defecto de 300 privados al día


def test_topes_por_tipo_75_por_ciento(conn):
    config.guardar(conn, "nivel_ritmo", 4)  # 40/h → máx. 30 mensajes/h y 30 respuestas/h
    hechas, _ = simular(conn, 6, tipos=("dm", "dm", "dm", "respuesta"))
    dms = [t for tipo, t in hechas if tipo == "dm"]
    assert max_en_ventana(dms, timedelta(hours=1)) <= 30


def test_dm_cerrado_no_cuenta_como_accion(conn):
    config.guardar(conn, "nivel_ritmo", 1)
    for i in range(8):
        registrar(conn, "dm", AHORA - timedelta(minutes=50 - i), resultado="cerrado")
    r = ritmo.Ritmo(conn, random.Random(1))
    momento = AHORA + timedelta(hours=10)  # lejos del descanso diario
    registrar(conn, "dm", momento - timedelta(minutes=59), resultado="cerrado")
    assert r.puede("respuesta_alt", momento).ok


def test_al_reiniciar_respeta_la_ultima_accion_guardada(conn):
    t = AHORA + timedelta(hours=10)
    registrar(conn, "dm", t - timedelta(seconds=5))
    r = ritmo.Ritmo(conn, random.Random(1))
    d = r.puede("dm", t)
    assert not d.ok and d.motivo == "pausa"
    assert d.hasta >= t - timedelta(seconds=5) + timedelta(seconds=config.leer(conn, "pausa_min_seg"))


def test_lecturas_cada_6_a_12_min_y_tope_por_hora(conn):
    hechas, _ = simular(conn, 6, tipos=("lectura",))
    momentos = [t for _, t in hechas]
    huecos = [(b - a).total_seconds() / 60 for a, b in zip(momentos, momentos[1:])]
    assert min(huecos) >= 6
    assert max_en_ventana(momentos, timedelta(hours=1)) <= config.leer(conn, "tope_lecturas_hora")


def test_con_actividad_lee_cada_3_a_5_min_y_sin_ella_vuelve_a_6_a_12(conn):
    from conftest import meter_comentario

    r = ritmo.Ritmo(conn, random.Random(3))
    assert not r.hay_actividad(AHORA)
    r.hecho("lectura", AHORA)
    assert timedelta(minutes=6) <= r.proxima_lectura - AHORA <= timedelta(minutes=12)

    meter_comentario(conn, "c1", "ana")  # detectado ahora
    conn.execute("UPDATE comentarios SET detectado_en = ?", (iso(AHORA),))
    conn.commit()
    assert r.hay_actividad(AHORA)
    r.hecho("lectura", AHORA)
    assert timedelta(minutes=3) <= r.proxima_lectura - AHORA <= timedelta(minutes=5)
    assert not r.hay_actividad(AHORA + timedelta(minutes=31))  # pasada la media hora, vuelve a lo normal


def test_reel_recien_publicado_cuenta_como_actividad(conn):
    conn.execute("INSERT INTO reels (id, url, publicado_en) VALUES ('r9', 'u', ?)", (iso(AHORA - timedelta(hours=1)),))
    conn.commit()
    r = ritmo.Ritmo(conn, random.Random(3))
    assert r.hay_actividad(AHORA)
    assert not r.hay_actividad(AHORA + timedelta(hours=3))


def test_descanso_diario_es_estable_y_empieza_entre_la_1_y_las_2_de_utah(conn):
    """1 dic: el descanso nocturno empieza entre la 1:00 y las 2:00 (Utah) y dura 5 h (acaba entre las 6 y las 7)."""
    r1, r2 = ritmo.Ritmo(conn, random.Random(1)), ritmo.Ritmo(conn, random.Random(99))
    ini, fin = r1.descanso_diario(AHORA)
    assert (ini, fin) == r2.descanso_diario(AHORA)
    local = ini.astimezone(ritmo.ZONA)
    assert local.hour == 1 or (local.hour == 2 and local.minute == 0)
    assert fin - ini == timedelta(hours=5)


def test_descanso_diario_que_cruza_la_medianoche_sigue_despues_de_las_12(conn):
    """Auditoría 26 nov: con el descanso a las 23:00 (se puede elegir en Ajustes), pasada la medianoche el bot
    miraba ya la ventana del día siguiente y dejaba de descansar a las 00:00 en vez de al acabar (hoy, 5 h: 04:00)."""
    from datetime import datetime

    config.guardar(conn, "descanso_diario_inicio", ["23:00", "23:00"])
    r = ritmo.Ritmo(conn, random.Random(0))
    z = ritmo.ZONA
    for momento in (datetime(2026, 11, 26, 23, 30, tzinfo=z), datetime(2026, 11, 27, 1, 0, tzinfo=z),
                    datetime(2026, 11, 27, 3, 59, tzinfo=z)):
        d = r.descansando(momento)
        assert d is not None and d.motivo == "descanso_diario", momento
        assert d.hasta == datetime(2026, 11, 27, 4, 0, tzinfo=z)
    assert r.descansando(datetime(2026, 11, 27, 4, 0, tzinfo=z)) is None


def test_rango_de_inicio_que_cruza_la_medianoche(conn):
    """«Empieza entre las 23:00 y la 01:00»: antes el margen salía negativo y siempre empezaba a las 23:00 en punto."""
    config.guardar(conn, "descanso_diario_inicio", ["23:00", "01:00"])
    inicios = set()
    for dias in range(30):
        ini, fin = ritmo.Ritmo(conn, random.Random(0)).descanso_diario(AHORA + timedelta(days=dias))
        local = ini.astimezone(ritmo.ZONA)
        assert local.hour in (23, 0) or (local.hour == 1 and local.minute == 0)
        assert fin - ini == timedelta(hours=5)
        inicios.add((local.hour, local.minute))
    assert len(inicios) > 5  # al azar dentro del rango, no siempre a la misma hora


@pytest.mark.parametrize("dia", ["2026-03-08", "2026-11-01"])  # cambios de hora de Utah
def test_descanso_diario_dura_5_horas_reales_aunque_cambie_la_hora(conn, dia):
    from datetime import datetime

    config.guardar(conn, "descanso_diario_inicio", ["01:30", "02:30"])
    r = ritmo.Ritmo(conn, random.Random(0))
    ini, fin = r.descanso_diario(datetime.fromisoformat(dia + "T12:00:00+00:00"))
    assert fin - ini == timedelta(hours=5)


# ---------------------------------------------------------------- niveles


def evento(conn, tipo, cuando):
    with conn:
        conn.execute("INSERT INTO eventos (tipo, creado_en) VALUES (?, ?)", (tipo, iso(cuando)))


def test_velocidad_segura_se_guarda_sin_confirmar(conn):
    assert ritmo.elegir_velocidad(conn, 2, False, AHORA) is None
    assert config.leer(conn, "nivel_ritmo") == 2
    assert conn.execute("SELECT nivel_ritmo FROM estado_bot").fetchone()[0] == 2


def test_velocidad_de_riesgo_pide_entender_el_riesgo(conn):
    nivel = config.leer(conn, "nivel_ritmo")
    assert "Entiendo el riesgo" in ritmo.elegir_velocidad(conn, 5, False, AHORA)
    assert config.leer(conn, "nivel_ritmo") == nivel
    assert ritmo.elegir_velocidad(conn, 5, True, AHORA) is None
    assert config.leer(conn, "nivel_ritmo") == 5
    detalle = conn.execute("SELECT detalle FROM eventos WHERE tipo = 'cambio_nivel' ORDER BY id DESC").fetchone()[0]
    assert "riesgo aceptado" in detalle


def test_velocidad_inexistente(conn):
    assert ritmo.elegir_velocidad(conn, 9, True, AHORA) == "Esa velocidad no existe."


def test_empieza_en_la_recomendada():
    """1 dic: por defecto el nivel 4 («cada ~1,5 min»), marcado como recomendado y sin pedir «Entiendo el riesgo»."""
    assert config.DEFAULTS["nivel_ritmo"] == ritmo.VELOCIDAD_RECOMENDADA == 4
    assert ritmo.VELOCIDADES[4] == {"cada": "~1,5 min", "nota": "Recomendada"}
    assert ritmo.RIESGO_DESDE == 5


def registrar_dm(conn, cuando, seguidor=False):
    with conn:
        conn.execute("INSERT INTO acciones (tipo, resultado, hecho_en, seguidor) VALUES ('dm', 'ok', ?, ?)",
                     (iso(cuando), int(seguidor)))


def test_tope_de_mensajes_privados_al_dia(conn):
    """Buenas prácticas (25 nov): lo que más vigila TikTok es el total diario de mensajes a quien no te sigue."""
    config.guardar(conn, "nivel_ritmo", 6)
    config.guardar(conn, "tope_dm_dia", 40)
    for i in range(40):
        registrar_dm(conn, AHORA - timedelta(hours=20) + timedelta(minutes=i))
    r = ritmo.Ritmo(conn, random.Random(1))
    d = r.cupo_dm(AHORA, seguidor=False)
    assert not d.ok and d.motivo == "tope_dm_dia"
    assert d.hasta == AHORA - timedelta(hours=20) + timedelta(hours=24, seconds=1)
    assert r.cupo_dm(AHORA, seguidor=True).ok  # los seguidores tienen su propio cupo
    assert r.puede("dm", AHORA).ok  # aún se puede escribir a alguien (a seguidores)
    assert r.puede("respuesta_alt", AHORA).ok  # la respuesta pública (mensajes cerrados) sigue


def test_cupo_de_seguidores_aparte(conn):
    config.guardar(conn, "nivel_ritmo", 6)
    config.guardar(conn, "tope_dm_dia", 40)
    config.guardar(conn, "tope_dm_seguidores_dia", 50)
    for i in range(50):
        registrar_dm(conn, AHORA - timedelta(hours=5) + timedelta(minutes=i), seguidor=True)
    r = ritmo.Ritmo(conn, random.Random(1))
    assert not r.cupo_dm(AHORA, seguidor=True).ok
    assert r.cupo_dm(AHORA, seguidor=False).ok  # los seguidores no gastan el cupo de los demás
    for i in range(40):
        registrar_dm(conn, AHORA - timedelta(hours=4) + timedelta(minutes=i))
    d = r.puede("dm", AHORA)  # los dos cupos llenos: no se puede escribir a nadie
    assert not d.ok and d.motivo == "tope_dm_dia"


def test_cupo_de_seguidores_apagado(conn):
    config.guardar(conn, "tope_dm_seguidores_dia", 0)
    assert not ritmo.Ritmo(conn, random.Random(1)).cupo_dm(AHORA, seguidor=True).ok


def test_tope_diario_por_defecto_es_300():
    assert config.DEFAULTS["tope_dm_dia"] == ritmo.TOPE_DM_RECOMENDADO == 300  # 1 dic: 300+ personas al día
    assert config.DEFAULTS["tope_dm_seguidores_dia"] == ritmo.TOPE_SEGUIDORES_RECOMENDADO == 100


def test_tope_diario_alto_pide_entender_el_riesgo(conn):
    """1 dic: hasta 300 al día sin confirmar; 400 pide «Entiendo el riesgo»."""
    assert "Entiendo el riesgo" in ritmo.elegir_velocidad(conn, 4, False, AHORA, tope_dm_dia=400)
    assert config.leer(conn, "tope_dm_dia") == 300
    assert ritmo.elegir_velocidad(conn, 4, True, AHORA, tope_dm_dia=400) is None
    assert config.leer(conn, "tope_dm_dia") == 400
    assert ritmo.elegir_velocidad(conn, 4, False, AHORA, tope_dm_dia=250) is None
    assert ritmo.elegir_velocidad(conn, 4, False, AHORA, tope_dm_dia=300) is None
    assert config.leer(conn, "tope_dm_dia") == 300
    assert ritmo.elegir_velocidad(conn, 4, True, AHORA, tope_dm_dia=77) == "Ese máximo no existe."


# ---------------------------------------------------------------- 1 dic: descanso corto por personas


def test_descanso_de_10_min_cada_50_personas_no_cada_50_acciones(conn):
    """1 dic (decisión del usuario): en «todos» cada persona son dos acciones (privado + pública); el descanso corto
    llega a las 50 PERSONAS (100 acciones), no a las 50 acciones, y dura 10 min."""
    config.guardar(conn, "modo_publica", "todos")
    r = ritmo.Ritmo(conn, random.Random(5))
    t = AHORA
    for _ in range(49):
        r.hecho("dm", t)
        r.hecho("respuesta", t)  # la pública de quien ya recibió el privado: misma persona, no suma
        t += timedelta(minutes=3)
    assert r.descanso_hasta is None  # 98 acciones, 49 personas: aún no
    r.hecho("dm", t)  # persona 50
    assert r.descanso_hasta == t + timedelta(minutes=10)
    assert r.descansando(t + timedelta(minutes=9)).motivo == "descanso"
    assert r.descansando(t + timedelta(minutes=10)) is None
    # el contador vuelve a empezar: la persona 51 no descansa
    r.descanso_hasta = None
    r.hecho("dm", t + timedelta(minutes=11))
    assert r.descanso_hasta is None


def test_cuentan_como_persona_la_publica_de_cerrados_y_en_solo_publicas_cada_respuesta(conn):
    r = ritmo.Ritmo(conn, random.Random(5))  # conftest: «solo_cerrados»
    for _ in range(49):
        r.hecho("respuesta_alt", AHORA)  # privados cerrados: la pública es su atención
        r.hecho("perfil", AHORA)  # mirar un perfil no es atender a nadie
    assert r.descanso_hasta is None
    r.hecho("respuesta_alt", AHORA)
    assert r.descanso_hasta == AHORA + timedelta(minutes=10)

    config.guardar(conn, "modo_publica", "solo_publicas")
    r = ritmo.Ritmo(conn, random.Random(5))
    for _ in range(50):
        r.hecho("respuesta", AHORA)
    assert r.descanso_hasta == AHORA + timedelta(minutes=10)


# ---------------------------------------------------------------- 1 dic: migración de instalaciones viejas


def _base_vieja(conn, **valores):
    """Deja la base como una instalación anterior al 1 dic (sin la marca `ritmo_1dic`)."""
    viejos = {"nivel_ritmo": 3, "tope_dm_dia": 100, "descanso_diario_horas": 4,
              "descanso_diario_inicio": ["02:00", "04:00"], "descanso_cada": [12, 20], "descanso_duracion_min": [3, 30]}
    viejos.update(valores)
    with conn:
        conn.execute("DELETE FROM config WHERE clave = 'ritmo_1dic'")
        conn.execute("DELETE FROM eventos")
        for clave, valor in viejos.items():
            conn.execute("UPDATE config SET valor = ? WHERE clave = ?", (json.dumps(valor), clave))
        conn.execute("UPDATE estado_bot SET nivel_ritmo = ? WHERE id = 1", (viejos["nivel_ritmo"],))


def _cambios(conn):
    return [f[0] for f in conn.execute("SELECT detalle FROM eventos WHERE tipo = 'cambio_nivel'")]


def test_migracion_1dic_sube_una_instalacion_vieja_una_sola_vez(conn):
    _base_vieja(conn)
    config.inicializar(conn, config.carpeta_datos())
    assert config.leer(conn, "nivel_ritmo") == 4
    assert config.leer(conn, "tope_dm_dia") == 300
    assert config.leer(conn, "descanso_diario_horas") == 5
    assert config.leer(conn, "descanso_diario_inicio") == ["01:00", "02:00"]
    assert config.leer(conn, "descanso_cada") == [50, 50]
    assert config.leer(conn, "descanso_duracion_min") == [10, 10]
    assert config.leer(conn, "ritmo_1dic") is True
    assert conn.execute("SELECT nivel_ritmo FROM estado_bot").fetchone()[0] == 4
    cambios = _cambios(conn)
    assert len(cambios) == 1 and "Nivel 4" in cambios[0] and "300" in cambios[0]

    # segunda vez (reinicio del bot): no hace nada, aunque el cliente haya bajado la velocidad después
    config.guardar(conn, "nivel_ritmo", 2)
    config.inicializar(conn, config.carpeta_datos())
    assert config.leer(conn, "nivel_ritmo") == 2
    assert len(_cambios(conn)) == 1


def test_migracion_1dic_no_baja_lo_que_ya_estaba_mas_alto(conn):
    _base_vieja(conn, nivel_ritmo=6, tope_dm_dia=400)
    config.inicializar(conn, config.carpeta_datos())
    assert config.leer(conn, "nivel_ritmo") == 6
    assert config.leer(conn, "tope_dm_dia") == 400
    assert config.leer(conn, "descanso_diario_horas") == 5  # el descanso sí pasa al nuevo
    assert len(_cambios(conn)) == 1


def test_base_nueva_no_crea_evento_de_migracion(tmp_path, monkeypatch):
    from bot import db

    monkeypatch.setenv(config.VAR_CARPETA_DATOS, str(tmp_path / "nueva"))
    c = db.preparar(sembrar=False)
    try:
        assert _cambios(c) == []
        assert config.leer(c, "nivel_ritmo") == 4 and config.leer(c, "tope_dm_dia") == 300
        assert config.leer(c, "ritmo_1dic") is True
        db.preparar(sembrar=False).close()  # y al volver a arrancar, tampoco
        assert _cambios(c) == []
    finally:
        c.close()
