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


def test_si_tiktok_no_deja_pasar_los_privados_se_invita_en_publico_y_se_pausa(mundo):
    conn, falso, bucle, correos = mundo
    for i, u in enumerate(("ana", "beto", "carla", "eva")):
        falso.personas[u].mensajes = "bloqueado"
        comentar(falso, "r1", f"c{i}", u, "Info", AHORA - timedelta(minutes=5 - i))
    correr(bucle, AHORA, todos_terminados(conn))
    assert privados(falso) == {}
    # D50/D51: un rechazo 7195 («para proteger nuestra comunidad») pausa los privados YA: los demás no se intentan.
    assert len(falso.enviados) == 1
    assert all(e == "completado_cerrado" for e in estados(conn).values())  # todos reciben la invitación pública
    assert any("pausa de 1 h (aviso 1)" in c.asunto for c in correos)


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
    correr(bucle, AHORA, todos_terminados(conn))
    assert falso.enviados == [] and len(privados(falso)["7001"]) == 1
    assert estados(conn)["c1"] in ("completado", "resp_pendiente")


def test_corte_antes_de_que_tiktok_lo_guardara_queda_para_revisar_sin_repetir(mundo, conn):
    """Si tras el corte no se ve el mensaje, no se reenvía a ciegas (podría llegar dos veces). Auditoría 29 nov #7: el
    chat abrió y no hay nada nuestro, así que se le invita en público a escribir (D47) en vez de quedar «dudoso»."""
    _, falso, bucle, _ = mundo
    meter_comentario(conn, "c1", "ana", estado="dm_enviando", user_id="7001")
    correr(bucle, AHORA, lambda: estados(conn)["c1"] != "dm_enviando")
    assert falso.enviados == [] and estados(conn)["c1"] == "alt_pendiente"


def test_aviso_de_ir_demasiado_rapido_frena_y_despues_sigue_solo(mundo):
    conn, falso, bucle, correos = mundo
    falso.personas["ana"].mensajes = "no_entrega"
    falso.personas["ana"].aviso_texto = "You are sending messages too fast. Take a rest."
    comentar(falso, "r1", "c1", "ana", "Info", AHORA - timedelta(minutes=3))
    comentar(falso, "r1", "c2", "beto", "Info", AHORA - timedelta(minutes=2))
    t = correr(bucle, AHORA, lambda: conn.execute("SELECT modo FROM estado_bot").fetchone()[0] == "frenado")
    assert "beto" not in [x["u"] for x in falso.enviados if x["u"] == "7002"]
    falso.personas["ana"].mensajes = "abiertos"  # pasado el freno, TikTok ya deja escribir
    correr(bucle, t, lambda: estados(conn).get("c2") in TERMINADOS, max_minutos=60 * 50)
    assert len(privados(falso).get("7002", [])) == 1
    assert any("Frenado" in c.asunto for c in correos)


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


def test_aviso_que_el_bot_no_conoce_lo_para_hasta_que_una_persona_reanuda(mundo):
    """D67 (decisión del usuario): al primer aviso desconocido bajo un privado, el bot se para, avisa con captura y no
    escribe a nadie más; al pulsar «Reanudar» sigue con los demás sin repetir el mensaje del aviso."""
    conn, falso, bucle, correos = mundo
    falso.personas["ana"].mensajes = "no_entrega"
    falso.personas["ana"].aviso_texto = "Algo nuevo que TikTok nunca había dicho"
    comentar(falso, "r1", "c1", "ana", "Info", AHORA - timedelta(minutes=3))
    comentar(falso, "r1", "c2", "beto", "Info", AHORA - timedelta(minutes=2))
    modo = lambda: conn.execute("SELECT modo FROM estado_bot").fetchone()[0]  # noqa: E731
    t = correr(bucle, AHORA, lambda: modo() == "parado_revision")
    aviso = [c for c in correos if "no conoce" in c.asunto]
    assert aviso and aviso[0].tipo == "necesita_persona" and aviso[0].captura
    # Una hora parado: no escribe a beto.
    for i in range(60):
        bucle.vuelta(t + timedelta(minutes=i))
    assert [x["u"] for x in falso.enviados] == ["7001"] and modo() == "parado_revision"
    bucle.freno.reanudar_manual(t + timedelta(hours=1))  # la persona mira la captura y pulsa «Reanudar»
    correr(bucle, t + timedelta(hours=1), lambda: estados(conn).get("c2") in TERMINADOS)
    assert [x["u"] for x in falso.enviados] == ["7001", "7002"]  # a ana no se le repite
    # Su mensaje tenía el aviso: no le llegó. Auditoría 29 nov #7: como cualquier privado que no llegó (D47), se le
    # invita en público a escribir; el privado no se repite.
    assert estados(conn)["c1"] in ("alt_pendiente", "completado_cerrado", "completado")
    assert len(privados(falso)["7002"]) == 1
