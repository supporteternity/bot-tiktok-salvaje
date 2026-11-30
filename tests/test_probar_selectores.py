"""scripts/probar_selectores.py contra el «TikTok falso» (sin red): OK por selector y sin actuar nunca."""

import importlib.util
import random
import sys
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import pytest

from bot import instalador as instalador_bot
from bot import navegador
from bot.pantallas.tiktok import PantallasTikTok
from falso_tiktok import Comentario, FalsoTikTok, Persona

hay_chrome = instalador_bot.hay_chrome()  # Mac, Windows (Program Files / LOCALAPPDATA) y Linux
pytestmark = pytest.mark.skipif(not hay_chrome, reason="Chrome no está instalado")

_spec = importlib.util.spec_from_file_location(
    "probar_selectores", Path(__file__).resolve().parents[1] / "scripts" / "probar_selectores.py")
probar_selectores = importlib.util.module_from_spec(_spec)
sys.modules["probar_selectores"] = probar_selectores
_spec.loader.exec_module(probar_selectores)


def _correr(conn, falso, reel="r1", empresa=False):
    with navegador.Navegador(visible=False) as nav:
        falso.instalar(nav.contexto)
        pantallas = PantallasTikTok(nav, conn, random.Random(1), carga_ms=5_000, elemento_ms=1_500)
        filas = probar_selectores.probar(pantallas, "ana", reel, empresa)
        assert nav.pagina.url == "about:blank"
    return filas


def test_todo_ok_sin_actuar(conn):
    falso = FalsoTikTok(personas={"ana": Persona("ana", "111", "Ana", previos=1)})
    falso.reels["r1"] = [Comentario("c1", "ana", "hola")]
    filas = _correr(conn, falso)
    fallos = [(f.pagina, f.nombre) for f in filas if f.resultado == "FALLA"]
    assert fallos == []
    assert {f.nombre for f in filas if f.resultado == "SIN COMPROBAR"} >= {"chat_boton_enviar", "reel_opcion_fijar"}
    assert falso.enviados == [] and falso.publicados == []
    probar_selectores.imprimir(filas)


def test_selector_que_falta_sale_como_falla(conn):
    falso = FalsoTikTok(personas={"ana": Persona("ana", "111", "Ana", mensajes="cerrados")})
    filas = {f.nombre: f.resultado for f in _correr(conn, falso, reel=None)}
    assert filas["chat_editor"] == "FALLA" and filas["se puede escribir"] == "FALLA"
    assert filas["(todo el reel)"] == "SIN COMPROBAR"


def test_aviso_para_la_prueba(conn):
    falso = FalsoTikTok(sesion=None, personas={"ana": Persona("ana", "111")})
    filas = _correr(conn, falso)
    assert [f.resultado for f in filas] == ["AVISO"] and filas[0].nombre == "sesion_cerrada"


# ------------------------------------------------------------ cuenta de empresa (30 nov)

def _empresa(**kw):
    falso = FalsoTikTok(empresa=True, personas={"ana": Persona("ana", "111", "Ana", previos=1)}, **kw)
    falso.reels["r1"] = [Comentario("c1", "ana", "hola")]
    return falso


def _mensajes_sin_escena(falso):
    """Visitas a /messages SIN la escena de empresa (las que llevan al Centro para empresas)."""
    return [v for v in falso.visitas if urlparse(v).path.rstrip("/") == "/messages"
            and parse_qs(urlparse(v).query).get("scene") != ["business"]]


def test_empresa_se_detecta_sola(conn, capsys):
    falso = _empresa()
    filas = _correr(conn, falso)  # sin --empresa
    por_nombre = {(f.pagina, f.nombre): f for f in filas}
    assert "la cuenta es de empresa" in capsys.readouterr().out
    assert "Centro para empresas" in por_nombre[("bandeja", "/messages sin escena")].detalle
    assert por_nombre[("chat", "se puede escribir")].resultado == "OK"
    assert por_nombre[("chat", "sigue fuera del Centro")].resultado == "OK"
    assert por_nombre[("bandeja (empresa)", "sigue fuera del Centro")].resultado == "OK"
    assert por_nombre[("bandeja (empresa)", "bandeja_lista")].resultado == "OK"
    assert [(f.pagina, f.nombre) for f in filas if f.resultado in ("FALLA", "AVISO")] == []
    # El chat se abrió con el enlace de empresa, nunca con «Mensaje» del perfil.
    assert any("scene=business" in v and "u=111" in v for v in falso.visitas)
    assert not any("desde=perfil" in v for v in falso.visitas)
    assert falso.enviados == [] and falso.publicados == [] and falso.aceptadas == []


