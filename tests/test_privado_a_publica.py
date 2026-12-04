"""1 dic (decisión del usuario): «si TikTok no deja mandar el privado 3 veces (3 como máximo; antes 5), que se le conteste al
comentario diciéndole que envíe mensaje pidiendo la info. Que el bot no se frene por eso ni por ninguna razón».

El privado que no sale tras `intentos_dm_antes_de_publica` intentos pasa a la respuesta pública de privados cerrados
(texto «respuesta_alt», D47), con su propio ritmo y reintentos. Si esa también falla, `error_final`, sin frenar."""

from datetime import timedelta

import pytest

from bot import config, textos
from bot.pantallas import AvisoTikTok, ErrorPantalla, InfoPerfil
from bot.ritmo import Decision
from conftest import AHORA, meter_comentario
from test_estados import PantallasFalsas, RitmoLibre, entorno, estado, hasta_parar  # noqa: F401

ALT = "Síguenos y escríbenos ACADEMIA"


class PantallasQueFallan(PantallasFalsas):
    """Falla en varios sitios a la vez y, si se quiere, solo con ciertas personas."""

    def __init__(self):
        super().__init__()
        self.fallos: dict = {}  # donde -> excepción
        self.solo_con: set | None = None  # usuarios con los que falla el envío (None = todos)
        self._usuario = None

    def _quiza_fallar(self, donde):
        if donde in self.fallos and (donde != "envio" or self.solo_con is None or self._usuario in self.solo_con):
            raise self.fallos[donde]

    def enviar_dm(self, usuario, texto, simulado, solo_si_nuevo=False, user_id=None):
        self._usuario = usuario
        return super().enviar_dm(usuario, texto, simulado, solo_si_nuevo, user_id)


def aviso_sin_enviar(clase="restringido", detalle="Límite"):
    a = AvisoTikTok(clase, detalle)
    a.sin_enviar = True
    return a


def error_sin_enviar(detalle="no se pudo escribir"):
    e = ErrorPantalla(detalle)
    e.sin_enviar = True
    return e


def fila(conn, cid):
    return conn.execute("SELECT * FROM comentarios WHERE id = ?", (cid,)).fetchone()


def modo(conn):
    return conn.execute("SELECT modo FROM estado_bot").fetchone()[0]


def intentar(ej, veces, t=AHORA):
    """Un intento por vuelta, dejando pasar la espera de reintento (10/30/90 min) entre uno y otro."""
    for espera in (0, 10, 30, 90, 90)[:veces]:
        t += timedelta(minutes=espera, seconds=1)
        ej.paso(t)
    return t


@pytest.fixture
def con_fallos(entorno):  # noqa: F811
    conn, _, r, ej = entorno
    p = PantallasQueFallan()
    ej.pantallas = p
    return conn, p, r, ej


# ---------------------------------------------------------------- la clave de configuración


def test_clave_intentos_dm_antes_de_publica_por_defecto_3_y_entre_1_y_3(conn):
    assert config.leer(conn, "intentos_dm_antes_de_publica") == 3
    config.guardar(conn, "intentos_dm_antes_de_publica", 3)
    config.guardar(conn, "intentos_dm_antes_de_publica", 1)
    for malo in (0, 4, 5, "3", True):  # 1 dic: 3 como mucho (antes 5)
        with pytest.raises(config.ErrorConfig):
            config.guardar(conn, "intentos_dm_antes_de_publica", malo)


# ---------------------------------------------------------------- privado fallido → respuesta pública


