"""Idioma de ILE Free: español (el original) e inglés.

    tr(texto)        traduce con el diccionario del idioma activo (i18n/ile_free_<idioma>.json: {"texto en español":
                     "traducción"}). Con variables: tr("… {n} …").format(n=…), nunca f-strings (la cadena a traducir
                     tiene que ser fija). Lo que no está en el diccionario sale en español: nunca se rompe nada.
    instalar()       elige el idioma según el de QGIS y carga el diccionario; se llama en classFactory, ANTES de importar
                     el resto del complemento (hay textos que se leen al importar).
    idioma()         'es' o 'en'.
    traducir_catalogo(cat)  devuelve el catálogo de índices con las fichas en el idioma activo (nombre, familia, qué mide,
                     qué no distingue, lectura, nota, qué busca), sacadas de i18n/catalogo_<idioma>.json por id.

Es el mismo sistema que ILE Pro (diccionario JSON): sin Qt Linguist ni lrelease, y se puede revisar y editar a mano.
Los textos se buscan en el código con i18n/actualizar_traducciones.py (las llamadas tr("…"), con el módulo ast), que dice
cuáles faltan en el diccionario y cuáles no pasan aún por tr().
"""
import copy
import io
import json
import os
import re

AQUI = os.path.dirname(os.path.abspath(__file__))
_ACTIVO = {"idioma": None, "dic": {}, "catalogo": {}}
CAMPOS_FICHA = ("nombre", "familia", "que_mide", "que_no_distingue", "lectura", "nota", "que_busca")


def _leer(nombre):
    ruta = os.path.join(AQUI, nombre)
    if not os.path.exists(ruta):
        return {}
    try:
        with io.open(ruta, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def tr(texto):
    return _ACTIVO["dic"].get(texto, texto) if _ACTIVO["dic"] else texto


def _patrones():
    """Claves del diccionario con variables simples ({n}) convertidas en patrones, de la más larga a la más corta."""
    if _ACTIVO.get("patrones") is None:
        lista = []
        for es, en in _ACTIVO["dic"].items():
            trozos = re.split(r"\{(\w+)\}", es)
            if len(trozos) < 3 or re.search(r"\{[^{}]*[^\w{}][^{}]*\}", es):
                continue                        # sin variables, o con formato ({a0:.0f}): no sirven de patrón
            rx = "".join(re.escape(t) if k % 2 == 0 else "(.+?)" for k, t in enumerate(trozos))
            lista.append((len(es), re.compile(rx, re.S), trozos[1::2], en))
        _ACTIVO["patrones"] = [x[1:] for x in sorted(lista, key=lambda x: -x[0])]
    return _ACTIVO["patrones"]


def tr_nucleo(texto):
    """Traduce un texto que llega ya hecho del núcleo (ile_core no tiene idiomas), con números o nombres dentro: primero
    tal cual y, si no, contra las claves con variables («Nubes en la escena completa: {n} %»). Si nada encaja, sale en
    español. Para el veredicto de la validación, que une frases con «; », se traduce cada frase."""
    if not _ACTIVO["dic"] or not texto:
        return texto
    if texto in _ACTIVO["dic"]:
        return _ACTIVO["dic"][texto]
    if "; " in texto:
        return "; ".join(tr_nucleo(p) for p in texto.split("; "))
    for rx, nombres, en in _patrones():
        m = rx.fullmatch(texto)
        if m:
            try:
                return en.format(**dict(zip(nombres, m.groups())))
            except (KeyError, IndexError, ValueError):
                continue
    return texto


def _idioma_qgis():
    """Idioma en que corre QGIS (QgsApplication.locale(); si no lo da, la misma regla que QGIS: el elegido en Opciones >
    General si se marcó «Sustituir la configuración regional del sistema», si no el del sistema)."""
    local = ""
    try:
        from qgis.core import QgsApplication, QgsSettings
        from qgis.PyQt.QtCore import QLocale
        local = QgsApplication.locale() or ""
        if not local:
            s = QgsSettings()
            local = (s.value("locale/userLocale", "") if s.value("locale/overrideFlag", False, type=bool)
                     else QLocale.system().name())
    except Exception:  # noqa: BLE001 (sin QGIS: español, el idioma original)
        local = "es"
    return (local or "es")[:2].lower()


def idioma():
    """Idioma en uso: el que se instaló o, si no se instaló nada, el de QGIS ('en' para todo lo que no sea español)."""
    if _ACTIVO["idioma"]:
        return _ACTIVO["idioma"]
    return "es" if _idioma_qgis() == "es" else "en"


def instalar(forzar=None):
    """Carga el diccionario del idioma (forzar='en'|'es' para las pruebas). Devuelve el idioma elegido.

    QGIS en cualquier idioma que no sea español -> inglés (si falta el diccionario, se queda en español)."""
    elegido = forzar or ("es" if _idioma_qgis() == "es" else "en")
    _ACTIVO.update(idioma="es", dic={}, catalogo={}, patrones=None)
    if elegido != "es":
        dic = _leer(f"ile_free_{elegido}.json")
        if dic:
            _ACTIVO.update(idioma=elegido, dic=dic, catalogo=_leer(f"catalogo_{elegido}.json"), patrones=None)
    return _ACTIVO["idioma"]


def traducir_catalogo(cat):
    """Copia del catálogo con las fichas traducidas (por id) y los nombres de los estilos; en español, el mismo."""
    trad = _ACTIVO["catalogo"]
    if not trad:
        return cat
    out = copy.deepcopy(cat)
    for seccion in ("indices", "acp", "rgb", "objetivos"):
        for item in out.get(seccion, []):
            t = trad.get(item.get("id"), {})
            for campo in CAMPOS_FICHA:
                if campo in t and campo in item:
                    item[campo] = t[campo]
    if isinstance(out.get("estilos"), dict):
        out["estilos"] = {k: trad.get("_estilos", {}).get(k, v) for k, v in out["estilos"].items()}
    return out
