"""Contexto de la zona para interpretar los ILE: relieve y geomorfología (Copernicus DEM GLO-30), geología (Macrostrat;
IGME en España) e indicios minerales conocidos (USGS MRDS).

Todo abierto y sin cuenta:
    Copernicus DEM GLO-30   Earth Search (AWS), COG: solo se lee la zona.  © DLR/Airbus, distribuido por ESA (licencia GLO-30).
    Macrostrat              mapa geológico mundial integrado (teselas y API de unidades). CC-BY 4.0.
    IGME MAGNA 50           mapa geológico de España 1:50.000 (WMS).
    USGS MRDS               Mineral Resources Data System: indicios, prospectos y minas de todo el mundo (WFS). Dominio público.
    GLiM                    mapa litológico mundial (Hartmann y Moosdorf 2012), .gdb descargada una vez y recortada a la zona.

dem()            elevación en la malla de la zona (UTM)
derivados()      pendiente, sombreado multidireccional y posición topográfica (crestas / vaguadas)
geomorfones()    formas del relieve (cumbre, cresta, ladera, valle...; Jasiewicz y Stepinski 2013)
unidades()       unidades geológicas de Macrostrat que caen en la zona (muestreo en malla), con litología y edad
indicios_mrds()  indicios y yacimientos del USGS en la zona, con sus materias primas
"""
import json
import os
import urllib.parse
import urllib.request

import numpy as np
from osgeo import gdal, ogr

from . import lectura

MACROSTRAT_API = "https://macrostrat.org/api/v2"
MACROSTRAT_XYZ = "https://tiles.macrostrat.org/carto/{z}/{x}/{y}.png"
IGME_MAGNA_WMS = "https://mapas.igme.es/gis/services/Cartografia_Geologica/IGME_MAGNA_50/MapServer/WMSServer"
ESPANA = (-18.5, 27.4, 4.6, 44.0)       # caja de España con Canarias (para ofrecer el MAGNA)


def _teselas_dem(bbox_lonlat):
    items = lectura._stac(f"{lectura.EARTHSEARCH}/search",
                          {"collections": ["cop-dem-glo-30"], "bbox": list(bbox_lonlat), "limit": 20})
    if not items:
        raise ValueError("No hay Copernicus DEM para esta zona.")
    return items, ["/vsicurl/" + i["assets"]["data"]["href"].replace("s3://copernicus-dem-30m/",
                                                                       "https://copernicus-dem-30m.s3.amazonaws.com/")
                   for i in items]


def caja_lonlat(gt, epsg, forma):
    """Caja (oeste, sur, este, norte) en grados de una malla (geotransform, EPSG, (filas, columnas))."""
    from osgeo import osr
    alto, ancho = forma
    xs, ys = (gt[0], gt[0] + ancho * gt[1]), (gt[3], gt[3] + alto * gt[5])
    if int(epsg) == 4326:
        return min(xs), min(ys), max(xs), max(ys)
    tr = osr.CoordinateTransformation(lectura._srs(epsg), lectura._srs(4326))
    p = [tr.TransformPoint(x, y)[:2] for x in xs for y in ys]
    return min(q[0] for q in p), min(q[1] for q in p), max(q[0] for q in p), max(q[1] for q in p)


def dem_malla(gt, epsg, forma):
    """Elevación del Copernicus DEM sobre una malla ya existente (la de una escena), píxel a píxel."""
    _, rutas = _teselas_dem(caja_lonlat(gt, epsg, forma))
    alto, ancho = forma
    ds = gdal.Warp("", rutas, format="MEM", width=ancho, height=alto, dstSRS=lectura._srs(epsg).ExportToWkt(),
                   outputBounds=(gt[0], gt[3] + alto * gt[5], gt[0] + ancho * gt[1], gt[3]), resampleAlg="bilinear",
                   dstNodata=-32768, multithread=True)
    z = ds.GetRasterBand(1).ReadAsArray().astype("float32")
    ds = None
    z[z <= -32767] = np.nan
    return z