def test_aviso_3_veces_en_el_privado_se_le_contesta_en_publico_con_el_texto_de_privados_cerrados(con_fallos):
    conn, p, r, ej = con_fallos
    p.fallos["envio"] = aviso_sin_enviar()
    meter_comentario(conn, "c1", "ana")
    t = intentar(ej, 2)
    assert estado(conn, "c1") == "error" and fila(conn, "c1")["intentos"] == 2
    t = intentar(ej, 1, t + timedelta(minutes=30))
    f = fila(conn, "c1")
    assert f["estado"] == "alt_pendiente" and f["intentos"] == 0
    assert "el privado falló 3 veces" in f["ultimo_error"] and "restringido" in f["ultimo_error"]
    k = conn.execute("SELECT contactado, resultado, etapa FROM contactos WHERE usuario = 'ana'").fetchone()
    assert (k["contactado"], k["resultado"], k["etapa"]) == (1, "dm_no_entregado", "A")
    evento = conn.execute("SELECT detalle FROM eventos WHERE tipo = 'privado_no_llego'").fetchone()[0]
    assert "@ana" in evento and "falló 3 veces" in evento and "público" in evento
    hasta_parar(ej, t)
    assert estado(conn, "c1") == "completado_cerrado"
    assert p.respuestas == [("c1", ALT, False)] and p.envios == []
    assert modo(conn) == "activo"


def test_un_5_guardado_antes_del_1dic_solo_insiste_3_veces(con_fallos):
    conn, p, r, ej = con_fallos
    with conn:  # el máximo de antes; ya no se puede guardar, pero puede estar en la base del cliente
        conn.execute("INSERT OR REPLACE INTO config (clave, valor, actualizado_en) "
                     "VALUES ('intentos_dm_antes_de_publica', '5', ?)", (AHORA.isoformat(),))
    p.fallos["envio"] = aviso_sin_enviar()
    meter_comentario(conn, "c1", "ana")
    t = intentar(ej, 2)
    assert estado(conn, "c1") == "error" and fila(conn, "c1")["intentos"] == 2
    intentar(ej, 1, t + timedelta(minutes=30))
    assert estado(conn, "c1") == "alt_pendiente" and "falló 3 veces" in fila(conn, "c1")["ultimo_error"]
    assert conn.execute("SELECT COUNT(*) FROM eventos WHERE tipo = 'aviso_tiktok'").fetchone()[0] == 3


def test_con_intentos_1_va_a_publica_al_primer_fallo(con_fallos):
    conn, p, r, ej = con_fallos
    config.guardar(conn, "intentos_dm_antes_de_publica", 1)
    p.fallos["envio"] = aviso_sin_enviar()
    meter_comentario(conn, "c1", "ana")
    ej.paso(AHORA)
    assert estado(conn, "c1") == "alt_pendiente" and "falló 1 vez" in fila(conn, "c1")["ultimo_error"]


def test_cuenta_de_empresa_sin_mensajes_acaba_en_publica_sin_parar_al_bot(con_fallos):
    """1 dic: `Freno.aviso("cuenta_empresa")` devuelve «activo» (lo cambia freno.py); se trata como cualquier aviso."""
    conn, p, r, ej = con_fallos
    p.fallos["envio"] = aviso_sin_enviar("cuenta_empresa", "Centro para empresas")
    meter_comentario(conn, "c1", "ana")
    t = intentar(ej, 3)
    hasta_parar(ej, t)
    assert modo(conn) == "activo"
    assert estado(conn, "c1") == "completado_cerrado" and p.respuestas == [("c1", ALT, False)]


@pytest.mark.parametrize("donde", ["perfil", "envio"])
def test_error_tecnico_repetido_en_el_privado_acaba_en_publica(con_fallos, donde):
    conn, p, r, ej = con_fallos
    p.fallos[donde] = error_sin_enviar("no se encontró la caja de texto")
    meter_comentario(conn, "c1", "ana")
    t = intentar(ej, 3)
    hasta_parar(ej, t)
    assert estado(conn, "c1") == "completado_cerrado" and p.respuestas == [("c1", ALT, False)]
    assert p.envios == []


def test_ofensivo_cuyo_privado_falla_no_se_publica(con_fallos):
    conn, p, r, ej = con_fallos
    p.fallos["envio"] = aviso_sin_enviar()
    meter_comentario(conn, "c1", "ana", texto="eres un idiota")
    t = intentar(ej, 3)
    hasta_parar(ej, t)
    assert estado(conn, "c1") == "completado_cerrado" and p.respuestas == []  # D3: nunca en público


