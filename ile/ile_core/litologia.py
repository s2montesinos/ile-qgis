"""Litología regional para ILE (Free y Pro): unidades del mapa geológico de Macrostrat (teselas vectoriales, CC-BY 4.0;
Peters et al., 2018) clasificadas en las 12 clases litológicas de ILE, con su edad. Es la base del marco geológico de Pro
(con sus tractos por sistema mineral) y de la capa de clases litológicas de «Contexto de la zona» en Free.

    unidades, lineas, zoom = macrostrat(caja)            # caja = (lon0, lat0, lon1, lat1)
    clase, metamorfizada = clasificar(propiedades)      # una de CLASES, o None

Las teselas se guardan en CARPETA_CACHE (Pro la apunta a su carpeta de descargas; por defecto, una carpeta temporal).
Movido aquí desde ile_pro/marco_geologico.py el 11-11-2026, sin cambios de lógica.
"""
import math
import os
import re
import tempfile
import urllib.request

from osgeo import gdal, ogr, osr

gdal.UseExceptions(); ogr.UseExceptions()
CARPETA_CACHE = os.path.join(tempfile.gettempdir(), "ile_macrostrat")
MACROSTRAT_MVT = "https://tiles.macrostrat.org/carto/{z}/{x}/{y}.mvt"
UA = {"User-Agent": "ILE"}

EDADES = [("Arcaico", 2500, 5000), ("Paleoproterozoico", 1600, 2500), ("Meso-Neoproterozoico", 541, 1600),
          ("Paleozoico", 252, 541), ("Mesozoico", 66, 252), ("Cenozoico", 0, 66)]
CLASES = ["plutonica_felsica", "plutonica_intermedia_mafica", "ultramafica", "alcalina_carbonatita", "volcanica_felsica",
          "volcanica_intermedia_mafica", "supracortical", "metamorfica_alto_grado", "carbonatada", "siliciclastica",
          "no_consolidada", "evaporitica"]
COLORES = {"plutonica_felsica": "#eb6834", "plutonica_intermedia_mafica": "#b3541e", "ultramafica": "#2e7d32",
           "alcalina_carbonatita": "#8e24aa", "volcanica_felsica": "#e87ba4", "volcanica_intermedia_mafica": "#7b3294",
           "supracortical": "#1baf7a", "metamorfica_alto_grado": "#c9a227", "carbonatada": "#2a78d6",
           "siliciclastica": "#eda100", "no_consolidada": "#e8e4d8", "evaporitica": "#9ad0e0"}
NOMBRES = {  # nombre legible (español; el inglés va en datos/idioma_en.json)
    "plutonica_felsica": "Granitoides (plutónicas félsicas)", "plutonica_intermedia_mafica": "Plutónicas intermedias y máficas",
    "ultramafica": "Ultramáficas", "alcalina_carbonatita": "Alcalinas y carbonatitas", "volcanica_felsica": "Volcánicas félsicas",
    "volcanica_intermedia_mafica": "Volcánicas intermedias y máficas",
    "supracortical": "Supracorticales metamórficas (cinturones de rocas verdes, esquistos)",
    "metamorfica_alto_grado": "Metamórficas de alto grado (gneis, migmatita)", "carbonatada": "Carbonatadas",
    "siliciclastica": "Sedimentarias siliciclásticas", "no_consolidada": "Depósitos no consolidados", "evaporitica": "Evaporitas",
    "fault": "Falla", "thrust fault": "Cabalgamiento", "normal fault": "Falla normal", "reverse fault": "Falla inversa",
    "strike-slip fault": "Falla de desgarre", "anticline": "Anticlinal", "syncline": "Sinclinal", "contact": "Contacto",
    "dike": "Dique", "fold": "Pliegue", "lineament": "Lineamiento", "otra": "Otra"}


def nombre(clave):
    return NOMBRES.get(clave, clave)