def dem(bbox_lonlat, epsg, res=30.0, poligono_wkt=None):
    """Elevación (m) del Copernicus DEM GLO-30 sobre la zona, en la malla UTM. Devuelve (array, gt, wkt, teselas)."""
    items, rutas = _teselas_dem(bbox_lonlat)
    srs = lectura._srs(epsg).ExportToWkt()
    ds = gdal.Warp("", rutas, format="MEM", xRes=res, yRes=res, dstSRS=srs, targetAlignedPixels=True,
                   outputBounds=bbox_lonlat, outputBoundsSRS=lectura._srs(4326).ExportToWkt(),
                   resampleAlg="bilinear" if res <= 30 else "average", dstNodata=-32768, multithread=True)
    z = ds.GetRasterBand(1).ReadAsArray().astype("float32")
    gt, wkt = ds.GetGeoTransform(), ds.GetProjection()
    ds = None
    z[z <= -32767] = np.nan
    if poligono_wkt:
        z[~_dentro(z.shape, gt, wkt, poligono_wkt)] = np.nan
    return z, gt, wkt, [i["id"] for i in items]


def _dentro(forma, gt, wkt, poligono_wkt):
    dst = gdal.GetDriverByName("MEM").Create("", forma[1], forma[0], 1, gdal.GDT_Byte)
    dst.SetGeoTransform(gt)
    dst.SetProjection(wkt)
    mem = ogr.GetDriverByName("Memory").CreateDataSource("")
    capa = mem.CreateLayer("aoi", lectura._srs(4326))
    f = ogr.Feature(capa.GetLayerDefn())
    f.SetGeometry(ogr.CreateGeometryFromWkt(poligono_wkt))
    capa.CreateFeature(f)
    gdal.RasterizeLayer(dst, [1], capa, burn_values=[1])
    return dst.GetRasterBand(1).ReadAsArray() == 1


def _media_ventana(a, radio):
    """Media en una ventana cuadrada de (2·radio+1) píxeles ignorando NaN (imagen integral, sin scipy)."""
    v = np.where(np.isfinite(a), a, 0.0).astype("float64")
    n = np.isfinite(a).astype("float64")
    iv = np.cumsum(np.cumsum(np.pad(v, radio + 1), 0), 1)
    inn = np.cumsum(np.cumsum(np.pad(n, radio + 1), 0), 1)
    k = 2 * radio + 1

    def suma(ii):
        return ii[k:, k:] - ii[:-k, k:] - ii[k:, :-k] + ii[:-k, :-k]
    s, c = suma(iv), suma(inn)
    alto, ancho = a.shape
    s, c = s[:alto, :ancho], c[:alto, :ancho]
    with np.errstate(invalid="ignore", divide="ignore"):
        return (s / c).astype("float32")


def derivados(z, res, radio_tpi_m=300.0):
    """Pendiente (grados), sombreado multidireccional (0-255; azimuts 225, 270, 315 y 360, Sol a 45°) y posición
    topográfica (TPI: elevación menos la media del entorno; + crestas y resaltes, - vaguadas)."""
    zf = np.where(np.isfinite(z), z, np.nanmedian(z)).astype("float64")
    dy, dx = np.gradient(zf, res)
    dy = -dy                                            # las filas crecen hacia el sur
    pendiente = np.degrees(np.arctan(np.hypot(dx, dy)))
    aspecto = np.arctan2(dx, dy)
    zen = np.radians(45.0)
    sombras = []
    for az in (225.0, 270.0, 315.0, 360.0):
        a = np.radians(az)
        h = np.cos(zen) * np.cos(np.radians(pendiente)) + np.sin(zen) * np.sin(np.radians(pendiente)) * np.cos(a - aspecto)
        sombras.append(np.clip(h, 0, 1))
    sombreado = (255 * np.mean(sombras, axis=0)).astype("float32")
    tpi = (z - _media_ventana(z, max(1, int(round(radio_tpi_m / res))))).astype("float32")
    hueco = ~np.isfinite(z)
    for x in (pendiente, sombreado, tpi):
        x[hueco] = np.nan
    return pendiente.astype("float32"), sombreado, tpi


