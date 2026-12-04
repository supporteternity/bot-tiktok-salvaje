"""Recorrido completo con las piezas REALES (Chrome + PantallasTikTok + DetectorTikTok + Bucle + ejecutor + bandeja
+ freno + ritmo) contra el «TikTok falso», con el reloj simulado: alguien comenta un reel → el bot lo detecta →
le manda el privado (y comprueba que TikTok lo guardó) → le contesta en público. Sin red y sin TikTok real.
Pedido del usuario (28 nov): «que cuando alguien comente un reel se le envíe el mensaje directo… sin bugs»."""

import random
from datetime import timedelta

import pytest

from bot import alertas, config, instalador, navegador, textos
from bot.bucle import Bucle
from bot.detector import DetectorTikTok
from bot.pantallas.tiktok import PantallasTikTok
from conftest import AHORA, meter_comentario
from falso_tiktok import Comentario, FalsoTikTok, Persona

pytestmark = pytest.mark.skipif(not instalador.hay_chrome(), reason="Chrome no está instalado")

LANDING = "https://academia.com/clase"


def _epoch(t):
    return int(t.timestamp())


@pytest.fixture
def mundo(conn, monkeypatch):
    """La base como la del cliente (textos del instructivo, modo real, respuesta pública a todos) y un TikTok falso."""
    config.guardar(conn, "modo_prueba", False)
    config.guardar(conn, "modo_publica", "todos")
    config.guardar(conn, "landing", LANDING)
    config.guardar(conn, "velocidad_tecleo_ms", [1, 3])
    config.guardar(conn, "bienvenida_seguidores", False)  # el TikTok falso no tiene panel de notificaciones
    textos.sembrar(conn)
    correos = []
    monkeypatch.setattr(alertas, "enviar_alerta", lambda _c, alerta, _a: correos.append(alerta) or True)
    falso = FalsoTikTok(personas={
        "ana": Persona("ana", "7001", "Ana López"),
        "beto": Persona("beto", "7002", "Beto"),
        "carla": Persona("carla", "7003", "Carla", nueva=True),
        "dani": Persona("dani", "7004", "Dani", mensajes="cerrados"),
        "eva": Persona("eva", "7005", "Eva", nueva=True),
    })
    nav = navegador.Navegador(visible=False).abrir()
    falso.instalar(nav.contexto)
    pantallas = PantallasTikTok(nav, conn, random.Random(3), carga_ms=5_000, elemento_ms=2_000, verificar_ms=2_000,
                                asentar_ms=100)
    bucle = Bucle(conn, pantallas, DetectorTikTok(conn, pantallas), random.Random(3))
    try:
        yield conn, falso, bucle, correos
    finally:
        nav.cerrar()


def comentar(falso, reel, cid, usuario, texto, cuando):
    falso.reels.setdefault(reel, []).append(Comentario(cid, usuario, texto, create_time=_epoch(cuando)))


def correr(bucle, desde, hasta_que, max_minutos=240):
    """Da vueltas con el reloj simulado (cada vuelta avanza lo que el bot pide esperar) hasta que se cumple
    `hasta_que()` o pasan `max_minutos` simulados. Devuelve la hora simulada final."""
    t = desde
    fin = desde + timedelta(minutes=max_minutos)
    while t < fin:
        espera = bucle.vuelta(t)
        if hasta_que():
            return t
        t += timedelta(seconds=max(espera, 1))
    raise AssertionError(f"No terminó en {max_minutos} min simulados")


def estados(conn):
    return dict(conn.execute("SELECT id, estado FROM comentarios").fetchall())


def privados(falso):
    """user_id → textos de los privados que TikTok GUARDÓ (lo que de verdad le llega a la persona)."""
    return {p.user_id: list(p.guardados) for p in falso.personas.values() if p.guardados}


TERMINADOS = ("completado", "completado_cerrado", "completado_recordatorio", "saltado_contactado", "saltado_propio",
              "saltado_no_disponible", "saltado_ofensivo", "caducado")


