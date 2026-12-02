"""Recorrido completo con CUENTA DE EMPRESA (30 nov: la del cliente lo es). Piezas REALES (Chrome + PantallasTikTok +
DetectorTikTok + Bucle + ejecutor + bandeja + freno + ritmo) contra el «TikTok falso» en modo empresa: /messages
lleva al Centro para empresas (/business-suite), como con la cuenta real. Antes el bot se paraba en la primera vuelta
(al comprobar la sesión) con el correo «la cuenta es de empresa». Sin red y sin TikTok real."""

import random

import pytest

from bot import alertas, config, instalador, navegador, textos
from bot.bucle import Bucle
from bot.detector import DetectorTikTok
from bot.pantallas.tiktok import PantallasTikTok
from conftest import AHORA
from falso_tiktok import FalsoTikTok, Persona
from test_recorrido_completo import LANDING, TERMINADOS, comentar, correr, estados, privados, todos_terminados

pytestmark = pytest.mark.skipif(not instalador.hay_chrome(), reason="Chrome no está instalado")


@pytest.fixture
def mundo(conn, monkeypatch):
    config.guardar(conn, "modo_prueba", False)
    config.guardar(conn, "modo_publica", "todos")
    config.guardar(conn, "landing", LANDING)
    config.guardar(conn, "velocidad_tecleo_ms", [1, 3])
    config.guardar(conn, "bienvenida_seguidores", False)  # el TikTok falso no tiene panel de notificaciones
    textos.sembrar(conn)
    correos = []
    monkeypatch.setattr(alertas, "enviar_alerta", lambda _c, alerta, _a: correos.append(alerta) or True)
    falso = FalsoTikTok(empresa=True, personas={
        "ana": Persona("ana", "7001", "Ana López"),
        "beto": Persona("beto", "7002", "Beto"),
        "carla": Persona("carla", "7003", "Carla", nueva=True),
        "dani": Persona("dani", "7004", "Dani", mensajes="cerrados"),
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


def modo(conn):
    return conn.execute("SELECT modo FROM estado_bot").fetchone()["modo"]


def urgentes(correos):
    return [c.asunto for c in correos if c.tipo == "necesita_persona"]


def test_entra_con_la_cuenta_de_empresa_y_no_se_para(mundo):
    """El fallo del cliente: la primera vuelta comprobaba la sesión en /messages → Centro para empresas → parado."""
    conn, falso, bucle, correos = mundo
    bucle.vuelta(AHORA)
    assert modo(conn) not in ("parado_revision", "sesion_cerrada", "sin_cuenta"), modo(conn)
    assert config.leer(conn, "cuenta_empresa") is True
    assert urgentes(correos) == []
    assert conn.execute("SELECT COUNT(*) FROM eventos WHERE tipo = 'cuenta_empresa_detectada'").fetchone()[0] == 1


def test_instalacion_nueva_con_cuenta_de_empresa_la_cuenta_se_conecta_sola(mundo):
    conn, _falso, bucle, correos = mundo
    config.guardar(conn, "cuenta", "")
    bucle.vuelta(AHORA)
    assert config.leer(conn, "cuenta") == "academia"
    assert modo(conn) != "sin_cuenta" and urgentes(correos) == []


def test_con_cuenta_de_empresa_cada_persona_recibe_su_privado_una_vez_y_respuesta_publica(mundo):
    conn, falso, bucle, correos = mundo
    hace = AHORA.replace(minute=0)
    comentar(falso, "r1", "c1", "ana", "Me interesa", hace)
    comentar(falso, "r1", "c2", "beto", "Info porfa", hace.replace(second=20))
    comentar(falso, "r1", "c3", "carla", "Quiero saber más", hace.replace(second=40))  # chat nuevo (cabecera «@»)
    comentar(falso, "r1", "c4", "ana", "Hola??", hace.replace(second=50))  # ana otra vez: un solo privado
    comentar(falso, "r1", "c5", "dani", "Info", hace.replace(second=55))  # privados cerrados
    correr(bucle, AHORA, todos_terminados(conn))

    guardados = privados(falso)
    assert set(guardados) == {"7001", "7002", "7003"}, guardados
    assert all(len(v) == 1 and LANDING in v[0] for v in guardados.values()), guardados
    assert estados(conn)["c5"] == "completado_cerrado"
    assert len([p for p in falso.publicados if p.get("responde")]) >= 4
    assert urgentes(correos) == []
    # Todo por la escena de empresa: ningún /messages sin ella después de detectarla (salvo la primera, la que la detecta).
    sin_escena = [u for u in falso.visitas
                  if "/messages" in u and "scene=business" not in u and "/business-suite" not in u]
    assert len(sin_escena) <= 1, sin_escena
    assert not any("desde=perfil" in u for u in falso.visitas)  # nunca el botón «Mensaje» del perfil


def test_con_cuenta_de_empresa_en_modo_de_prueba_no_sale_nada(mundo):
    conn, falso, bucle, _ = mundo
    config.guardar(conn, "modo_prueba", True)
    comentar(falso, "r1", "c1", "ana", "Info", AHORA.replace(minute=0))
    correr(bucle, AHORA, lambda: estados(conn).get("c1") in TERMINADOS + ("simulado",) or bool(
        conn.execute("SELECT 1 FROM envios WHERE estado = 'simulado'").fetchone()))
    assert falso.enviados == [] and privados(falso) == {}


def test_1dic_si_tiktok_tampoco_deja_la_escena_de_empresa_no_se_para_y_responde_en_publico(mundo):
    """1 dic (decisión del usuario): si con la cuenta real la escena de empresa no sirviera, el bot ya no se para.
    No escribe a ciegas en el Centro para empresas: el privado cuenta como fallido, a la persona se le responde en
    público y sale un correo informativo para soporte (uno, aunque falle varias veces)."""
    conn, falso, bucle, correos = mundo
    falso.escena_bloqueada = True
    comentar(falso, "r1", "c1", "ana", "Info", AHORA.replace(minute=0))
    vistos = set()

    def terminado():
        vistos.add(modo(conn))
        return estados(conn).get("c1") in TERMINADOS

    correr(bucle, AHORA, terminado, max_minutos=6 * 60)
    assert not vistos & {"parado_revision", "frenado"}, vistos
    assert falso.enviados == [] and privados(falso) == {}
    assert any(p.get("responde") for p in falso.publicados)  # respondida en público
    assert [a for a in urgentes(correos) if "empresa" in a] == []
    assert len([c for c in correos if "empresa" in c.asunto]) == 1
    assert conn.execute("SELECT COUNT(*) FROM eventos WHERE tipo = 'cuenta_empresa'").fetchone()[0] >= 1
