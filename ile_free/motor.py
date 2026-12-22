"""Cálculo de ILE independiente de la interfaz: lo usan los algoritmos de Processing (y se puede probar sin QGIS)."""
import json
import os
import warnings

import numpy as np

from .i18n import tr, traducir_catalogo, tr_nucleo
from .ile_core import catalogo, indices, lectura, mascaras, pca, salida
from .ile_core import sensores as S

TERMICAS_ASTER = ("B10", "B11", "B12", "B13", "B14")
NOMBRE_SENSOR = {"sentinel2": "Sentinel-2", "landsat_oli": "Landsat 8/9", "landsat_tm": "Landsat 4-5/7", "aster": "ASTER"}


def _bandas_expr(expresiones, sensor):
    out = set()
    for e in expresiones:
        out.update(indices.bandas_de(e, sensor))
    return out


def calcular(escenas, carpeta_salida, ids_indices, ids_rgb, res=20.0, limites=None, epsg_limites=None, epsg_salida=None,
             mascara_nubes=True, solo_suelo_desnudo=True, nivel="free", progreso=None, cancelado=None, log=print,
             poligono_wkt=None, ids_acp=(), color_natural=True, termico=None):
    """Calcula índices, ACP dirigidas (Crósta) y composiciones RGB sobre una o varias escenas del mismo sensor
    (varias fechas = mediana por píxel; varias teselas del mismo día = mosaico).

    poligono_wkt (en epsg_limites): si se da, lo que cae fuera del polígono queda sin dato.
    termico: en ASTER, de dónde salen las bandas térmicas (10-14): None = radiancia L1T; o {"fuente": texto, ...} cuando
    se han cambiado por la emisividad AST_05 (ile_core.aster_l2). Queda en los metadatos y en la ficha de esos índices.

    Devuelve una lista de dicts {ruta, nombre, tipo ('indice'|'rgb'|'natural'), orden, grupo, ...} con lo que necesitan
    los estilos: p2/p98 y mediana/sigma (índices), p2s/p98s (RGB), estilo, escala, lectura, que_mide, que_no_distingue.
    """
    progreso = progreso or (lambda p: None)
    cancelado = cancelado or (lambda: False)
    cat = traducir_catalogo(catalogo.cargar())
    sensor = escenas[0].sensor
    disponibles = {i["id"]: i for i in catalogo.indices(cat, sensor, nivel)}
    acps_disp = {a["id"]: a for a in catalogo.acps(cat, sensor, nivel)}
    rgbs = {r["id"]: r for r in catalogo.rgbs(cat, sensor, nivel)}
    elegidos = [disponibles[i] for i in ids_indices if i in disponibles]
    acp_elegidas = [acps_disp[i] for i in ids_acp if i in acps_disp]
    rgb_elegidas = [rgbs[i] for i in ids_rgb if i in rgbs]

    # Lo que pida bandas que alguna escena no tiene (ASTER sin SWIR desde 2008) se omite avisando
    hay = set.intersection(*[set(e.bandas) for e in escenas])

    def cabe(bandas, nombre):
        faltan = sorted(set(bandas) - hay)
        if faltan:
            log(tr('  Se omite «{a0}»: la escena no tiene las bandas {a1}').format(a0=nombre, a1=', '.join(faltan)))
        return not faltan
    elegidos = [i for i in elegidos if cabe(indices.bandas_de(i["expresion"][sensor], sensor), i["nombre"])]
    acp_elegidas = [a for a in acp_elegidas if cabe(pca.bandas_internas(a["bandas"][sensor], sensor), a["nombre"])]
    rgb_elegidas = [r for r in rgb_elegidas if cabe(_bandas_expr(r[sensor], sensor), r["nombre"])]
    if not elegidos and not acp_elegidas and not rgb_elegidas:
        raise ValueError(tr('Ningún índice ni RGB calculable para {a0} con las bandas de la escena').format(a0=NOMBRE_SENSOR.get(sensor, sensor)))

    # Bandas necesarias: índices (y los de contenido que enmascaran a los de composición), ACP, RGB, máscara y color natural
    necesarias = _bandas_expr([i["expresion"][sensor] for i in elegidos], sensor)
    for i in elegidos:
        ref = i.get("mascara_por")
        if ref and ref["id"] in disponibles:
            necesarias |= set(indices.bandas_de(disponibles[ref["id"]]["expresion"][sensor], sensor))
    for a in acp_elegidas:
        necesarias |= set(pca.bandas_internas(a["bandas"][sensor], sensor))
    for r in rgb_elegidas:
        necesarias |= _bandas_expr(r[sensor], sensor)
    if solo_suelo_desnudo:
        necesarias |= set(mascaras.necesarias(sensor, hay))
    natural = [b for b in S.COLOR_NATURAL.get(sensor, ()) if b in hay] if color_natural else []
    if len(natural) == 3:
        necesarias |= set(natural)
    necesarias = sorted(necesarias & hay)

    # Lectura (y mediana si hay varias escenas)
    pilas = {b: [] for b in necesarias}
    gt = wkt = None
    epsg_salida = epsg_salida or lectura.epsg_de(escenas[0])
    avisos_vistos = set()
    for k, esc in enumerate(escenas):
        if cancelado():
            return []
        log(tr("Leyendo {e}").format(e=tr_nucleo(esc.resumen())))
        for a in esc.avisos:
            if a not in avisos_vistos or a.startswith("Nubes"):
                log(tr("  Aviso: {a}").format(a=tr_nucleo(a)))
                avisos_vistos.add(a)
        if not mascara_nubes:
            esc.mascara = None
        datos, gt, wkt = lectura.leer(esc, necesarias, res, limites, epsg_limites, epsg_salida, poligono_wkt=poligono_wkt)
        for b in necesarias:
            pilas[b].append(datos[b])
        progreso(int(55 * (k + 1) / len(escenas)))
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)
        datos = {b: (np.nanmedian(np.stack(v), axis=0) if len(v) > 1 else v[0]).astype("float32") for b, v in pilas.items()}

    con_dato = np.all(np.stack([np.isfinite(v) for v in datos.values()]), axis=0)
    if not con_dato.any():
        raise ValueError(tr('La zona no tiene píxeles válidos: ¿cae fuera de la escena, o está toda nublada o sin dato?'))
    log(tr('Píxeles con dato tras quitar nubes y sombras: {a0:.0%}').format(a0=con_dato.mean()))

    os.makedirs(carpeta_salida, exist_ok=True)
    fechas = sorted({e.fecha for e in escenas})
    sufijo = fechas[0] if len(fechas) == 1 else f"mediana{len(fechas)}_{fechas[0]}_{fechas[-1]}"
    origen = [e.id for e in escenas]
    resultados = []

    # Color natural ANTES de la máscara de suelo desnudo: es el fondo de referencia del mapa
    if len(natural) == 3:
        capas = [datos[b] for b in natural]
        nombre = tr('Falso color (3N · 2 · 1: vegetación en rojo)') if sensor == "aster" else tr('Color natural')
        ruta = os.path.join(carpeta_salida, f"ILE_color_natural_{sufijo}.tif")
        salida.escribir_multibanda(ruta, capas, gt, wkt, nombre, natural, {"escenas": origen})
        p = [salida.percentiles(c) for c in capas]
        resultados.append({"ruta": ruta, "nombre": nombre, "tipo": "natural", "p2s": [x[0] for x in p],
                           "p98s": [x[1] for x in p]})

    if solo_suelo_desnudo:
        valido = mascaras.suelo_desnudo(datos, sensor)
        log(tr('Máscara de suelo desnudo (vegetación, agua, sombra): {a0:.0%} de píxeles válidos').format(a0=(valido & con_dato).mean()))
        for b in datos:
            datos[b][~valido] = np.nan

    total = max(1, len(elegidos) + len(acp_elegidas) + len(rgb_elegidas))
    hechos = 0

    def avanza():
        nonlocal hechos
        hechos += 1
        progreso(55 + int(45 * hechos / total))

    def termica(expr):
        """En ASTER, si la expresión usa bandas térmicas: de dónde salen (emisividad AST_05 o radiancia L1T)."""
        if sensor != "aster" or not any(b in TERMICAS_ASTER for b in indices.bandas_de(expr, sensor)):
            return None
        return termico["fuente"] if termico else tr("radiancia en el sensor (ASTER L1T)")

    def guarda_indice(ficha, r, expr, extra_meta=None, nota_log=""):
        lo, hi = salida.percentiles(r)
        med, sigma = salida.robustos(r)
        ruta = os.path.join(carpeta_salida, f"ILE_{ficha['id']}_{sufijo}.tif")
        meta = {"indice": ficha["id"], "expresion": expr, "sensor": sensor, "familia": ficha["familia"],
                "que_mide": ficha["que_mide"], "que_no_distingue": ficha["que_no_distingue"],
                "lectura": ficha.get("lectura", ""), "referencia": ficha["referencia"], "escenas": origen,
                "mediana": med, "sigma_robusta": sigma, "p2": lo, "p98": hi}
        fuente_termica = termica(expr) if ficha["id"] in disponibles else None
        if fuente_termica:
            meta["termico"] = fuente_termica
            if termico:
                meta["granulos_ast05"] = termico.get("granulos", [])
        meta.update(extra_meta or {})
        salida.escribir(ruta, r, gt, wkt, ficha["nombre"], meta)
        resultados.append({"ruta": ruta, "nombre": f"{ficha['nombre']} ({expr})", "tipo": "indice", "id": ficha["id"],
                           "p2": lo, "p98": hi, "mediana": med, "sigma": sigma, "estilo": ficha.get("estilo", "oh"),
                           "escala": ficha.get("escala", "cantidad"), "familia": ficha["familia"],
                           "lectura": ficha.get("lectura", ""), "que_mide": ficha["que_mide"],
                           "que_no_distingue": ficha["que_no_distingue"], "referencia": ficha["referencia"],
                           "termico": fuente_termica})
        rango = f"p2–p98: {lo:.3f} – {hi:.3f}" if lo is not None else tr('sin datos')
        log(f"{ficha['nombre']} [{expr}] → {os.path.basename(ruta)}  ({rango}){nota_log}")

    for ind in elegidos:
        if cancelado():
            break
        expr = ind["expresion"][sensor]
        r = indices.evaluar(expr, sensor, datos)
        nota, extra = "", None
        ref = ind.get("mascara_por")
        if ref and ref["id"] in disponibles:
            cont = indices.evaluar(disponibles[ref["id"]]["expresion"][sensor], sensor, datos)
            umbral = float(np.nanpercentile(cont, ref["percentil"])) if np.isfinite(cont).any() else np.inf
            with np.errstate(invalid="ignore"):
                r[~(cont >= umbral)] = np.nan
            nota = tr('; solo donde «{a0}» supera su percentil {a1}').format(a0=disponibles[ref['id']]['nombre'], a1=ref['percentil'])
            extra = {"enmascarado_por": f"{ref['id']} >= p{ref['percentil']} ({umbral:.4f})"}
        guarda_indice(ind, r, expr, extra, nota)
        avanza()

    def crosta(a):
        bandas = pca.bandas_internas(a["bandas"][sensor], sensor)
        clave = pca.bandas_internas(a["clave"][sensor], sensor)
        return pca.crosta(datos, bandas, clave[0], clave[1])

    imagenes_acp = {}
    for a in acp_elegidas:
        if cancelado():
            break
        try:
            if "combina" in a:
                # Imagen F+H (Loughlin 1991): suma de las componentes en z robusto; alta donde coinciden
                suma = None
                for cid in a["combina"]:
                    if cid not in imagenes_acp:
                        imagenes_acp[cid] = crosta(acps_disp[cid])[0]
                    med, sigma = salida.robustos(imagenes_acp[cid])
                    if sigma is None:
                        raise ValueError(tr('«{a0}» no tiene variación en la zona').format(a0=cid))
                    z = (imagenes_acp[cid] - med) / sigma
                    suma = z if suma is None else suma + z
                guarda_indice(a, suma.astype("float32"), " + ".join(f"z({c})" for c in a["combina"]), {"combina": a["combina"]})
            else:
                r, info = crosta(a)
                imagenes_acp[a["id"]] = r
                cargas = ", ".join(f"{b} {c:+.2f}" for b, c in info["cargas"].items())
                expr = f"CP{info['componente']} de {'·'.join(a['bandas'][sensor])}"
                aviso = "" if info["opuestas"] else tr('  AVISO: ninguna componente opone las bandas clave; interpretar con cautela')
                guarda_indice(a, r, expr, {"acp": info}, tr('; {a0} % de la varianza; cargas {a1}{a2}').format(a0=info['varianza_pct'], a1=cargas, a2=aviso))
        except ValueError as e:
            log(tr("  Se omite «{n}»: {e}").format(n=a["nombre"], e=tr_nucleo(str(e))))
        avanza()

    for rgb in rgb_elegidas:
        if cancelado():
            break
        capas = [indices.evaluar(e, sensor, datos) for e in rgb[sensor]]
        ruta = os.path.join(carpeta_salida, f"ILE_{rgb['id']}_{sufijo}.tif")
        salida.escribir_multibanda(ruta, capas, gt, wkt, rgb["nombre"], rgb[sensor],
                                   {"rgb": rgb["id"], "referencia": rgb["referencia"], "lectura": rgb.get("lectura", ""),
                                    "escenas": origen})
        p = [salida.percentiles(c) for c in capas]
        resultados.append({"ruta": ruta, "nombre": f"RGB {rgb['nombre']} ({' · '.join(rgb[sensor])})", "tipo": "rgb",
                           "id": rgb["id"], "p2s": [x[0] for x in p], "p98s": [x[1] for x in p],
                           "lectura": rgb.get("lectura", ""), "referencia": rgb["referencia"]})
        log(f"RGB {rgb['nombre']} → {os.path.basename(ruta)}")
        avanza()

    # Orden en el panel de capas: índices arriba (en el orden del catálogo), luego ACP y RGB, y el color natural al fondo
    # Visibles al cargar: el fondo y la primera capa de resultados (las demás, apagadas, para no taparse)
    n = len(resultados)
    primero = next((r for r in resultados if r["tipo"] != "natural"), None)
    for k, r in enumerate(resultados):
        r["orden"] = 1 if r["tipo"] == "natural" else n + 1 - k
        r["grupo"] = f"ILE · {NOMBRE_SENSOR.get(sensor, sensor)} · {sufijo}"
        r["visible"] = r["tipo"] == "natural" or r is primero
        r["sufijo"], r["sensor"] = sufijo, sensor
    return resultados