def todos_terminados(conn):
    return lambda: all(e in TERMINADOS for e in estados(conn).values()) and estados(conn)


# ------------------------------------------------------------------ el caso principal


def test_cada_persona_que_comenta_recibe_su_privado_una_sola_vez_y_respuesta_publica(mundo):
    conn, falso, bucle, correos = mundo
    hace = AHORA - timedelta(minutes=3)
    comentar(falso, "r1", "c1", "ana", "Me interesa", hace)
    comentar(falso, "r1", "c2", "beto", "Info porfa", hace + timedelta(seconds=20))
    comentar(falso, "r1", "c3", "carla", "Quiero saber más", hace + timedelta(seconds=40))
    comentar(falso, "r1", "c4", "ana", "Hola??", hace + timedelta(seconds=60))  # ana otra vez: un solo privado
    correr(bucle, AHORA, todos_terminados(conn))

    guardados = privados(falso)
    assert set(guardados) == {"7001", "7002", "7003"}
    assert all(len(v) == 1 and LANDING in v[0] for v in guardados.values()), guardados
    assert estados(conn)["c4"] in ("saltado_contactado", "completado_recordatorio")
    # Una respuesta pública por comentario atendido (c4: como mucho el recordatorio, nunca un segundo privado).
    respuestas = [p for p in falso.publicados if p.get("responde")]
    assert len(respuestas) >= 3
    assert not [c for c in correos if c.tipo == "necesita_persona"], [c.asunto for c in correos]


def test_quien_tiene_los_privados_cerrados_recibe_la_respuesta_publica_alternativa(mundo):
    conn, falso, bucle, _ = mundo
    comentar(falso, "r1", "c1", "dani", "Info", AHORA - timedelta(minutes=2))
    correr(bucle, AHORA, todos_terminados(conn))
    assert estados(conn)["c1"] == "completado_cerrado"
    assert "7004" not in privados(falso)
    alt = textos_activos(conn, "respuesta_alt")
    assert any(p.get("texto") in alt for p in falso.publicados), falso.publicados


def test_quien_ya_nos_habia_escrito_una_solicitud_recibe_el_privado(mundo):
    """Comenta alguien que antes escribió por privado sin seguirse (solicitud sin aceptar): se acepta y se escribe."""
    conn, falso, bucle, _ = mundo
    falso.solicitudes = {"eva": "hola"}
    comentar(falso, "r1", "c1", "eva", "Me interesa", AHORA - timedelta(minutes=2))
    correr(bucle, AHORA, todos_terminados(conn))
    assert len(privados(falso).get("7005", [])) == 1 and "eva" in falso.aceptadas
    assert falso.pulsados_mal == []


def test_comentarios_que_llegan_mientras_trabaja_tambien_se_atienden(mundo):
    conn, falso, bucle, _ = mundo
    comentar(falso, "r1", "c1", "ana", "Info", AHORA - timedelta(minutes=2))
    t = correr(bucle, AHORA, todos_terminados(conn))
    comentar(falso, "r2", "c2", "beto", "Yo también", t + timedelta(minutes=1))
    correr(bucle, t + timedelta(minutes=2), lambda: estados(conn).get("c2") in TERMINADOS)
    assert set(privados(falso)) == {"7001", "7002"}


def test_si_tiktok_no_deja_pasar_los_privados_se_invita_en_publico_sin_pausa(mundo):
    conn, falso, bucle, correos = mundo
    for i, u in enumerate(("ana", "beto", "carla", "eva")):
        falso.personas[u].mensajes = "bloqueado"
        comentar(falso, "r1", f"c{i}", u, "Info", AHORA - timedelta(minutes=5 - i))
    correr(bucle, AHORA, todos_terminados(conn))
    assert privados(falso) == {}
    # 1 dic: un rechazo 7195 («para proteger nuestra comunidad») ya no pausa los privados: se intentan todos.
    assert len(falso.enviados) == 4
    assert all(e == "completado_cerrado" for e in estados(conn).values())  # todos reciben la invitación pública
    assert not [c for c in correos if "pausa" in c.asunto]
    assert conn.execute("SELECT COUNT(*) FROM eventos WHERE tipo = 'privado_rechazado'").fetchone()[0] == 4


