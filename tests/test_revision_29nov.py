"""Revisión completa del 29 nov: un test por cada fallo encontrado y arreglado."""

import random
from datetime import timedelta
from types import SimpleNamespace

import pytest

from bot import alertas, config, ejecutor
from bot.freno import Alerta, Freno
from bot.pantallas import AvisoTikTok, comun, vigia
from bot.ritmo import iso
from conftest import AHORA, meter_comentario
from test_alertas import correo  # noqa: F401 — fixture del correo falso
from test_estados import PantallasFalsas, RitmoLibre
from test_fiabilidad_d68 import Red, poner_textos
from test_panel import cliente  # noqa: F401 — fixture del panel con sesión iniciada


def modo(conn):
    return conn.execute("SELECT modo FROM estado_bot WHERE id = 1").fetchone()[0]


# ------------------------------------------------------------------ mensajes y textos


def test_un_salto_de_linea_del_panel_nunca_se_teclea_como_intro():
    """El navegador manda «\\r\\n»; teclear «\\r» es pulsar Intro y mandaría el mensaje a medias."""
    teclas = []
    teclado = SimpleNamespace(type=lambda c: teclas.append(c), press=lambda k: teclas.append(k))
    pagina = SimpleNamespace(keyboard=teclado, wait_for_timeout=lambda ms: None)
    ctx = SimpleNamespace(pagina=pagina, rng=random.Random(0), tecleo_ms=(0, 0))
    comun.teclear(ctx, SimpleNamespace(click=lambda: None), "Hola Ana\r\nMira esto\ry esto")
    assert "\r" not in teclas and "\n" not in teclas
    assert not any(t.endswith("Enter") for t in teclas)  # 1 dic: Mayús+Intro también envía en TikTok
    assert "".join(teclas) == "Hola Ana Mira esto y esto"


def test_el_panel_guarda_los_textos_sin_retorno_de_carro(cliente, conn):  # noqa: F811
    cliente.post("/textos/nuevo", data={"tipo": "dm", "contenido": "Hola {nombre}\r\nMira {landing}"})
    contenido = conn.execute("SELECT contenido FROM textos WHERE tipo = 'dm' ORDER BY id DESC").fetchone()[0]
    assert contenido == "Hola {nombre}\nMira {landing}"


def test_recordatorio_sin_textos_no_bloquea_a_los_demas(conn):
    poner_textos(conn)  # hay textos de dm/respuesta, pero ninguno de «recordatorio»
    p = PantallasFalsas()
    ej = ejecutor.Ejecutor(conn, p, RitmoLibre(), Freno(conn), random.Random(0))
    meter_comentario(conn, "c1", "ana", estado="rec_pendiente", hace_min=30)
    with conn:
        conn.execute("UPDATE contactos SET etapa = 'B' WHERE user_id = 'u:ana'")
    meter_comentario(conn, "c2", "luis")
    for _ in range(6):
        paso = ej.paso(AHORA)
        assert paso.problema is None
        if not paso.trabajo:
            break
    assert conn.execute("SELECT estado FROM comentarios WHERE id = 'c1'").fetchone()[0] == "saltado_contactado"
    assert [u for u, *_ in p.envios] == ["luis"]


def test_corte_de_internet_al_recuperar_un_envio_no_lo_deja_en_dudoso(conn):
    poner_textos(conn)
    p = PantallasFalsas(ya_enviado=None)  # no se pudo abrir el chat para mirar
    ej = ejecutor.Ejecutor(conn, p, RitmoLibre(), Freno(conn, Red(hay=False)), random.Random(0))
    meter_comentario(conn, "c1", "ana", estado="dm_enviando")
    ej.paso(AHORA)
    assert conn.execute("SELECT estado FROM comentarios WHERE id = 'c1'").fetchone()[0] == "dm_enviando"
    assert modo(conn) == "sin_internet" and p.envios == []


# ------------------------------------------------------------------ freno y apagar


def test_apagar_y_encender_no_se_salta_un_freno_de_tiktok(cliente, conn, monkeypatch):  # noqa: F811
    from bot import instalador

    monkeypatch.setattr(instalador, "servicio_instalado", lambda nombre: False)
    Freno(conn).aviso("captcha", "puzle", None, AHORA)
    assert modo(conn) == "parado_revision"
    cliente.post("/apagar")
    assert "Apagado" in cliente.get("/").text  # lo que se ve: apagado
    cliente.post("/encender")
    assert modo(conn) == "parado_revision"  # el captcha sigue esperando a una persona
    assert Freno(conn).estado(AHORA).modo == "parado_revision"