def test_empresa_explicita_solo_una_visita_sin_escena(conn):
    falso = _empresa()
    filas = _correr(conn, falso, empresa=True)
    assert [(f.pagina, f.nombre) for f in filas if f.resultado in ("FALLA", "AVISO")] == []
    sin_escena = _mensajes_sin_escena(falso)
    assert len(sin_escena) == 1  # solo la primera comprobación (¿lleva al Centro?)
    primera_mensajes = next(v for v in falso.visitas if urlparse(v).path.rstrip("/") == "/messages")
    assert primera_mensajes == sin_escena[0]
    assert falso.enviados == [] and falso.publicados == []


def test_empresa_con_escena_bloqueada_informa_falla(conn):
    falso = _empresa(escena_bloqueada=True)
    filas = _correr(conn, falso)  # no lanza
    por_nombre = {(f.pagina, f.nombre): f.resultado for f in filas}
    assert por_nombre[("chat", "abrir el chat (empresa)")] == "FALLA"
    assert por_nombre[("chat", "sigue fuera del Centro")] == "FALLA"
    assert por_nombre[("bandeja (empresa)", "sigue fuera del Centro")] == "FALLA"
    assert "AVISO" not in por_nombre.values()
    # Un fallo en el chat no aborta el informe: el reel y Studio se miran igual.
    assert por_nombre[("studio", "API de comentarios")] == "OK"
    assert por_nombre[("reel", "API de comentarios")] == "OK"
    assert falso.enviados == [] and falso.publicados == []


def test_captura_de_mensajes_sin_textos_de_la_persona(conn):
    privado = "Llamame al 600123456 soy Ana Secreta"
    falso = FalsoTikTok(empresa=True, personas={
        "ana": Persona("ana", "111", "Ana Secreta", previos=1, previos_texto=privado),
        "luis": Persona("luis", "222", "Luis Oculto")})
    _correr(conn, falso, reel=None, empresa=True)
    htmls = sorted(navegador.carpeta_capturas().glob("*calibrar-*.html"))
    nombres = " ".join(h.name for h in htmls)
    assert "chat-empresa" in nombres and "bandeja-empresa" in nombres
    for h in htmls:
        contenido = h.read_text(encoding="utf-8")
        for secreto in ("600123456", "Llamame", "Ana Secreta", "Luis Oculto", "/@ana", "/@luis", "@ana", "@luis",
                        "111", "222", "src=", "srcset", "url(http"):
            assert secreto not in contenido, (h.name, secreto)
    chat_html = next(h for h in htmls if "chat-empresa" in h.name).read_text(encoding="utf-8")
    # La estructura sí queda (para calibrar): data-e2e y el enlace a la cuenta propia.
    assert 'data-e2e="dm-new-chat-item"' in chat_html and 'href="/@academia"' in chat_html
    assert "<script" not in chat_html


def test_esqueleto_sin_usuarios_avatares_ni_template():
    """Auditoría M3: el esqueleto no deja @usuario, avatares (src/srcset/url() en style) ni <template>."""
    with navegador.Navegador(visible=False) as nav:
        nav.contexto.route("**/*", lambda ruta: ruta.abort())  # sin red: los avatares no se cargan
        nav.pagina.set_content(
            '<div data-e2e="dm-new-conversation-item" data-conv-id="0:1:7311:1" aria-selected="true">'
            '<a href="https://www.tiktok.com/@lead_secreto?lang=es"><img src="https://cdn.tiktok/avatar-lead.jpg"'
            ' srcset="https://cdn.tiktok/avatar-lead-2x.jpg 2x" alt="Lead Secreto"></a>'
            '<span style="background-image:url(https://cdn.tiktok/fondo-lead.jpg);color:red"></span>'
            '<a href="/@academia">yo</a><p data-e2e="dm-new-conversation-nickname">Lead Secreto</p>'
            '<template><p>Mi telefono 699111222</p></template><!-- lead_secreto --></div>')
        html = nav.pagina.evaluate(probar_selectores._ESQUELETO, "academia")
    for secreto in ("lead_secreto", "avatar-lead", "fondo-lead", "Lead Secreto", "699111222", "cdn.tiktok", "7311"):
        assert secreto not in html, secreto
    assert 'href="/@…"' in html and 'href="/@academia"' in html
    assert 'data-e2e="dm-new-conversation-item"' in html and 'aria-selected="true"' in html
    assert "<template" not in html and "src=" not in html and "srcset" not in html