def textos_activos(conn, tipo):
    return {f[0] for f in conn.execute("SELECT contenido FROM textos WHERE tipo = ? AND activo = 1", (tipo,))}


# ------------------------------------------------------------------ casos difíciles


def test_muchas_personas_a_la_vez_cada_una_una_vez(mundo):
    """15 personas comentan casi a la vez (en dos reels): todas reciben su privado, una sola vez, y en orden."""
    conn, falso, bucle, correos = mundo
    for i in range(15):
        u = f"p{i:02d}"
        falso.personas[u] = Persona(u, str(8000 + i), f"Persona {i}", nueva=bool(i % 2))
        comentar(falso, f"r{i % 2}", f"c{i:02d}", u, "Info", AHORA - timedelta(minutes=10) + timedelta(seconds=i))
    correr(bucle, AHORA, todos_terminados(conn), max_minutos=600)
    guardados = privados(falso)
    assert len(guardados) == 15 and all(len(v) == 1 for v in guardados.values())
    assert len(falso.enviados) == 15  # ni un envío repetido
    assert not [c for c in correos if c.tipo == "necesita_persona"], [c.asunto for c in correos]


def test_corte_del_bot_a_mitad_del_envio_no_repite_el_mensaje(mundo, conn):
    """El bot se cerró justo después de pulsar enviar (comentario en «dm_enviando»; TikTok sí guardó el mensaje):
    al volver lo comprueba en el chat y no lo manda otra vez."""
    _, falso, bucle, _ = mundo
    meter_comentario(conn, "c1", "ana", estado="dm_enviando", user_id="7001")
    falso.personas["ana"].guardados.append("Hola de antes, mira https://academia.com/clase")
    # 3 dic: c1 no está en el TikTok simulado. Antes, «Studio no lo tiene» lo daba por borrado al momento; ahora se
    # vuelve a mirar más tarde y en el reel antes de rendirse, así que se espera solo a que salga de «dm_enviando».
    correr(bucle, AHORA, lambda: estados(conn)["c1"] != "dm_enviando")
    assert falso.enviados == [] and len(privados(falso)["7001"]) == 1
    assert estados(conn)["c1"] in ("completado", "resp_pendiente")


def test_corte_antes_de_que_tiktok_lo_guardara_queda_para_revisar_sin_repetir(mundo, conn):
    """Si tras el corte no se ve el mensaje, no se reenvía a ciegas (podría llegar dos veces). Auditoría 29 nov #7: el
    chat abrió y no hay nada nuestro, así que se le invita en público a escribir (D47) en vez de quedar «dudoso»."""
    _, falso, bucle, _ = mundo
    meter_comentario(conn, "c1", "ana", estado="dm_enviando", user_id="7001")
    correr(bucle, AHORA, lambda: estados(conn)["c1"] != "dm_enviando")
    assert falso.enviados == [] and estados(conn)["c1"] == "alt_pendiente"


def _modos(bucle, conn):
    """Envuelve `vuelta` para apuntar el modo del bot tras cada vuelta."""
    vistos, original = [], bucle.vuelta

    def vuelta(t):
        espera = original(t)
        vistos.append(conn.execute("SELECT modo FROM estado_bot").fetchone()[0])
        return espera

    bucle.vuelta = vuelta
    return vistos