def objetivos(resultados, carpeta_salida, nivel="free", log=print, cancelado=None):
    """Objetivos de exploración del catálogo (alteración hidrotermal, gossan, máficas, sílice, argílica avanzada) sobre los
    índices ya calculados: media con signo de sus anomalías (z robusto, con la mediana y la desviación robusta de cada índice
    en la zona), filtro de mediana 3 × 3 y, aparte, la puntuación combinada (el objetivo más alto en cada píxel).

    Lee los GeoTIFF de los índices (resultados de calcular()). Devuelve resultados con el mismo formato, en su propio grupo."""
    from osgeo import gdal
    from .ile_core import objetivos as O
    cancelado = cancelado or (lambda: False)
    cat = traducir_catalogo(catalogo.cargar())
    ids_indice = {i["id"] for i in cat["indices"]}
    indices_ok = {r["id"]: r for r in resultados if r.get("tipo") == "indice" and r.get("id") in ids_indice
                  and r.get("sigma") and r.get("escala", "cantidad") == "cantidad"}
    if not indices_ok:
        return []
    ok, cortos = O.disponibles(cat, set(indices_ok), nivel)
    for o, usados in cortos:
        log(tr("  Objetivo «{o}»: con este satélite solo hay {n} de sus índices (hacen falta {m}); no se calcula.").format(
            o=o["nombre"], n=len(usados), m=o.get("minimo", 2)))
    if not ok:
        return []
    z, gt, wkt, escenas = {}, None, None, None
    for i in {i for _, us in ok for i, _ in us}:
        r = indices_ok[i]
        ds = gdal.Open(r["ruta"])
        b = ds.GetRasterBand(1)
        a = b.ReadAsArray().astype("float32")
        nd = b.GetNoDataValue()
        if nd is not None:
            a[a == nd] = np.nan
        gt, wkt = ds.GetGeoTransform(), ds.GetProjection()
        escenas = escenas or ds.GetMetadataItem("escenas")
        ds = None
        z[i] = O.z_robusto(a, r["mediana"], r["sigma"])
    ejemplo = next(iter(indices_ok.values()))
    sufijo, sensor = ejemplo.get("sufijo", ""), ejemplo.get("sensor", "")
    grupo = tr("ILE · Objetivos · {s} · {f}").format(s=NOMBRE_SENSOR.get(sensor, sensor), f=sufijo)
    nombres = {i["id"]: i["nombre"] for i in cat["indices"]}
    salidas, puntos = [], []

    def guarda(ident, nombre, p, meta, ficha):
        lo, hi = salida.percentiles(p)
        med, sigma = salida.robustos(p)
        ruta = os.path.join(carpeta_salida, f"ILE_{ident}_{sufijo}.tif")
        meta.update({"mediana": med, "sigma_robusta": sigma, "p2": lo, "p98": hi, "sensor": sensor,
                     "escenas": json.loads(escenas) if escenas else []})
        salida.escribir(ruta, p, gt, wkt, nombre, meta)
        salidas.append({"ruta": ruta, "nombre": nombre, "tipo": "indice", "id": ident, "p2": lo, "p98": hi, "mediana": med,
                        "sigma": sigma, "estilo": "objetivo", "escala": "cantidad", "familia": tr("Objetivo de exploración"),
                        "grupo": grupo, "sufijo": sufijo, "sensor": sensor, **ficha})

    for o, usados in ok:
        if cancelado():
            return salidas
        p = O.puntuacion(z, usados)
        puntos.append(p)
        comp = " + ".join(("" if s > 0 else "−") + f"z({i})" for i, s in usados)
        texto_comp = ", ".join(nombres.get(i, i) for i, _ in usados)
        ficha = {"que_mide": o["que_busca"], "lectura": o["lectura"] + " " + tr("Índices: {i}.").format(i=texto_comp),
                 "que_no_distingue": o["que_no_distingue"], "referencia": o["referencia"]}
        guarda(o["id"], tr("Objetivo: {n}").format(n=o["nombre"]), p,
               {"objetivo": o["id"], "expresion": tr("media de {c}, mediana 3 × 3").format(c=comp),
                "componentes": [i for i, _ in usados], "que_mide": o["que_busca"], "lectura": ficha["lectura"],
                "que_no_distingue": o["que_no_distingue"], "referencia": o["referencia"]}, ficha)
        log(tr("Objetivo «{o}»: {c}").format(o=o["nombre"], c=texto_comp))
    if len(puntos) > 1:
        c = O.combinada(puntos)
        ficha = {"que_mide": tr("En cada píxel, la puntuación del objetivo más alto: dónde destaca alguno de los objetivos."),
                 "lectura": tr("Alto: algún objetivo es anómalo ahí. Mira qué objetivo es con sus capas."),
                 "que_no_distingue": tr("Cuál de los objetivos es; lo que no distingue cada objetivo."),
                 "referencia": "; ".join(dict.fromkeys(o["referencia"] for o, _ in ok))}
        guarda("obj_combinada", tr("Objetivos: puntuación combinada (el más alto en cada píxel)"), c,
               {"objetivo": "combinada", "expresion": tr("máximo de los objetivos"), "componentes": [o["id"] for o, _ in ok],
                **ficha}, ficha)
    if sensor == "aster" and not cancelado():
        zona = _zonacion(indices_ok, z, gt, wkt, escenas, carpeta_salida, sufijo, sensor, grupo, log)
        if zona:
            salidas.append(zona)
    n = len(salidas)
    for k, r in enumerate(salidas):
        r["orden"] = n - k if r["id"] != "obj_combinada" else n + 1        # la combinada arriba
        r["visible"] = r["id"] == "obj_combinada" or n == 1
    return salidas


