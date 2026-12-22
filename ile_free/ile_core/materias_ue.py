"""Materias primas estratégicas y fundamentales de la UE (Reglamento (UE) 2024/1252, anexos I y II) para marcar indicios.

La lista está en materias_primas_ue.json (30_ILE_CORE; en el plugin, dentro de ile_core), generado desde el texto oficial por
30_ILE_CORE\\fuentes_ue\\generar_materias_ue.py, con la fecha en que se comprobó y la fuente. Las materias de los indicios
del USGS MRDS llegan como códigos (ILE Free: AU, CU, W…) o como nombres (ILE Pro: Gold, Copper, Tungsten…); las dos valen.

    cargar(ruta=None)     el JSON (se busca junto al módulo y en 30_ILE_CORE)
    marca(materias)       {"estrategicas": [...], "fundamentales": [...]} de una lista de materias (códigos o nombres): cada
                          elemento con es, en, letra del anexo y «posible» (True si la correspondencia es indirecta: el MRDS
                          nombra la mena o no distingue la calidad que pide el Reglamento)
    de_texto(texto)       lo mismo desde el campo de materias de un indicio («Copper, Gold» o «CU, AU»)

Solo la biblioteca estándar (lo que trae QGIS).
"""
import io
import json
import os
import sys

NOMBRE = "materias_primas_ue.json"
_CACHE = {}


def _candidatas():
    aqui = os.path.dirname(os.path.abspath(__file__))
    yield os.path.join(aqui, NOMBRE)                                     # plugin de QGIS: dentro de ile_core
    yield os.path.join(os.path.dirname(aqui), NOMBRE)                    # código: 30_ILE_CORE
    base = getattr(sys, "_MEIPASS", None)
    if base:
        yield os.path.join(base, "30_ILE_CORE", NOMBRE)                  # ILE Pro instalado


def cargar(ruta=None):
    ruta = ruta or next((r for r in _candidatas() if os.path.exists(r)), None)
    if ruta is None:
        raise FileNotFoundError(f"No se encuentra {NOMBRE}")
    if ruta not in _CACHE:
        with io.open(ruta, encoding="utf-8") as f:
            _CACHE[ruta] = json.load(f)
    return _CACHE[ruta]


def marca(materias, ruta=None):
    """materias: códigos o nombres del USGS (mayúsculas o no). Devuelve {"estrategicas": [...], "fundamentales": [...]}, sin
    repetidos y en el orden del anexo."""
    d = cargar(ruta)
    tengo = {str(m).strip().upper() for m in materias if str(m).strip()}
    out = {}
    for clave in ("estrategicas", "fundamentales"):
        out[clave] = [{"es": x["es"], "en": x["en"], "letra": x["letra"], "posible": x["equivalencia"] != "directa"}
                      for x in d[clave]
                      if tengo & ({c.upper() for c in x["usgs_codigos"]} | {n.upper() for n in x["usgs_nombres"]})]
    return out


def de_texto(texto, ruta=None):
    """Campo de materias de un indicio («Copper, Gold», «CU, AU» o «CU AU»)."""
    partes = str(texto or "").replace(";", ",").split(",")
    if len(partes) == 1 and partes[0].strip() == partes[0].strip().upper():      # códigos separados por espacios
        partes = partes[0].split()
    return marca(partes, ruta)


def fuente(ruta=None):
    d = cargar(ruta)
    return d["fuente"], d["comprobado"]