def test_aviso_de_ir_demasiado_rapido_no_frena_y_sigue_con_los_demas(mundo):
    """1 dic (decisión del usuario): el aviso bajo el privado de ana queda en el registro y llega un correo informativo,
    pero el bot no se frena: a beto le escribe en su turno y a ana no se le repite el privado."""
    conn, falso, bucle, correos = mundo
    falso.personas["ana"].mensajes = "no_entrega"
    falso.personas["ana"].aviso_texto = "You are sending messages too fast. Take a rest."
    comentar(falso, "r1", "c1", "ana", "Info", AHORA - timedelta(minutes=3))
    comentar(falso, "r1", "c2", "beto", "Info", AHORA - timedelta(minutes=2))
    modos = _modos(bucle, conn)
    correr(bucle, AHORA, lambda: estados(conn).get("c2") in TERMINADOS and estados(conn).get("c1") in TERMINADOS)
    assert "frenado" not in modos and "parado_revision" not in modos
    assert len(privados(falso).get("7002", [])) == 1
    assert [x["u"] for x in falso.enviados].count("7001") == 1  # a ana no se le repite
    avisos = [c for c in correos if c.tipo == "aviso"]
    assert len(avisos) == 1 and "sigue trabajando" in avisos[0].asunto
    assert conn.execute("SELECT COUNT(*) FROM eventos WHERE tipo = 'aviso_tiktok'").fetchone()[0] >= 1


def test_cuenta_que_no_existe_y_comentario_de_la_propia_cuenta_se_saltan(mundo):
    conn, falso, bucle, _ = mundo
    comentar(falso, "r1", "c1", "borrada", "Info", AHORA - timedelta(minutes=3))  # no está en personas: no existe
    comentar(falso, "r1", "c2", "academia", "Escríbenos!", AHORA - timedelta(minutes=2))  # la propia cuenta
    comentar(falso, "r1", "c3", "beto", "Info", AHORA - timedelta(minutes=1))
    correr(bucle, AHORA, todos_terminados(conn))
    e = estados(conn)
    assert (e["c1"], e["c2"]) == ("saltado_no_disponible", "saltado_propio")
    assert set(privados(falso)) == {"7002"}


def test_comentario_durante_el_descanso_nocturno_se_atiende_al_acabar(mundo):
    conn, falso, bucle, _ = mundo
    ini, fin = bucle.ritmo.descanso_diario(AHORA + timedelta(days=1))
    comentar(falso, "r1", "c1", "ana", "Info", ini + timedelta(minutes=5))
    t = correr(bucle, ini + timedelta(minutes=10), todos_terminados(conn), max_minutos=60 * 8)
    assert t >= fin and len(privados(falso)["7001"]) == 1


def test_aviso_que_el_bot_no_conoce_no_lo_para_y_no_repite_el_mensaje(mundo):
    """D67 lo paraba hasta que una persona lo mirara. 1 dic (decisión del usuario): sigue trabajando; el aviso queda en
    el registro con captura y llega un correo informativo. A ana no se le repite el privado (no le llegó: se la
    invita en público, D47) y beto recibe el suyo."""
    conn, falso, bucle, correos = mundo
    falso.personas["ana"].mensajes = "no_entrega"
    falso.personas["ana"].aviso_texto = "Algo nuevo que TikTok nunca había dicho"
    comentar(falso, "r1", "c1", "ana", "Info", AHORA - timedelta(minutes=3))
    comentar(falso, "r1", "c2", "beto", "Info", AHORA - timedelta(minutes=2))
    modos = _modos(bucle, conn)
    correr(bucle, AHORA, lambda: estados(conn).get("c2") in TERMINADOS and estados(conn).get("c1") in TERMINADOS)
    assert "parado_revision" not in modos and "frenado" not in modos
    aviso = [c for c in correos if c.tipo == "aviso"]
    assert len(aviso) == 1 and aviso[0].captura
    assert not [c for c in correos if c.tipo == "necesita_persona"]
    assert [x["u"] for x in falso.enviados] == ["7001", "7002"]  # a ana no se le repite
    assert estados(conn)["c1"] in ("completado_cerrado", "completado")
    assert len(privados(falso)["7002"]) == 1
    ev = conn.execute("SELECT detalle, captura FROM eventos WHERE tipo = 'aviso_tiktok'").fetchone()
    assert ev["detalle"].startswith("aviso_chat: ") and ev["captura"]