def _get(url, timeout=30):
    with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "ILE-QGIS"}), timeout=timeout) as r:
        return json.load(r)


def unidades(bbox_lonlat, n=5, poligono_wkt=None, timeout=30):
    """Unidades geológicas de Macrostrat en la zona, muestreando una malla de n x n puntos (más el centro).

    Devuelve (lista de unidades {nombre, litologia, edad, escala, fuente, frecuencia_%}, fuentes {id: referencia}).
    Escalas de Macrostrat: tiny/small = mapas continentales; medium/large = mapas nacionales o regionales (más detalle).
    """
    o, s, e, nn = bbox_lonlat
    puntos = [((o + e) / 2, (s + nn) / 2)] + [(o + (e - o) * (i + 0.5) / n, s + (nn - s) * (j + 0.5) / n)
                                               for i in range(n) for j in range(n)]
    if poligono_wkt:
        g = ogr.CreateGeometryFromWkt(poligono_wkt)
        dentro = [p for p in puntos if g.Contains(ogr.CreateGeometryFromWkt(f"POINT ({p[0]} {p[1]})"))]
        puntos = dentro or puntos[:1]
    vistas, total = {}, 0
    for lon, lat in puntos:
        try:
            datos = _get(f"{MACROSTRAT_API}/geologic_units/map?lat={lat:.5f}&lng={lon:.5f}", timeout)["success"]["data"]
        except (OSError, KeyError, ValueError):
            continue
        total += 1
        for u in datos:
            edad = u.get("b_int_name") or ""
            if u.get("t_int_name") and u.get("t_int_name") != edad:
                edad = f"{edad} – {u['t_int_name']}" if edad else u["t_int_name"]
            clave = (u.get("name") or "", u.get("lith") or "", edad, u.get("scale") or "", u.get("source_id"))
            vistas[clave] = vistas.get(clave, 0) + 1
    if not total:
        raise OSError("No se pudo consultar Macrostrat (¿sin conexión?).")
    orden_escala = {"large": 0, "medium": 1, "small": 2, "tiny": 3}
    lista = [{"nombre": k[0] or "(sin nombre)", "litologia": k[1], "edad": k[2], "escala": k[3], "fuente": k[4],
              "frecuencia_pct": round(100.0 * c / total, 1)}
             for k, c in sorted(vistas.items(), key=lambda kv: (orden_escala.get(kv[0][3], 9), -kv[1]))]
    fuentes = {}
    for sid in sorted({u["fuente"] for u in lista if u["fuente"] is not None}):
        try:
            d = _get(f"{MACROSTRAT_API}/defs/sources?source_id={sid}", timeout)["success"]["data"][0]
            fuentes[sid] = "; ".join(x for x in (d.get("name"), d.get("ref_title"), d.get("authors"), str(d.get("ref_year") or "")) if x)
        except (OSError, KeyError, ValueError, IndexError):
            fuentes[sid] = f"Macrostrat, fuente {sid}"
    return lista, fuentes


# ----------------------------------------------------------------------------------------------- geomorfología

# Geomorfones (Jasiewicz y Stepinski 2013; r.geomorphon de GRASS): cada píxel mira en 8 direcciones si el terreno sube (+),
# baja (-) o es llano (0) y, por cuántas suben y cuántas bajan, se clasifica en 10 formas del relieve.
GEOMORFONES = [(1, "Llano", "#dcdcdc"), (2, "Cumbre", "#380000"), (3, "Cresta", "#c80000"), (4, "Hombro", "#ff5014"),
               (5, "Espolón", "#fad23c"), (6, "Ladera", "#ffff3c"), (7, "Hondonada", "#b4e614"), (8, "Pie de ladera", "#3cfa96"),
               (9, "Valle", "#0000ff"), (10, "Depresión", "#000038")]