def _zonacion(indices_ok, z, gt, wkt, escenas, carpeta_salida, sufijo, sensor, grupo, log):
    """Zonación de la alteración con el SWIR de ASTER (ile_core.zonacion): argílica avanzada, fílica y propilítica por la
    absorción que más destaca en cada píxel. Capa por clases (sin alteración destacada, transparente). None si faltan índices."""
    from osgeo import gdal
    from .ile_core import objetivos as O, zonacion as Zn
    if not Zn.posible(indices_ok):
        return None
    for i in Zn.IDS.values():
        if i not in z:
            r = indices_ok[i]
            ds = gdal.Open(r["ruta"])
            b = ds.GetRasterBand(1)
            a = b.ReadAsArray().astype("float32")
            nd = b.GetNoDataValue()
            if nd is not None:
                a[a == nd] = np.nan
            gt, wkt = ds.GetGeoTransform(), ds.GetProjection()
            ds = None
            z[i] = O.z_robusto(a, r["mediana"], r["sigma"])
    zonas, reparto = Zn.zonificar(z)
    arr = zonas.astype("float32")
    arr[zonas == Zn.SIN_DATO] = np.nan
    clases = [(0, tr("Sin alteración destacada"), "#00FFFFFF")] + [(v, tr_nucleo(n), c) for v, n, c in Zn.CLASES]
    nombre = tr("Zonación de alteración (SWIR de ASTER)")
    que_mide = tr("En cada píxel, la absorción del SWIR que más destaca sobre el resto de la zona (z robusto ≥ {u}, mediana "
                  "3 × 3): 2,17 µm → argílica avanzada; 2,20 µm → fílica; 2,33 µm → propilítica.").format(
        u=str(Zn.UMBRAL_Z).replace(".", ","))
    lectura = tr("Una zonación concéntrica (argílica avanzada o fílica en el centro, propilítica alrededor) es la huella típica "
                 "de un pórfido o de un epitermal. Contrástala con la geología y con los indicios.")
    aviso = tr_nucleo(Zn.AVISO)
    ruta = os.path.join(carpeta_salida, f"ILE_zonacion_alteracion_{sufijo}.tif")
    salida.escribir(ruta, arr, gt, wkt, nombre,
                    {"tipo_capa": "zonacion", "clases": {str(v): n for v, n, _ in clases}, "umbral_z": Zn.UMBRAL_Z,
                     "componentes": list(Zn.IDS.values()), "reparto": {str(k): v for k, v in reparto.items()},
                     "que_mide": que_mide, "lectura": lectura, "que_no_distingue": aviso, "referencia": Zn.REFERENCIA,
                     "sensor": sensor, "escenas": json.loads(escenas) if escenas else []})
    log(tr("Zonación de alteración (ASTER): {r}").format(
        r=", ".join(f"{n} {100 * reparto[v]:.1f} %" for v, n, _ in clases[1:] if reparto.get(v) is not None)))
    log("  " + aviso)
    return {"ruta": ruta, "nombre": nombre, "tipo": "clases", "id": "zonacion_alteracion", "clases": clases, "grupo": grupo,
            "sufijo": sufijo, "sensor": sensor, "familia": tr("Zonación de alteración"), "que_mide": que_mide,
            "lectura": lectura, "que_no_distingue": aviso, "referencia": Zn.REFERENCIA}