def test_si_la_publica_tambien_falla_error_final_sin_frenar(con_fallos):
    conn, p, r, ej = con_fallos
    p.fallos["envio"] = aviso_sin_enviar()
    p.fallos["respuesta"] = AvisoTikTok("demasiado_rapido", "Vas muy rápido")
    meter_comentario(conn, "c1", "ana")
    t = intentar(ej, 3)
    assert estado(conn, "c1") == "alt_pendiente"
    # 3 dic: un aviso de TikTok en la respuesta pública es pasajero: se aplaza (15 min … 12 h) sin gastar intentos
    # y, pasado ~1 día, se deja con un evento para el dueño.
    for _ in range(9 * 24):
        t += timedelta(minutes=10)
        hasta_parar(ej, t)
    f = fila(conn, "c1")
    assert f["estado"] == "error_final" and f["intentos"] == 0 and "demasiado_rapido" in f["ultimo_error"]
    assert conn.execute("SELECT COUNT(*) FROM eventos WHERE tipo = 'error' AND detalle LIKE "
                        "'%se queda sin respuesta pública%'").fetchone()[0] == 1
    assert modo(conn) == "activo"
    # y el bot sigue con los demás
    p.fallos.clear()
    meter_comentario(conn, "c2", "bea")
    hasta_parar(ej, t + timedelta(days=1))
    assert estado(conn, "c2") == "completado" and [u for u, *_ in p.envios] == ["bea"]
    assert estado(conn, "c1") == "error_final"


def test_un_comentario_que_siempre_falla_no_bloquea_a_los_de_detras(con_fallos):
    conn, p, r, ej = con_fallos
    p.fallos["envio"], p.solo_con = aviso_sin_enviar(), {"ana"}
    meter_comentario(conn, "c1", "ana", hace_min=30)
    meter_comentario(conn, "c2", "bea", hace_min=20)
    meter_comentario(conn, "c3", "caro", hace_min=10)
    hasta_parar(ej, AHORA)
    assert estado(conn, "c1") == "error"
    assert estado(conn, "c2") == "completado" and estado(conn, "c3") == "completado"
    assert [u for u, *_ in p.envios] == ["bea", "caro"]


def test_la_persona_se_atiende_una_vez_aunque_comente_varias_veces(con_fallos):
    conn, p, r, ej = con_fallos
    config.guardar(conn, "recordatorio_cada_dias", 0)
    p.fallos["envio"] = aviso_sin_enviar()
    meter_comentario(conn, "c1", "ana", hace_min=30)
    meter_comentario(conn, "c2", "ana", hace_min=20)
    t = intentar(ej, 3)
    hasta_parar(ej, t)
    assert estado(conn, "c1") == "completado_cerrado" and estado(conn, "c2") == "saltado_contactado"
    assert p.respuestas == [("c1", ALT, False)]


# ---------------------------------------------------------------- nunca se reenvía un privado que pudo llegar


def test_privado_que_pudo_salir_nunca_se_reenvia(con_fallos):
    """D46: si falla DESPUÉS de pulsar enviar, no cuenta como intento: lo resuelve la recuperación, sin reenviar."""
    conn, p, r, ej = con_fallos
    p.fallos["envio"] = ErrorPantalla("se cerró la página tras pulsar enviar")  # sin `sin_enviar`
    meter_comentario(conn, "c1", "ana")
    ej.paso(AHORA)
    assert estado(conn, "c1") == "dm_enviando"
    p.fallos.clear()
    p.ya_enviado = None  # no se puede confirmar
    hasta_parar(ej, AHORA + timedelta(days=1))
    assert estado(conn, "c1") == "dudoso" and p.envios == []
    hasta_parar(ej, AHORA + timedelta(days=3))
    assert estado(conn, "c1") == "dudoso" and p.envios == [] and p.respuestas == []


def test_privado_dudoso_por_7195_va_a_publica_sin_reintentar(con_fallos):
    conn, p, r, ej = con_fallos
    p.envio = "bloqueado"
    meter_comentario(conn, "c1", "ana")
    hasta_parar(ej, AHORA)
    assert estado(conn, "c1") == "completado_cerrado" and len(p.envios) == 1
    hasta_parar(ej, AHORA + timedelta(days=1))
    assert len(p.envios) == 1


# ---------------------------------------------------------------- ritmo y cupos de la pública de reemplazo