_FORMA = np.array([   # filas: direcciones que bajan (-); columnas: direcciones que suben (+)
    [1, 1, 1, 8, 8, 9, 9, 9, 10],
    [1, 1, 8, 8, 8, 9, 9, 9, 0],
    [1, 4, 6, 6, 7, 7, 9, 0, 0],
    [4, 4, 6, 6, 6, 7, 0, 0, 0],
    [4, 4, 5, 6, 6, 0, 0, 0, 0],
    [3, 3, 5, 5, 0, 0, 0, 0, 0],
    [3, 3, 3, 0, 0, 0, 0, 0, 0],
    [3, 3, 0, 0, 0, 0, 0, 0, 0],
    [2, 0, 0, 0, 0, 0, 0, 0, 0]], dtype="uint8")


def geomorfones(z, res, radio_m=600.0, llano_grados=1.0):
    """Formas del relieve (1-10, ver GEOMORFONES; 0 = sin dato) mirando hasta radio_m en 8 direcciones."""
    L = max(3, int(round(radio_m / res)))
    alto, ancho = z.shape
    zp = np.pad(z.astype("float64"), L, constant_values=np.nan)
    sube = np.zeros(z.shape, "uint8")
    baja = np.zeros(z.shape, "uint8")
    with np.errstate(invalid="ignore"):
        for dr, dc in ((-1, 0), (-1, 1), (0, 1), (1, 1), (1, 0), (1, -1), (0, -1), (-1, -1)):
            paso = res * (2 ** 0.5 if dr and dc else 1.0)
            maxi = np.full(z.shape, -np.inf)
            mini = np.full(z.shape, np.inf)
            for k in range(1, L + 1):
                vecino = zp[L + k * dr:L + k * dr + alto, L + k * dc:L + k * dc + ancho]
                pend = (vecino - z) / (k * paso)            # tangente del ángulo de elevación
                maxi = np.fmax(maxi, pend)
                mini = np.fmin(mini, pend)
            # nadir - cenit = ángulo máximo + ángulo mínimo: > umbral, el terreno sube en esa dirección; < -umbral, baja
            d = np.degrees(np.arctan(maxi)) + np.degrees(np.arctan(mini))
            sube += (d > llano_grados).astype("uint8")
            baja += (d < -llano_grados).astype("uint8")
    forma = _FORMA[baja, sube]
    forma[~np.isfinite(z)] = 0
    return forma


# ----------------------------------------------------------------------------------------------- indicios minerales

MRDS_WFS = "https://mrdata.usgs.gov/services/wfs/mrds"
ESTADO_MRDS = {"Producer": "En producción", "Past Producer": "Productor histórico", "Prospect": "Prospecto",
               "Occurrence": "Indicio", "Plant": "Planta", "Unknown": "Desconocido"}


def indicios_mrds(bbox_lonlat, maximo=5000, timeout=90):
    """Indicios y yacimientos del USGS Mineral Resources Data System (MRDS) en la zona.

    Devuelve una lista de {id, nombre, estado, materias (códigos MRDS: AU, CU, LI...), lon, lat, url}.
    MRDS es mundial pero desigual: muy denso en EE. UU., disperso en el resto (y no se actualiza desde 2011).
    """
    import xml.etree.ElementTree as ET
    o, s, e, n = bbox_lonlat
    url = (f"{MRDS_WFS}?service=WFS&version=1.1.0&request=GetFeature&typeName=mrds&srsName=EPSG:4326"
           f"&bbox={s},{o},{n},{e},EPSG:4326&maxFeatures={maximo}")
    with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "ILE-QGIS"}), timeout=timeout) as r:
        raiz = ET.fromstring(r.read())
    ns = {"gml": "http://www.opengis.net/gml", "ms": "http://mapserver.gis.umn.edu/mapserver"}
    out = []
    for m in raiz.iter("{http://mapserver.gis.umn.edu/mapserver}mrds"):
        pos = m.find(".//gml:pos", ns)
        if pos is None:
            continue
        lat, lon = (float(x) for x in pos.text.split()[:2])   # EPSG:4326 en WFS 1.1: latitud primero
        txt = lambda c: (m.findtext(f"ms:{c}", default="", namespaces=ns) or "").strip()
        estado = txt("dev_stat")
        out.append({"id": txt("dep_id"), "nombre": txt("site_name"), "estado": ESTADO_MRDS.get(estado, estado),
                    "materias": ", ".join(x for x in txt("code_list").split() if x), "lon": lon, "lat": lat,
                    "url": txt("url")})
    return out


