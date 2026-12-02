"""Calibración (B1): abre las pantallas de TikTok con el Chrome del bot y dice OK / FALLA por selector.

NO actúa: no escribe, no envía, no publica, no fija. Solo navega y mira (abrir el chat = pulsar «Mensaje», o
con cuenta de empresa, el enlace directo con la escena de empresa).
El vigía revisa cada página: si sale un aviso, captcha o verificación, la prueba se para y lo dice (es una
prueba a mano: mejor mirarlo antes de seguir; el bot, desde el 1 dic, con un aviso solo lo apunta y sigue).
Necesita la sesión del bot iniciada (python -m bot iniciar-sesion). Si el bot está instalado como
servicio, se para mientras dura la prueba y se vuelve a arrancar al final.

Uso (desde BOT-TIKTOK-APP):
    uv run python scripts/probar_selectores.py --usuario OTRA_CUENTA [--reel ID_DEL_REEL] [--empresa]

--usuario: una cuenta ajena para mirar su perfil y el chat con ella (en pruebas, la cuenta C).
--reel:    un reel de la cuenta propia (si no se da, el más reciente guardado en la base).
--empresa: cuenta de empresa (30 nov: la del cliente lo es). El chat se abre con el enlace directo y la escena de
           empresa (`url_chat(user_id, empresa=True)`), nunca con «Mensaje» del perfil, y se mira la bandeja con
           `url_mensajes(empresa=True)`. Sin la opción, el script la activa solo si al abrir /messages TikTok lleva
           al «Centro para empresas» (/business-suite), y lo dice.
Con cuenta de empresa se guardan captura y HTML del Centro para empresas, del chat y de la bandeja con escena (en la
carpeta `capturas/` de los datos del bot) para calibrar a distancia. En las páginas de mensajes la captura sale
borrosa y el HTML se guarda sin textos ni scripts (puede haber teléfonos de leads): sirve para ver la estructura.
Un fallo técnico en una pantalla no corta el script: un ErrorPantalla al abrir el chat (o que una página no cargue)
queda como fila FALLA con su detalle y se sigue con las demás pantallas. Solo un aviso de TikTok (captcha,
verificación, sesión cerrada, aviso de ritmo…) para la prueba entera (fila AVISO).
Los selectores que solo aparecen al actuar (botón de enviar, menú de fijar…) o sin sesión salen como
«SIN COMPROBAR»: se calibran en las pruebas reales.
"""

from __future__ import annotations

import argparse
import sys
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlparse

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from bot import selectores as S  # noqa: E402
from bot.pantallas import AvisoTikTok, ErrorPantalla, chat, perfil, vigia  # noqa: E402
from bot.pantallas.comun import Escucha  # noqa: E402

# Qué se mira en cada pantalla (nombres de selectores.py).
PAGINAS = {
    "perfil propio": ("perfil_pagina", "perfil_usuario", "perfil_nombre", "icono_perfil_propio", "icono_mensajes"),
    "perfil ajeno": ("perfil_pagina", "boton_mensaje", "boton_seguir"),
    "chat": ("chat_caja", "chat_usuario", "chat_lista_mensajes", "chat_zona_escribir", "chat_editor",
             "chat_conversacion"),
    "chat (si hay mensajes nuestros)": ("chat_mensaje", "chat_mensaje_texto", "chat_mensaje_propio", "chat_aviso_mensaje"),
    "reel": ("reel_abrir_comentarios", "reel_lista_comentarios", "reel_comentario", "reel_comentario_usuario", "reel_comentario_responder",
             "reel_comentario_mas", "reel_editor_comentario", "reel_boton_publicar"),
    "studio": ("studio_lista_comentarios", "studio_comentario", "studio_buscar", "studio_comentario_responder"),
    "bandeja (empresa)": ("bandeja_lista", "chat_conversacion"),
}