# ------------------------------------------------------------------------------------------------ clasificación
_R = [  # (clase, palabras clave) por orden de prioridad: la primera que aparece manda
    ("evaporitica", r"evaporit|halite|gypsum|anhydrite|\bsalt\b|playa|salar|borate"),
    ("alcalina_carbonatita", r"carbonatit|nephelin|ijolit|fenit|foidite|phonolit|alkaline (intrusive|igneous|complex)|kimberlit"),
    ("ultramafica", r"ultramafic|peridotit|dunit|serpentin|komatiit|pyroxenit|harzburgit|ophiolit|lherzolit"),
    ("metamorfica_alto_grado", r"gneiss|migmatit|granulit|charnockit"),
    ("supracortical", r"greenstone|schist|phyllit|amphibolit|metavolcan|metasediment|metabasalt|slate|volcano-?sediment|"
                      r"volcaniclastic|metagraywacke|iron.formation"),
    ("plutonica_felsica", r"granit|granodiorit|tonalit|monzogranit|trondhjemit|leucogranit|pegmatit|syenogranit|aplit|"
                          r"quartz monzonit|felsic (intrusive|plutonic)"),
    ("plutonica_intermedia_mafica", r"gabbro|diorit|norit|monzonit|syenit|mafic (intrusive|plutonic)|anorthosit|troctolit"),
    ("volcanica_felsica", r"rhyolit|dacit|rhyodacit|quartz latit|ignimbrit|ash.?flow|welded|silicic|felsic volcan|tuff"),
    ("volcanica_intermedia_mafica", r"andesit|basalt|trachyt|latit|mafic volcan|pillow|flows?\b|breccia"),
    ("carbonatada", r"limestone|dolomit|dolostone|marble|carbonate"),
    ("no_consolidada", r"alluvi|colluvi|regolith|dune|eolian|aeolian|unconsolidated|quaternary sediment|sand and gravel|"
                       r"playa deposit|lacustrine deposit|surficial|laterit"),
    ("siliciclastica", r"sandstone|shale|siltstone|mudstone|conglomerat|quartzit|graywacke|greywacke|arkose|claystone|"
                       r"sedimentary|clastic"),
]
_RX = [(c, re.compile(p, re.I)) for c, p in _R]


def clasificar(p):
    """Clase litológica de ILE de una unidad de Macrostrat (propiedades de la tesela). Devuelve (clase, metamorfizada)."""
    texto = " ".join(str(p.get(k) or "") for k in ("name", "lith", "descrip"))
    tipos = " ".join(str(p.get(k) or "") for k in ("lith_type1", "lith_type2", "lith_type3", "lith_class1", "lith_class2",
                                                   "lith_class3")).lower()
    edad = p.get("best_age_bottom")
    metam = "metamorphic" in tipos or "metasedimentary" in tipos or bool(re.search(r"\bmeta|schist|gneiss|phyllit|marble|quartzit",
                                                                                   texto, re.I))
    # Mapas continentales con litologías genéricas (p. ej. Thiéblemont 2016: «plutonic and metamorphic», «sedimentary and
    # volcaniclastic»): se resuelven con el tipo y la edad (un volcano-sedimentario precámbrico es un cinturón supracortical)
    t = texto.lower()
    if "plutonic and metamorphic" in t:
        return "plutonica_felsica", True
    if re.search(r"volcaniclastic|volcano-?sediment", t) and edad and float(edad) >= 541:
        return "supracortical", True
    for c, rx in _RX:
        if rx.search(texto):
            if c in ("siliciclastica", "carbonatada", "volcanica_felsica", "volcanica_intermedia_mafica") and metam and \
                    edad and float(edad) >= 541 and c != "carbonatada":
                return "supracortical", True
            return c, metam or c in ("supracortical", "metamorfica_alto_grado")
    if "plutonic" in tipos:
        return "plutonica_felsica", metam
    if "volcanic" in tipos:
        return "volcanica_intermedia_mafica", metam
    if "regolith" in tipos or (edad is not None and float(edad) < 2.6 and "sedimentary" in tipos):
        return "no_consolidada", False
    if "carbonate" in tipos:
        return "carbonatada", metam
    if "metamorphic" in tipos:
        return "supracortical", True
    if "sedimentary" in tipos or "siliciclastic" in tipos:
        return "siliciclastica", metam
    return None, metam


def era(edad_ma):
    if edad_ma is None:
        return None
    for n, lo, hi in EDADES:
        if lo <= float(edad_ma) < hi:
            return n
    return None