class RitmoSinPublicas(RitmoLibre):
    def puede(self, tipo, ahora):
        if tipo == "respuesta_alt":
            return Decision(False, ahora + timedelta(minutes=7), "tope_resp_hora")
        return Decision(True)


def test_la_publica_de_reemplazo_respeta_el_ritmo_de_respuestas(con_fallos):
    conn, p, _, ej = con_fallos
    ej.ritmo = RitmoSinPublicas()
    config.guardar(conn, "intentos_dm_antes_de_publica", 1)
    p.fallos["envio"], p.solo_con = aviso_sin_enviar(), {"ana"}
    meter_comentario(conn, "c1", "ana", hace_min=30)
    meter_comentario(conn, "c2", "bea", hace_min=20)
    ej.paso(AHORA)
    assert estado(conn, "c1") == "alt_pendiente"
    hasta_parar(ej, AHORA)
    assert estado(conn, "c1") == "alt_pendiente" and p.respuestas == []  # espera su cupo…
    assert estado(conn, "c2") == "completado"  # …y la cola de privados sigue
    paso = ej.paso(AHORA)
    assert not paso.trabajo and paso.espera_hasta == AHORA + timedelta(minutes=7)


def test_sin_textos_de_respuesta_alt_la_publica_espera_y_la_cola_sigue(con_fallos):
    conn, p, r, ej = con_fallos
    with conn:
        conn.execute("UPDATE textos SET activo = 0 WHERE tipo = 'respuesta_alt'")
    p.perfiles["ana"] = InfoPerfil(existe=True, puede_mensaje=False)
    meter_comentario(conn, "c1", "ana", hace_min=30)
    meter_comentario(conn, "c2", "bea", hace_min=20)
    hasta_parar(ej, AHORA)
    assert estado(conn, "c1") == "alt_pendiente" and estado(conn, "c2") == "completado"
    paso = ej.paso(AHORA)
    assert not paso.trabajo and "respuesta_alt" in paso.problema


# ---------------------------------------------------------------- fallos inesperados del propio bot


def test_fallo_inesperado_con_un_comentario_no_atasca_la_cola(con_fallos, monkeypatch):
    conn, p, r, ej = con_fallos
    p.perfiles["ana"] = InfoPerfil(existe=True, puede_mensaje=False)
    meter_comentario(conn, "c1", "ana", hace_min=30)
    ej.paso(AHORA)
    assert estado(conn, "c1") == "alt_pendiente"

    def roto(*a, **k):
        raise RuntimeError("fallo del bot")

    monkeypatch.setattr(ej, "_responder", roto)
    for i in range(4):
        ej.paso(AHORA + timedelta(hours=3 * i))
    f = fila(conn, "c1")
    assert f["estado"] == "error_final" and "fallo del bot" in f["ultimo_error"]


def test_fallo_inesperado_con_un_envio_de_la_bandeja_se_reintenta_y_queda_en_el_registro(con_fallos, monkeypatch):
    conn, p, r, ej = con_fallos
    with conn:
        conn.execute("INSERT INTO contactos (user_id, usuario) VALUES ('u:ana', 'ana')")
        conn.execute("INSERT INTO envios (user_id, usuario, tipo, creado_en, listo_desde, actualizado_en) "
                     "VALUES ('u:ana', 'ana', 'dm', ?, ?, ?)", (AHORA.isoformat(),) * 3)
    real = textos.preparar

    def roto(conn_, tipo, *a, **k):
        if tipo == "dm":
            raise KeyError("campo")
        return real(conn_, tipo, *a, **k)

    monkeypatch.setattr(textos, "preparar", roto)
    t = AHORA
    for espera in (0, 10, 30):  # 1 dic: 3 intentos en total como mucho (antes 4)
        t += timedelta(minutes=espera, seconds=1)
        ej.paso(t)
    e = conn.execute("SELECT estado, intentos, ultimo_error FROM envios").fetchone()
    assert e["estado"] == "error_final" and e["intentos"] == 3 and "campo" in e["ultimo_error"]
    assert conn.execute("SELECT COUNT(*) FROM eventos WHERE tipo = 'error' AND detalle LIKE '%@ana%'").fetchone()[0] == 1
    assert modo(conn) == "activo"