# HTML «esqueleto» de una página de mensajes: etiquetas, clases y data-e2e (lo que hace falta para calibrar), sin
# textos, scripts ni etiquetas legibles. navegador.captura no guarda el HTML de /messages (auditoría 29 nov #13).
# Solo se conservan los atributos de estructura; los enlaces a perfiles ajenos quedan en «/@…», los números (ids de
# conversación, de personas) en «0», src/srcset (avatares) se quitan, url() de style queda en «url(…)», <template> se
# quita entero y cualquier otro atributo (data-*, alt, title…) queda en «…».
_ESQUELETO = """(cuenta) => {
  const raiz = document.documentElement.cloneNode(true);
  raiz.querySelectorAll('script, style, noscript, template, iframe, svg title').forEach(e => e.remove());
  const textos = document.createTreeWalker(raiz, NodeFilter.SHOW_TEXT | NodeFilter.SHOW_COMMENT);
  const quitar = [];
  for (let n = textos.nextNode(); n; n = textos.nextNode()) {
    if (n.nodeType === Node.COMMENT_NODE) quitar.push(n); else if (n.nodeValue.trim()) n.nodeValue = '…';
  }
  quitar.forEach(n => n.remove());
  const tal_cual = new Set(['class', 'data-e2e', 'role', 'aria-selected', 'aria-live', 'aria-hidden', 'aria-expanded',
                            'contenteditable', 'type', 'tabindex', 'dir', 'disabled', 'hidden']);
  const propio = '/@' + String(cuenta || '').toLowerCase();
  raiz.querySelectorAll('*').forEach(e => {
    for (const a of Array.from(e.attributes)) {
      const v = a.value;
      if (tal_cual.has(a.name)) continue;
      if (a.name === 'href') {
        const camino = v.replace(/^https?:\\/\\/[^/]+/, '').split(/[?#]/)[0];
        e.setAttribute('href', camino.toLowerCase() === propio ? camino
                       : camino.startsWith('/@') ? '/@…' : camino.replace(/\\d+/g, '0'));
      } else if (a.name === 'id' || a.name === 'data-conv-id') {
        e.setAttribute(a.name, v.replace(/\\d+/g, '0'));
      } else if (a.name === 'src' || a.name === 'srcset') {
        e.removeAttribute(a.name);  // avatares: la URL puede identificar a la persona
      } else if (a.name === 'style') {
        e.setAttribute('style', v.replace(/url\\([^)]*\\)/g, 'url(…)'));
      } else {
        e.setAttribute(a.name, '…');
      }
    }
  });
  return '<!doctype html>\\n' + raiz.outerHTML;
}"""


@dataclass
class Fila:
    pagina: str
    nombre: str
    resultado: str  # OK | FALLA | SIN COMPROBAR | AVISO
    estado: str = ""  # confirmado | por_calibrar | (datos)
    detalle: str = ""


_BORROSO = """() => { const s = document.createElement('style'); s.setAttribute('data-bot-calibrar', '');
  s.textContent = 'body { filter: blur(10px) !important; }'; document.head.appendChild(s); }"""
_QUITAR_BORROSO = "document.querySelectorAll('style[data-bot-calibrar]').forEach(e => e.remove())"


def guardar_pagina(ctx, nombre: str) -> str:
    """Captura (PNG + HTML) de la página actual para calibrar a distancia. Devuelve la ruta del PNG ("" si falla).
    En páginas de mensajes, navegador.captura deja la imagen borrosa y no guarda el HTML: aquí se añade el esqueleto.
    El Centro para empresas fuera de /messages (navegador.captura lo guardaría entero) se trata igual: imagen
    borrosa entera y solo el esqueleto. Si el esqueleto no se puede sacar, el HTML se borra."""
    url = ctx.pagina.url or ""
    centro = en_centro_empresas(ctx) and "/messages" not in url
    html = None
    try:
        if centro:
            ctx.pagina.evaluate(_BORROSO)
        try:
            png, html = ctx.nav.captura("calibrar-" + nombre)
        finally:
            if centro:
                ctx.pagina.evaluate(_QUITAR_BORROSO)
        if "/messages" in url or centro:
            html.write_text(f"<!-- {url.split('?')[0]} · esqueleto sin textos -->\n"
                            + ctx.pagina.evaluate(_ESQUELETO, ctx.cuenta), encoding="utf-8")
        print(f"Captura guardada: {png} (+ {html.name})")
        return str(png)
    except Exception as e:  # noqa: BLE001 — sin captura la prueba sigue
        if centro and html is not None:
            html.unlink(missing_ok=True)  # podría ser el HTML entero del Centro (con mensajes): no se deja
        print(f"No se pudo guardar la captura «{nombre}»: {e}")
        return ""


def en_centro_empresas(ctx) -> bool:
    return urlparse(ctx.pagina.url or "").path.startswith(S.RUTA_CENTRO_EMPRESAS)


def ir_mirando(ctx, url: str) -> None:
    """Como ctx.ir, pero el aviso «cuenta_empresa» del vigía no para la prueba: es justo lo que se mira. Los demás
    (captcha, verificación, sesión cerrada…) sí la paran, igual que siempre."""
    ctx.pagina.goto(url, wait_until="domcontentloaded", timeout=ctx.carga_ms)
    ctx.pagina.wait_for_timeout(3_000)  # la redirección al Centro puede llegar después de cargar
    try:
        ctx.revisar()
    except AvisoTikTok as aviso:
        if aviso.clase != "cuenta_empresa":
            raise


def mirar_bandeja(ctx) -> bool:
    """Abre /messages (sin escena) y dice si TikTok lleva al Centro para empresas. Si lleva, guarda su captura."""
    ir_mirando(ctx, S.URL_MENSAJES)
    if not en_centro_empresas(ctx):
        return False
    guardar_pagina(ctx, "centro-empresas")
    return True