def escribir_geojson_puntos(ruta, registros):
    """GeoJSON de puntos (EPSG:4326) con los atributos de cada registro salvo lon/lat."""
    fc = {"type": "FeatureCollection", "features": [
        {"type": "Feature", "geometry": {"type": "Point", "coordinates": [r["lon"], r["lat"]]},
         "properties": {k: v for k, v in r.items() if k not in ("lon", "lat")}} for r in registros]}
    with open(ruta, "w", encoding="utf-8") as f:
        json.dump(fc, f, ensure_ascii=False)
    return ruta


# ----------------------------------------------------------------------------------------------- litología mundial (GLiM)

# GLiM, Global Lithological Map (Hartmann y Moosdorf 2012): 1,2 millones de polígonos, 16 clases de primer nivel (campo xx)
# y subclases (campo Litho). Se descarga una vez (LiMW_GIS 2015.gdb, ~1,1 GB) y se recorta aquí a la zona.
GLIM_URL = "https://www.dropbox.com/s/9vuowtebp9f1iud/LiMW_GIS%202015.gdb.zip?dl=1"
GLIM_REF = ("Hartmann J., Moosdorf N. (2012) The new global lithological map database GLiM: a representation of rock "
            "properties at the Earth surface. Geochemistry, Geophysics, Geosystems 13, Q12004.")
GLIM_CLASES = {"su": ("Sedimentos no consolidados", "#fff7bc"), "ss": ("Sedimentarias siliciclásticas", "#fdd49e"),
               "sm": ("Sedimentarias mixtas", "#fdae6b"), "sc": ("Sedimentarias carbonatadas", "#9ecae1"),
               "ev": ("Evaporitas", "#dadaeb"), "py": ("Piroclásticas", "#fa9fb5"), "mt": ("Metamórficas", "#bcbddc"),
               "pa": ("Plutónicas ácidas", "#fb6a4a"), "pi": ("Plutónicas intermedias", "#cb181d"),
               "pb": ("Plutónicas básicas", "#67000d"), "va": ("Volcánicas ácidas", "#fec44f"),
               "vi": ("Volcánicas intermedias", "#e7298a"), "vb": ("Volcánicas básicas", "#41ab5d"),
               "ig": ("Hielo y glaciares", "#ffffff"), "wb": ("Agua", "#6baed6"), "nd": ("Sin dato", "#d9d9d9")}