def test_falsa_alarma_no_deshace_un_aviso_real_si_lo_ultimo_fue_una_pausa_por_errores(conn):
    """1 dic: ni un aviso ni los errores frenan ya; el freno y la pausa viejos se ponen a mano, como los dejaba una
    versión anterior (5 errores seguidos → `pausa_errores` y modo `frenado` 30 min)."""
    f = Freno(conn)
    hace = iso(AHORA - timedelta(days=2))
    with conn:
        conn.execute("INSERT INTO eventos (tipo, detalle, creado_en) VALUES ('aviso_tiktok', 'aviso real', ?)", (hace,))
        conn.execute("INSERT INTO eventos (tipo, detalle, creado_en) VALUES ('freno', 'x · nivel previo 2', ?)", (hace,))
    f.reanudar_manual(AHORA - timedelta(days=2))
    with conn:
        conn.execute("INSERT INTO eventos (tipo, detalle, creado_en) VALUES ('pausa_errores', 'fallo 4', ?)", (iso(AHORA),))
        conn.execute("UPDATE estado_bot SET modo = 'frenado', frenado_hasta = ? WHERE id = 1",
                     (iso(AHORA + timedelta(minutes=30)),))
    assert modo(conn) == "frenado"
    assert f.quitar_falsa_alarma(AHORA) is False
    assert conn.execute("SELECT COUNT(*) FROM eventos WHERE tipo = 'aviso_tiktok'").fetchone()[0] == 1


# ------------------------------------------------------------------ correos


def test_alerta_de_parada_que_no_sale_se_reintenta_hasta_que_sale(conn, correo):  # noqa: F811
    with conn:  # el correo falló hace 5 min (p. ej. sin wifi): las alertas esperan 15 min
        conn.execute("INSERT INTO eventos (tipo, detalle, creado_en) VALUES ('alerta_fallida', 'x', ?)",
                     (iso(AHORA - timedelta(minutes=5)),))
        conn.execute("UPDATE estado_bot SET modo = 'parado_revision' WHERE id = 1")
    alerta = Alerta("necesita_persona", "Te necesita: TikTok pide un captcha", "Resuélvelo y pulsa Reanudar")
    assert alertas.enviar_alerta(conn, alerta, AHORA) is False and correo == []
    assert alertas.reintentar_pendientes(conn, AHORA + timedelta(minutes=5)) is False  # aún en la espera tras el fallo
    assert alertas.reintentar_pendientes(conn, AHORA + timedelta(minutes=20)) is True
    assert [m["Subject"] for m in correo] == ["Te necesita: TikTok pide un captcha"]
    assert alertas.reintentar_pendientes(conn, AHORA + timedelta(minutes=21)) is False  # una sola vez


def test_alerta_pendiente_no_se_manda_si_ya_reanudaron(conn, correo):  # noqa: F811
    with conn:
        conn.execute("INSERT INTO eventos (tipo, detalle, creado_en) VALUES ('alerta_fallida', 'x', ?)",
                     (iso(AHORA - timedelta(minutes=5)),))
    alertas.enviar_alerta(conn, Alerta("necesita_persona", "Te necesita: captcha", "x"), AHORA)
    Freno(conn).reanudar_manual(AHORA + timedelta(minutes=1))
    assert alertas.reintentar_pendientes(conn, AHORA + timedelta(minutes=20)) is False


def test_leads_para_excel_van_todos(cliente, conn):  # noqa: F811
    with conn:
        conn.executemany("INSERT INTO leads (user_id, usuario, telefono, creado_en) VALUES (?, ?, ?, ?)",
                         [(f"u{i}", f"persona{i}", f"+1801555{i:04d}", iso(AHORA - timedelta(minutes=i)))
                          for i in range(1005)])
    assert cliente.get("/leads.csv").text.count("+1801555") == 1005


# ------------------------------------------------------------------ navegador


def test_si_falla_la_captura_el_aviso_de_tiktok_se_lanza_igual(monkeypatch):
    monkeypatch.setattr(vigia, "analizar", lambda html, url, cuenta: ("captcha", "puzle"))

    def captura(nombre):
        raise TimeoutError("screenshot")

    nav = SimpleNamespace(pagina=SimpleNamespace(content=lambda: "<html>", url="https://www.tiktok.com/"),
                          captura=captura)
    with pytest.raises(AvisoTikTok) as e:
        vigia.revisar(nav, "academia")
    assert e.value.clase == "captcha" and e.value.captura is None


def test_pestana_caida_reinicia_el_bot(conn):
    from bot.pantallas.tiktok import NavegadorCerrado, PantallasTikTok

    oyentes = {}
    pagina = SimpleNamespace(on=lambda evento, f: oyentes.setdefault(evento, f), is_closed=lambda: False,
                             evaluate=lambda js: 1)
    p = PantallasTikTok(SimpleNamespace(pagina=pagina), conn)
    p.comprobar_navegador()  # todo bien
    oyentes["crash"](pagina)  # Chrome enseña la «carita triste»
    with pytest.raises(NavegadorCerrado):
        p.comprobar_navegador()


def test_alerta_por_apagado_no_cuenta_como_no_responde(conn, correo):  # noqa: F811
    config.guardar(conn, "apagado", True)
    with conn:
        conn.execute("UPDATE estado_bot SET modo = 'frenado', ultimo_latido = ?", (iso(AHORA - timedelta(hours=8)),))
    assert alertas.revisar_latido(conn, AHORA) is False
