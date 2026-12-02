"""1 dic, errores del cliente (registro de administración):
- «El texto escrito en el chat no coincide (quedó «👉🏼https://…» y tenía que ser «salvaje! Ya vi tu comentario…»)»:
  el texto del privado tiene saltos de línea y en el chat de TikTok Mayús+Intro también ENVÍA. Quedaba solo la última
  línea y el primer párrafo salía suelto (hasta 6 veces por persona). Ahora un salto de línea se escribe como un
  espacio: no se pulsa nunca Intro mientras se escribe (arreglo 1).
- «bucle: Locator.scroll_into_view_if_needed: Element is not attached to the DOM»: la lista de comentarios se redibuja
  mientras se baja por ella. Acercar el último comentario es solo una ayuda para bajar: si ya no está, se sigue
  (arreglo 2)."""

import random
from types import SimpleNamespace

from bot.pantallas import comun

TEXTO_CLIENTE = ("salvaje! Ya vi tu comentario en mi video. Aquí te paso la info; en cuanto la termines de ver, "
                 "mándame tu número para que mi equipo se ponga en contacto contigo de volada.\r\n\r\n"
                 "👉🏼https://academiasalvaje.com/vendedorsalvaje")


class ChatTikTok:
    """Como el chat real: Intro, con o sin Mayús, manda lo escrito y vacía el cuadro."""

    def __init__(self):
        self.cuadro, self.enviados, self.teclas = "", [], []

    def type(self, c):
        self.teclas.append(c)
        self.cuadro += c

    def press(self, tecla):
        self.teclas.append(tecla)
        if tecla.endswith("Enter"):
            self.enviados.append(self.cuadro)
            self.cuadro = ""

    def inner_text(self):
        return self.cuadro


def teclear(texto):
    chat = ChatTikTok()
    pagina = SimpleNamespace(keyboard=chat, wait_for_timeout=lambda ms: None)
    ctx = SimpleNamespace(pagina=pagina, rng=random.Random(0), tecleo_ms=(0, 0))
    comun.teclear(ctx, SimpleNamespace(click=lambda: None), texto)
    return chat


def test_el_texto_con_saltos_de_linea_no_sale_a_medias():
    chat = teclear(TEXTO_CLIENTE)
    assert chat.enviados == []  # nada salió mientras se escribía
    assert not any(t.endswith("Enter") for t in chat.teclas)
    assert comun.escrito_bien(chat, TEXTO_CLIENTE)  # el cuadro tiene el texto entero
    assert "de volada. 👉🏼https://academiasalvaje.com/vendedorsalvaje" in chat.cuadro


def test_cada_salto_de_linea_queda_como_un_solo_espacio():
    assert teclear("Hola\n\n\nMira  esto\r\ny esto").cuadro == "Hola Mira  esto y esto"


class Redibujado:
    def scroll_into_view_if_needed(self, timeout=None):
        raise Exception("Locator.scroll_into_view_if_needed: Element is not attached to the DOM")


def test_acercar_un_comentario_que_ya_no_esta_no_rompe_la_vuelta():
    comun.acercar(Redibujado())  # no lanza