def glim(ruta_gdb, bbox_lonlat, destino_gpkg, poligono_wkt=None):
    """Recorta GLiM a la zona y lo guarda en GeoPackage (EPSG:4326) con el nombre de cada clase en español.

    Devuelve {clase: % de la superficie de la zona} ordenado de mayor a menor.
    """
    from osgeo import osr
    gdal.SetConfigOption("OGR_ORGANIZE_POLYGONS", "SKIP")
    ds = ogr.Open(ruta_gdb)
    if ds is None:
        raise OSError(f"No se puede abrir GLiM en {ruta_gdb}")
    capa = ds.GetLayer(0)
    srs_glim = capa.GetSpatialRef()
    srs_glim.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
    w = lectura._srs(4326)
    o, s, e, n = bbox_lonlat
    zona = ogr.CreateGeometryFromWkt(poligono_wkt or f"POLYGON(({o} {s},{e} {s},{e} {n},{o} {n},{o} {s}))")
    zona_glim = zona.Clone()
    zona_glim.Transform(osr.CoordinateTransformation(w, srs_glim))
    capa.SetSpatialFilter(zona_glim)
    a_wgs = osr.CoordinateTransformation(srs_glim, w)
    if os.path.exists(destino_gpkg):
        os.remove(destino_gpkg)
    out = ogr.GetDriverByName("GPKG").CreateDataSource(destino_gpkg)
    lyr = out.CreateLayer("litologia_glim", w, ogr.wkbMultiPolygon)
    for nombre, tipo in (("xx", ogr.OFTString), ("clase", ogr.OFTString), ("litho", ogr.OFTString), ("codigo", ogr.OFTInteger)):
        lyr.CreateField(ogr.FieldDefn(nombre, tipo))
    codigos = {k: i for i, k in enumerate(GLIM_CLASES, 1)}
    areas = {}
    for f in capa:
        g = f.GetGeometryRef()
        if g is None:
            continue
        g = g.Intersection(zona_glim)
        if g is None or g.IsEmpty():
            continue
        xx = (f.GetField("xx") or "nd").strip()
        areas[xx] = areas.get(xx, 0.0) + g.GetArea()
        g.Transform(a_wgs)
        nf = ogr.Feature(lyr.GetLayerDefn())
        nf.SetField("xx", xx)
        nf.SetField("clase", GLIM_CLASES.get(xx, (xx, ""))[0])
        nf.SetField("litho", (f.GetField("Litho") or "").strip("_ "))
        nf.SetField("codigo", codigos.get(xx, 0))
        nf.SetGeometry(ogr.ForceToMultiPolygon(g))
        lyr.CreateFeature(nf)
    out = None
    ds = None
    total = sum(areas.values()) or 1.0
    return dict(sorted(((GLIM_CLASES.get(k, (k,))[0], round(100 * v / total, 1)) for k, v in areas.items()),
                       key=lambda kv: -kv[1]))


def rasterizar_glim(gpkg, gt, epsg, forma):
    """Clase GLiM (1..16 en el orden de GLIM_CLASES; 0 = sin dato) en cada píxel de una malla."""
    alto, ancho = forma
    dst = gdal.GetDriverByName("MEM").Create("", ancho, alto, 1, gdal.GDT_Byte)
    dst.SetGeoTransform(gt)
    dst.SetProjection(lectura._srs(epsg).ExportToWkt())
    src = ogr.Open(gpkg)
    gdal.RasterizeLayer(dst, [1], src.GetLayer(0), options=["ATTRIBUTE=codigo", "ALL_TOUCHED=TRUE"])
    a = dst.GetRasterBand(1).ReadAsArray()
    src = dst = None
    return a


def en_espana(bbox_lonlat):
    o, s, e, n = bbox_lonlat
    return o >= ESPANA[0] and e <= ESPANA[2] and s >= ESPANA[1] and n <= ESPANA[3]


def zoom_macrostrat(unidades):
    """Zoom máximo útil de Macrostrat en la zona: sus teselas solo dibujan los mapas continentales (escalas tiny/small) hasta
    el zoom 8 y salen vacías por encima (comprobado en Téra, 03-11-2026). Si la zona solo tiene esos mapas, se limita a 8 y
    QGIS amplía esas teselas; si tiene mapas regionales o nacionales (medium/large), se llega a 14."""
    return 14 if any(u.get("escala") in ("medium", "large") for u in unidades or []) else 8


def uri_macrostrat(zmax=14):
    """Capa XYZ de QGIS con el mapa geológico de Macrostrat."""
    return f"type=xyz&url={MACROSTRAT_XYZ}&zmin=0&zmax={zmax}"


def uri_igme_magna():
    """Capa WMS de QGIS con el MAGNA 50 del IGME: litologías en color (capa 0) y contactos y fallas (capa 2)."""
    return ("contextualWMSLegend=0&crs=EPSG:4326&dpiMode=7&format=image/png&layers=0&layers=2&styles=default&"
            f"styles=default&url={IGME_MAGNA_WMS}")