# ------------------------------------------------------------------------------------------------ Macrostrat
def _tesela(lon, lat, z):
    lat = max(-85.0, min(85.0, lat))
    return (int((lon + 180) / 360 * 2 ** z),
            int((1 - math.log(math.tan(math.radians(lat)) + 1 / math.cos(math.radians(lat))) / math.pi) / 2 * 2 ** z))


def _bajar_tesela(z, x, y):
    carpeta = CARPETA_CACHE
    os.makedirs(carpeta, exist_ok=True)
    ruta = os.path.join(carpeta, f"mvt_{z}_{x}_{y}.mvt")
    if not os.path.exists(ruta):
        with urllib.request.urlopen(urllib.request.Request(MACROSTRAT_MVT.format(z=z, x=x, y=y), headers=UA), timeout=120) as r:
            datos = r.read()
        with open(ruta + ".part", "wb") as f:
            f.write(datos)
        os.replace(ruta + ".part", ruta)
    return ruta


def teselas(z, caja):
    o, s, e, n = caja
    x0, y0 = _tesela(o, n, z); x1, y1 = _tesela(e, s, z)
    return [(x, y) for x in range(x0, x1 + 1) for y in range(y0, y1 + 1)]


def zoom_para(caja, max_teselas=36, zmin=5, zmax=12):
    """El zoom más alto (más detalle) que cubre la caja con como mucho max_teselas teselas."""
    z = zmax
    while z > zmin and len(teselas(z, caja)) > max_teselas:
        z -= 1
    return z


def macrostrat(caja, z=None, avance=None):
    """Unidades y líneas de Macrostrat en la caja (EPSG:4326), del zoom dado o del de más detalle con datos.
    Devuelve (unidades [(props, geom)], lineas [(props, geom)], zoom). Si a ese zoom no hay unidades (los mapas continentales
    solo se dibujan hasta z8), baja de zoom."""
    web = osr.SpatialReference(); web.ImportFromEPSG(3857); web.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
    geo = osr.SpatialReference(); geo.ImportFromEPSG(4326); geo.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
    tr = osr.CoordinateTransformation(web, geo)
    z = z or zoom_para(caja)
    caja_g = ogr.CreateGeometryFromWkt("POLYGON(({0} {1},{2} {1},{2} {3},{0} {3},{0} {1}))".format(*caja))
    while True:
        unidades, lineas = {}, []
        ts = teselas(z, caja)
        for k, (x, y) in enumerate(ts, 1):
            if avance:
                avance(f"Mapa geológico (Macrostrat, zoom {z}): tesela {k}/{len(ts)}…")
            ruta = _bajar_tesela(z, x, y)
            if os.path.getsize(ruta) == 0:
                continue
            try:
                ds = gdal.OpenEx(ruta, gdal.OF_VECTOR, open_options=[f"X={x}", f"Y={y}", f"Z={z}"])
            except RuntimeError:
                continue
            for i in range(ds.GetLayerCount()):
                ly = ds.GetLayer(i)
                for f in ly:
                    g = f.GetGeometryRef()
                    if g is None:
                        continue
                    g = g.Clone(); g.Transform(tr)
                    g = g.Buffer(0) if ly.GetName() == "units" else g
                    g = g.Intersection(caja_g)
                    if g is None or g.IsEmpty():
                        continue
                    p = f.items()
                    if ly.GetName() == "units":
                        clave = p.get("map_id") or p.get("legend_id") or id(f)
                        if clave in unidades:          # la misma unidad partida entre teselas: se une
                            unidades[clave] = (p, unidades[clave][1].Union(g))
                        else:
                            unidades[clave] = (p, g)
                    elif ly.GetName() == "lines":
                        lineas.append((p, g))
        if unidades or z <= 4:
            return list(unidades.values()), lineas, z
        z -= 1


def fuentes_macrostrat(unidades):
    """{source_id: «autores (año). título. fuente»} de las unidades (las teselas traen la referencia)."""
    out = {}
    for p, _ in unidades:
        sid = p.get("source_id")
        if sid is not None and sid not in out:
            out[sid] = "; ".join(str(x) for x in (p.get("ref_authors"), p.get("ref_year"), p.get("ref_title"),
                                                   p.get("ref_source")) if x)
    return out
