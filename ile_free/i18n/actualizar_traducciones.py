"""Textos a traducir de ILE Free: las llamadas tr("…") del código (con el módulo ast) frente al diccionario inglés
(ile_free_en.json, {"texto en español": "traducción"}), que es la fuente: los textos nuevos se añaden ahí a mano.

    python actualizar_traducciones.py              textos que faltan en el diccionario
    python actualizar_traducciones.py --sin-tr     además, textos con pinta de frase que aún no pasan por tr()
    python actualizar_traducciones.py --comprobar  sale con error si falta algún texto, si una traducción no tiene las
                                                   mismas variables {…} que el original o si catalogo_en.json trae fichas
                                                   que no son del catálogo publicado (lo usan las pruebas y el constructor)
"""
import ast
import io
import json
import os
import re
import sys

AQUI = os.path.dirname(os.path.abspath(__file__))
SRC = os.path.dirname(AQUI)
DIC = os.path.join(AQUI, "ile_free_en.json")
CAT_EN = os.path.join(AQUI, "catalogo_en.json")
FRASE = re.compile(r"[a-záéíóúñ]{3,}[,:;.]? +[a-záéíóúñ]{2,}", re.I)
VARIABLE = re.compile(r"\{[^{}]*\}")


def _leer(ruta):
    with io.open(ruta, encoding="utf-8") as f:
        return f.read()


def textos_tr(ruta):
    arbol = ast.parse(_leer(ruta))
    out = []
    for n in ast.walk(arbol):
        if isinstance(n, ast.Call) and getattr(n.func, "id", None) == "tr" and n.args and isinstance(n.args[0], ast.Constant):
            out.append(n.args[0].value)
    return out


def sin_tr(ruta):
    """Constantes de texto con pinta de frase que no son argumento de tr() ni docstrings."""
    arbol = ast.parse(_leer(ruta))
    dentro, docs = set(), set()
    for n in ast.walk(arbol):
        if isinstance(n, ast.Call) and getattr(n.func, "id", None) == "tr":
            for a in ast.walk(n):
                dentro.add(id(a))
        if isinstance(n, (ast.FunctionDef, ast.ClassDef, ast.Module)) and n.body and isinstance(n.body[0], ast.Expr) \
                and isinstance(n.body[0].value, ast.Constant):
            docs.add(id(n.body[0].value))
    out = []
    for n in ast.walk(arbol):
        if id(n) in dentro or id(n) in docs:
            continue
        if isinstance(n, ast.Constant) and isinstance(n.value, str) and FRASE.search(n.value):
            out.append((n.lineno, n.value[:90]))
        elif isinstance(n, ast.JoinedStr):
            partes = "".join(v.value for v in n.values if isinstance(v, ast.Constant))
            if FRASE.search(partes):
                out.append((n.lineno, "f«" + partes[:86]))
    return sorted(set(out))


def todos_los_textos(src=SRC):
    vistos = []
    for f in sorted(os.listdir(src)):
        if f.endswith(".py"):
            for t in textos_tr(os.path.join(src, f)):
                if t not in vistos:
                    vistos.append(t)
    return vistos


def problemas(src=SRC, ids_catalogo=None):
    """Lista de problemas del inglés (vacía = todo bien). ids_catalogo: ids del catálogo publicado (si se dan, las fichas de
    catalogo_en.json tienen que estar todas en él: así no se cuela ninguna ficha que no se publica)."""
    dic = json.loads(_leer(DIC)) if os.path.exists(DIC) else {}
    out = [f"sin traducir: {t[:100]}" for t in todos_los_textos(src) if t not in dic]
    for es, en in dic.items():
        if sorted(VARIABLE.findall(es)) != sorted(VARIABLE.findall(en)):
            out.append(f"variables distintas: {es[:60]} → {en[:60]}")
    if ids_catalogo is not None and os.path.exists(CAT_EN):
        cat = json.loads(_leer(CAT_EN))
        ajenas = sorted(k for k in cat if not k.startswith("_") and k not in ids_catalogo)
        if ajenas:
            out.append(f"fichas en catalogo_en.json que no están en el catálogo publicado: {ajenas}")
        faltan = sorted(i for i in ids_catalogo if i not in cat)
        if faltan:
            out.append(f"fichas del catálogo sin traducir: {faltan}")
    return out


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    if "--sin-tr" in sys.argv:
        for f in sorted(os.listdir(SRC)):
            if f.endswith(".py"):
                for ln, t in sin_tr(os.path.join(SRC, f)):
                    print(f"SIN tr() {f}:{ln}: {t}")
    lista = problemas()
    print(f"{len(todos_los_textos())} textos en tr(); {len(lista)} problemas")
    for p in lista:
        print("  " + p)
    if "--comprobar" in sys.argv and lista:
        sys.exit(1)