def probar(pantallas, usuario: str, reel_id: str | None, empresa: bool = False) -> list[Fila]:
    """Recorre las pantallas y devuelve una fila por cosa mirada. Un fallo técnico en una pantalla (no carga, se
    corta…) se apunta como FALLA y se sigue con la siguiente; un aviso de TikTok (captcha, verificación, sesión
    cerrada…) para toda la prueba."""
    ctx = pantallas.contexto()
    filas: list[Fila] = []
    estado = {"empresa": empresa or ctx.empresa, "datos": None}  # ctx.empresa: ya apuntada por el bot en config

    def mirar(pagina: str) -> None:
        for nombre in PAGINAS[pagina]:
            s = S.sel(nombre)
            loc = ctx.loc(s, cuenta=ctx.cuenta) if "{" in s.css else ctx.loc(s)
            try:  # basta con que exista en la página (dm-warning, p. ej., está vacío y no se «ve»)
                loc.first.wait_for(state="attached", timeout=ctx.elemento_ms)
                visto = True
            except Exception:  # noqa: BLE001 — TimeoutError
                visto = False
            filas.append(Fila(pagina, nombre, "OK" if visto else "FALLA", s.estado, s.css))

    def dato(pagina: str, nombre: str, ok: bool, detalle: str) -> None:
        filas.append(Fila(pagina, nombre, "OK" if ok else "FALLA", "datos", detalle))

    def seccion(pagina: str, paso) -> None:
        """Ejecuta un paso; si falla por algo técnico, lo apunta y sigue (un aviso de TikTok sí lo para todo)."""
        try:
            paso()
        except AvisoTikTok:
            raise
        except ErrorPantalla as e:
            dato(pagina, "(no se pudo mirar)", False, f"{e.detalle} (captura: {e.captura})")
        except Exception as e:  # noqa: BLE001 — Playwright (no carga, se corta…): se apunta y se sigue
            dato(pagina, "(no se pudo mirar)", False, f"{type(e).__name__}: {str(e).splitlines()[0] if str(e) else ''}")

    def perfil_propio() -> None:
        ctx.ir(S.url_perfil(ctx.cuenta))
        en_sesion = vigia.usuario_en_sesion(ctx.pagina.content())
        dato("perfil propio", "sesión en el JSON", en_sesion is not None, f"{S.JSON_SESION}.user.uniqueId = @{en_sesion}")
        mirar("perfil propio")

    def bandeja_sin_escena() -> None:
        # Cuenta de empresa (30 nov): ¿TikTok lleva /messages al Centro para empresas? (la única visita sin escena)
        centro = mirar_bandeja(ctx)
        dato("bandeja", "/messages sin escena", True,
             f"lleva al Centro para empresas ({ctx.pagina.url})" if centro else "bandeja normal")
        if centro and not estado["empresa"]:
            print("TikTok lleva /messages al Centro para empresas: la cuenta es de empresa. Se activa --empresa.")
        estado["empresa"] = estado["empresa"] or centro

    def perfil_ajeno() -> None:
        ctx.ir(S.url_perfil(usuario))
        mirar("perfil ajeno")
        estado["datos"] = datos = perfil.leer_datos(ctx.pagina.content())
        dato("perfil ajeno", "ID estable en el JSON", bool(datos and datos.user_id), f"{S.JSON_PERFIL}.userInfo.user.id")

    def chat_() -> None:
        emp, datos = estado["empresa"], estado["datos"]
        try:
            abierto = chat.abrir(ctx, usuario, user_id=datos.user_id if datos else None)
        except (ErrorPantalla, AvisoTikTok) as e:  # con cuenta de empresa no hay perfil al que volver: se apunta
            if isinstance(e, AvisoTikTok) and e.clase != "cuenta_empresa":  # captcha, verificación…: se para
                raise
            abierto = None  # (también si ni con la escena se libra del Centro para empresas)
            dato("chat", "abrir el chat" + (" (empresa)" if emp else ""), False, f"{e.detalle} (captura: {e.captura})")
        if abierto is not None:
            dato("chat", "se puede escribir", abierto, "editor visible (False = mensajes cerrados)"
                 + (f" · {S.url_chat('ID', empresa=True)}" if emp else ""))
        if emp:
            dato("chat", "sigue fuera del Centro", not en_centro_empresas(ctx), ctx.pagina.url.split("?")[0])
            guardar_pagina(ctx, "chat-empresa")
        mirar("chat")
        if ctx.loc(S.sel("chat_mensaje_propio"), cuenta=ctx.cuenta).count():
            mirar("chat (si hay mensajes nuestros)")

    def bandeja_empresa() -> None:  # la bandeja con la escena de empresa (el bot la salta si no se puede; aquí se mira)
        ir_mirando(ctx, S.url_mensajes(empresa=True))
        dato("bandeja (empresa)", "sigue fuera del Centro", not en_centro_empresas(ctx), ctx.pagina.url)
        mirar("bandeja (empresa)")
        guardar_pagina(ctx, "bandeja-empresa")

    def reel() -> None:
        with Escucha(ctx.pagina, S.API_COMENTARIOS_REEL) as escucha:
            ctx.ir(S.url_reel(ctx.cuenta, reel_id))
            abrir = ctx.loc(S.sel("reel_abrir_comentarios"))
            if ctx.aparece(abrir):
                abrir.first.click()  # la página abre «Podría interesarte»: se pasa a «Comentarios»
                ctx.revisar()
            mirar("reel")
            ctx.pagina.wait_for_timeout(2_000)
            dato("reel", "API de comentarios", bool(escucha.nuevos_json()), S.API_COMENTARIOS_REEL)
        dato("reel", "JSON del reel", S.JSON_REEL in ctx.pagina.content(), S.JSON_REEL)

    def studio() -> None:
        with Escucha(ctx.pagina, S.API_STUDIO_COMENTARIOS) as escucha:
            ctx.ir(S.URL_STUDIO_COMENTARIOS)
            mirar("studio")
            ctx.pagina.wait_for_timeout(2_000)
            dato("studio", "API de comentarios", bool(escucha.nuevos_json()), S.API_STUDIO_COMENTARIOS)

    try:
        seccion("perfil propio", perfil_propio)
        seccion("bandeja", bandeja_sin_escena)
        # chat.abrir: con cuenta de empresa, enlace directo con la escena de empresa, nunca «Mensaje» del perfil
        ctx.empresa = estado["empresa"]
        seccion("perfil ajeno", perfil_ajeno)
        seccion("chat", chat_)
        if estado["empresa"]:
            seccion("bandeja (empresa)", bandeja_empresa)
        if reel_id:
            seccion("reel", reel)
        else:
            filas.append(Fila("reel", "(todo el reel)", "SIN COMPROBAR", detalle="sin --reel y sin reels en la base"))
        seccion("studio", studio)
    except AvisoTikTok as aviso:
        filas.append(Fila("—", aviso.clase, "AVISO", detalle=f"{aviso.detalle} (captura: {aviso.captura})"))
        return filas
    finally:
        pantallas.en_blanco()

    vistos = {f.nombre for f in filas}
    for s in S.SELECTORES.values():
        if s.nombre not in vistos:
            filas.append(Fila(s.pantalla, s.nombre, "SIN COMPROBAR", s.estado, "solo aparece al actuar o sin sesión"))
    return filas


def imprimir(filas: list[Fila]) -> None:
    for f in filas:
        print(f"{f.resultado:<14} {f.pagina:<32} {f.nombre:<28} {f.estado:<13} {f.detalle}")
    resumen = {r: sum(f.resultado == r for f in filas) for r in ("OK", "FALLA", "SIN COMPROBAR", "AVISO")}
    print("\n" + " · ".join(f"{k}: {v}" for k, v in resumen.items()))


def main(argv: list[str] | None = None) -> int:  # pragma: no cover — se usa en la calibración con TikTok
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--usuario", required=True, help="cuenta ajena para mirar perfil y chat (en pruebas, C)")
    parser.add_argument("--reel", help="ID de un reel de la cuenta propia")
    parser.add_argument("--empresa", action="store_true",
                        help="cuenta de empresa: chat y bandeja con la escena de empresa (se activa sola si "
                             "/messages lleva al Centro para empresas)")
    args = parser.parse_args(argv)

    from bot import config, db, instalador, navegador
    from bot.pantallas.tiktok import PantallasTikTok

    conn = db.preparar()
    if not config.leer(conn, "cuenta"):
        print("Falta la cuenta propia: ponla en el panel (Ajustes) antes de probar.")
        return 1
    reel = args.reel
    if reel is None:
        fila = conn.execute("SELECT id FROM reels ORDER BY publicado_en DESC LIMIT 1").fetchone()
        reel = fila["id"] if fila else None

    servicio = instalador.servicio_instalado("bot")
    if servicio:
        print("Parando el bot mientras dura la prueba…")
        instalador.parar("bot")
    try:
        with navegador.Navegador(visible=True) as nav:
            filas = probar(PantallasTikTok(nav, conn), args.usuario.lstrip("@"), reel, args.empresa)
    except navegador.PerfilOcupado as e:
        print(e)
        return 1
    finally:
        if servicio:
            print("Volviendo a arrancar el bot…")
            instalador.arrancar("bot")
    imprimir(filas)
    return 0 if all(f.resultado in ("OK", "SIN COMPROBAR") for f in filas) else 1


if __name__ == "__main__":
    sys.exit(main())
