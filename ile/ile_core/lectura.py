"""Abrir escenas y leerlas en una malla común, ya en reflectancia.

Formatos admitidos:
    Sentinel-2 L2A  · .SAFE.zip (se lee dentro del zip, sin descomprimir) · carpeta .SAFE
                    · carpeta con TIF/JP2 sueltos (*_B02_10m.tif ...; lo que generaba el plugin v0.7)
                    · COG en la nube (Earth Search de AWS: abierto, sin credenciales; solo se descarga la ventana del AOI)
    Landsat 8/9 C2 L2 y 4-5/7 (TM/ETM+) · carpeta o .tar con *_SR_B?.TIF y *_QA_PIXEL.TIF
                      · COG en la nube (Planetary Computer de Microsoft: abierto, token anónimo)
    ASTER L1T       · COG en la nube (Planetary Computer, archivo 2000-2006): VNIR y SWIR en reflectancia TOA, térmico
                      en radiancia. (El SWIR de ASTER solo existe de 2000 a abril de 2008.)

Cada banda se guarda como (ruta GDAL, escala, offset): reflectancia = DN * escala + offset; DN 0 = sin dato.
"""
import json, os, re, tarfile, urllib.request, zipfile
from dataclasses import dataclass, field

import numpy as np
from osgeo import gdal, ogr, osr

from . import sensores as S

gdal.UseExceptions()
gdal.SetConfigOption("GDAL_DISABLE_READDIR_ON_OPEN", "EMPTY_DIR")
gdal.SetConfigOption("CPL_VSIL_CURL_ALLOWED_EXTENSIONS", ".tif,.TIF,.jp2,.xml")
gdal.SetConfigOption("GDAL_HTTP_MULTIRANGE", "YES")
gdal.SetConfigOption("GDAL_HTTP_MERGE_CONSECUTIVE_RANGES", "YES")

EARTHSEARCH = "https://earth-search.aws.element84.com/v1"


@dataclass
class Escena:
    sensor: str                      # "sentinel2" | "landsat_oli" | "landsat_tm" | "aster"
    id: str
    fecha: str                       # AAAA-MM-DD
    bandas: dict                     # banda -> (ruta_gdal, escala, offset)
    mascara: tuple = None            # ("SCL" | "QA_PIXEL", ruta_gdal)
    avisos: list = field(default_factory=list)

    def resumen(self):
        return f"{self.id} ({self.sensor}, {self.fecha}, {len(self.bandas)} bandas)"


# ----------------------------------------------------------------------------------------------- Sentinel-2

_PAT_S2 = re.compile(r"_(B0[1-9]|B1[0-2]|B8A|SCL)_(10|20|60)m\.(jp2|tif|TIF)$")


def _elige_resolucion(candidatos, banda):
    """Entre varias resoluciones de la misma banda, la nativa (la más fina disponible)."""
    nativa = S.SENTINEL2["bandas"].get(banda, (None, 20))[1]
    return sorted(candidatos, key=lambda rc: (abs(rc[0] - nativa), rc[0]))[0][1]


def _offsets_mtd(xml_texto):
    """BOA_ADD_OFFSET por banda y BOA_QUANTIFICATION_VALUE del MTD_MSIL2A.xml."""
    q = re.search(r"<BOA_QUANTIFICATION_VALUE[^>]*>([\d.]+)<", xml_texto)
    q = float(q.group(1)) if q else S.SENTINEL2["cuantificacion"]
    orden = ["B01", "B02", "B03", "B04", "B05", "B06", "B07", "B08", "B8A", "B09", "B10", "B11", "B12"]
    offs = {orden[int(i)]: float(v) for i, v in re.findall(r'<BOA_ADD_OFFSET band_id="(\d+)">(-?\d+)<', xml_texto)}
    return q, offs


def _fecha_de_nombre(nombre):
    m = re.search(r"(20\d{2})(\d{2})(\d{2})T\d{6}", nombre)
    return f"{m.group(1)}-{m.group(2)}-{m.group(3)}" if m else "desconocida"


def abrir_s2(ruta):
    """Abre una escena S2 L2A local (.SAFE.zip, carpeta .SAFE o carpeta de TIF/JP2 sueltos)."""
    avisos, xml, ficheros = [], None, []
    if ruta.lower().endswith(".zip"):
        with zipfile.ZipFile(ruta) as z:
            nombres = z.namelist()
            mtd = [n for n in nombres if n.endswith("MTD_MSIL2A.xml")]
            if mtd:
                xml = z.read(mtd[0]).decode("utf-8", "replace")
        ficheros = [(n, f"/vsizip/{ruta}/{n}") for n in nombres]
    else:
        for raiz, _, fs in os.walk(ruta):
            for f in fs:
                ficheros.append((f, os.path.join(raiz, f)))
                if f == "MTD_MSIL2A.xml":
                    with open(os.path.join(raiz, f), encoding="utf-8", errors="replace") as fh:
                        xml = fh.read()

    por_banda = {}
    for nombre, gpath in ficheros:
        m = _PAT_S2.search(nombre)
        if m:
            por_banda.setdefault(m.group(1), []).append((int(m.group(2)), gpath))
    if not por_banda:
        raise ValueError(f"No se encuentran bandas Sentinel-2 (*_B04_10m.jp2/tif) en {ruta}")

    fecha = _fecha_de_nombre(os.path.basename(ruta.rstrip("\\/")))
    if fecha == "desconocida":  # nombres propios tipo S219KDV_20241022.zip: se mira el de las bandas
        fecha = _fecha_de_nombre(next(iter(por_banda.values()))[0][1])
    if xml:
        q, offs = _offsets_mtd(xml)
    else:
        q = S.SENTINEL2["cuantificacion"]
        off = S.SENTINEL2["offset_desde_2022"] if fecha >= S.SENTINEL2["fecha_cambio_offset"] else 0.0
        offs = {}
        avisos.append(f"Sin MTD_MSIL2A.xml: offset deducido por fecha ({fecha}) = {off:.0f}. "
                      "Si la escena se reprocesó con otra línea base, revisar.")
        offs = {b: off for b in S.SENTINEL2["bandas"]}

    bandas = {}
    for b, cand in por_banda.items():
        if b == "SCL":
            continue
        bandas[b] = (_elige_resolucion(cand, b), 1.0 / q, offs.get(b, 0.0) / q)
    masc = ("SCL", _elige_resolucion(por_banda["SCL"], "B05")) if "SCL" in por_banda else None
    if masc is None:
        avisos.append("Sin capa SCL: no se enmascaran nubes ni sombras.")
    ident = os.path.basename(ruta.rstrip("\\/")).replace(".zip", "")
    return Escena("sentinel2", ident, fecha, bandas, masc, avisos)


def buscar_s2_nube(bbox_lonlat, desde, hasta, nubes_max=5.0, limite=50):
    """Busca escenas S2 L2A en Earth Search (AWS, abierto). bbox en grados (oeste, sur, este, norte)."""
    consulta = {"collections": ["sentinel-2-l2a"], "bbox": list(bbox_lonlat), "limit": limite,
                "datetime": f"{desde}T00:00:00Z/{hasta}T23:59:59Z", "query": {"eo:cloud_cover": {"lt": nubes_max}},
                "sortby": [{"field": "properties.eo:cloud_cover", "direction": "asc"}]}
    return _stac(f"{EARTHSEARCH}/search", consulta)


def abrir_s2_nube(item):
    """Escena S2 a partir de un 'item' STAC de Earth Search (los COG se leen por HTTP, solo la ventana necesaria)."""
    bandas, masc = {}, None
    for b, clave in S.SENTINEL2["earthsearch"].items():
        a = item["assets"].get(clave)
        if not a:
            continue
        ruta = "/vsicurl/" + a["href"]
        if b == "SCL":
            masc = ("SCL", ruta)
            continue
        rb = (a.get("raster:bands") or [{}])[0]
        # Earth Search sirve muchas escenas con el offset BOA YA aplicado (earthsearch:boa_offset_applied = True) aunque
        # raster:bands siga declarando offset -0.1: aplicarlo otra vez restaría 0,1 a toda la reflectancia.
        offset = 0.0 if item["properties"].get("earthsearch:boa_offset_applied") else rb.get("offset", 0.0)
        bandas[b] = (ruta, rb.get("scale", 1e-4), offset)
    p = item["properties"]
    return Escena("sentinel2", item["id"], p["datetime"][:10], bandas, masc,
                  [f"Nubes en la escena completa: {p.get('eo:cloud_cover', '?')} %"])


# ----------------------------------------------------------------------------------------------- Landsat

_PAT_LS = re.compile(r"_(SR_B[1-7]|QA_PIXEL)\.(TIF|tif)$")


def _sensor_landsat(nombre):
    """landsat_tm para Landsat 4-5 TM y 7 ETM+ (LT04, LT05, LE07); landsat_oli para 8/9."""
    return "landsat_tm" if os.path.basename(nombre.rstrip("\\/")).upper().startswith(("LT04", "LT05", "LE07")) else "landsat_oli"


def abrir_landsat(ruta):
    """Abre una escena Landsat Collection 2 Level-2 (8/9 OLI o 4-5/7 TM/ETM+; carpeta o .tar)."""
    if ruta.lower().endswith(".tar"):
        with tarfile.open(ruta) as t:
            nombres = t.getnames()
        ficheros = [(n, f"/vsitar/{ruta}/{n}") for n in nombres]
    else:
        ficheros = [(f, os.path.join(r, f)) for r, _, fs in os.walk(ruta) for f in fs]
    bandas, masc = {}, None
    sensor = _sensor_landsat(ruta)
    L = S.SENSORES[sensor]
    for nombre, gpath in ficheros:
        m = _PAT_LS.search(nombre)
        if not m:
            continue
        if m.group(1) == "QA_PIXEL":
            masc = ("QA_PIXEL", gpath)
        elif m.group(1).replace("SR_", "") in L["bandas"]:
            bandas[m.group(1).replace("SR_", "")] = (gpath, L["escala"], L["offset"])
    if not bandas:
        raise ValueError(f"No se encuentran bandas Landsat C2 L2 (*_SR_B4.TIF) en {ruta}. "
                         "Ojo: el Level-1 (sin 'SR_') no es reflectancia de superficie.")
    m = re.search(r"_(\d{4})(\d{2})(\d{2})_\d{8}_", os.path.basename(ruta))
    fecha = f"{m.group(1)}-{m.group(2)}-{m.group(3)}" if m else "desconocida"
    avisos = [] if masc else ["Sin QA_PIXEL: no se enmascaran nubes."]
    if os.path.basename(ruta.rstrip("\\/")).upper().startswith("LE07") and fecha > "2003-05-31":
        avisos.append("Landsat 7 posterior al fallo del SLC (31-05-2003): franjas sin dato; usa la mediana de varias fechas.")
    return Escena(sensor, os.path.basename(ruta.rstrip("\\/")), fecha, bandas, masc, avisos)


def abrir(ruta):
    """Detecta el tipo de escena por su contenido."""
    base = os.path.basename(ruta.rstrip("\\/")).upper()
    if base.startswith(("LC08", "LC09", "LO08", "LO09", "LT04", "LT05", "LE07")) or "_SR_B" in base:
        return abrir_landsat(ruta)
    try:
        return abrir_s2(ruta)
    except ValueError:
        return abrir_landsat(ruta)


# ----------------------------------------------------------------------------------------------- más repositorios en la nube

MPC = "https://planetarycomputer.microsoft.com/api"
REPOSITORIO = {"sentinel2": "Earth Search (AWS)", "landsat_oli": "Planetary Computer (Microsoft)",
               "landsat_tm": "Planetary Computer (Microsoft)", "aster": "Planetary Computer (Microsoft)"}
_LANDSAT_MPC = {"landsat_oli": {"B1": "coastal", "B2": "blue", "B3": "green", "B4": "red", "B5": "nir08", "B6": "swir16",
                                "B7": "swir22"},
                "landsat_tm": {"B1": "blue", "B2": "green", "B3": "red", "B4": "nir08", "B5": "swir16", "B7": "swir22"}}
_PLATAFORMAS = {"landsat_oli": ["landsat-8", "landsat-9"], "landsat_tm": ["landsat-4", "landsat-5", "landsat-7"]}
FIN_SWIR_ASTER = "2008-04-30"
ASTER_PC = ("2000-03-04", "2006-12-31")        # lo que guarda Planetary Computer (todo con SWIR)


def _stac(url, consulta):
    req = urllib.request.Request(url, data=json.dumps(consulta).encode(), headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=90) as r:
        return json.load(r)["features"]


def token_mpc(coleccion):
    """Token SAS anónimo de Planetary Computer (vale ~1 h) para leer los COG de una colección."""
    with urllib.request.urlopen(f"{MPC}/sas/v1/token/{coleccion}", timeout=60) as r:
        return json.load(r)["token"]


def buscar_landsat_nube(bbox_lonlat, desde, hasta, nubes_max=10.0, limite=100, sensor="landsat_oli"):
    """Landsat Collection 2 Level-2 en Planetary Computer (8/9, o 4-5/7 con sensor='landsat_tm'), de menos a más nubes."""
    return _stac(f"{MPC}/stac/v1/search", {
        "collections": ["landsat-c2-l2"], "bbox": list(bbox_lonlat), "limit": limite,
        "datetime": f"{desde}T00:00:00Z/{hasta}T23:59:59Z",
        "query": {"eo:cloud_cover": {"lt": nubes_max}, "platform": {"in": _PLATAFORMAS[sensor]}},
        "sortby": [{"field": "properties.eo:cloud_cover", "direction": "asc"}]})


def abrir_landsat_nube(item, token):
    """Escena Landsat a partir de un item STAC de Planetary Computer (se lee solo la ventana necesaria)."""
    sensor = "landsat_tm" if item["properties"].get("platform") in _PLATAFORMAS["landsat_tm"] else "landsat_oli"
    L, bandas = S.SENSORES[sensor], {}
    for b, clave in _LANDSAT_MPC[sensor].items():
        a = item["assets"].get(clave)
        if a:
            rb = (a.get("raster:bands") or [{}])[0]
            bandas[b] = (f"/vsicurl/{a['href']}?{token}", rb.get("scale", L["escala"]), rb.get("offset", L["offset"]))
    qa = item["assets"].get("qa_pixel")
    p = item["properties"]
    avisos = [f"Nubes en la escena completa: {p.get('eo:cloud_cover', '?')} %"]
    if p.get("platform") == "landsat-7" and p["datetime"][:10] > "2003-05-31":
        avisos.append("Landsat 7 posterior al fallo del SLC (31-05-2003): franjas sin dato; usa la mediana de varias fechas.")
    return Escena(sensor, item["id"], p["datetime"][:10], bandas,
                  ("QA_PIXEL", f"/vsicurl/{qa['href']}?{token}") if qa else None, avisos)


def buscar_aster_nube(bbox_lonlat, desde, hasta, nubes_max=10.0, limite=100):
    """Escenas ASTER L1T diurnas (con VNIR) en Planetary Computer. Primero las que tienen SWIR, luego por nubes."""
    items = _stac(f"{MPC}/stac/v1/search", {
        "collections": ["aster-l1t"], "bbox": list(bbox_lonlat), "limit": limite,
        "datetime": f"{desde}T00:00:00Z/{hasta}T23:59:59Z",
        "query": {"eo:cloud_cover": {"lte": nubes_max}, "view:sun_elevation": {"gt": 0}},
        "sortby": [{"field": "properties.eo:cloud_cover", "direction": "asc"}]})
    items = [i for i in items if "VNIR" in i["assets"]]
    return sorted(items, key=lambda i: ("SWIR" not in i["assets"], i["properties"].get("eo:cloud_cover", 100)))


def _ganancias_aster(item, token):
    """Ganancia de cada banda (HGH/NOR/LO1/LO2) del XML de la escena; si no se puede leer, NOR."""
    try:
        with urllib.request.urlopen(item["assets"]["xml"]["href"] + "?" + token, timeout=60) as r:
            xml = r.read().decode("utf-8", "replace")
        m = re.search(r"<PSAName>ASTERGains</PSAName>\s*<PSAValue>([^<]+)</PSAValue>", xml)
        return dict(x.split()[:2] for x in m.group(1).split(",") if len(x.split()) >= 2) if m else {}
    except (OSError, KeyError, AttributeError):
        return {}


def abrir_aster_nube(item, token):
    """Escena ASTER L1T con cada banda como VRT en memoria (los COG de PC traen 3, 6 y 5 bandas por recurso).

    VNIR y SWIR: reflectancia TOA = π · (DN - 1) · UCC · d² / (ESUN · cos θz)  -> escala y offset por banda.
    TIR: radiancia (DN - 1) · UCC; los índices térmicos son cocientes, no necesitan emisividad.
    """
    from datetime import date
    A, p = S.ASTER, item["properties"]
    f = date.fromisoformat(p["datetime"][:10])
    d = 1 - 0.01672 * np.cos(np.radians(0.9856 * (f.timetuple().tm_yday - 4)))      # distancia Tierra-Sol (UA)
    cos_z = float(np.cos(np.radians(90.0 - p["view:sun_elevation"])))
    ganancias = _ganancias_aster(item, token)
    bandas, avisos = {}, ["Reflectancia en el techo de la atmósfera (TOA, sin corrección atmosférica): los cocientes la "
                          "toleran bien, pero no se comparan valores absolutos con Sentinel-2 o Landsat.",
                          "ASTER no trae máscara de nubes: elige escenas despejadas sobre la zona."]
    for recurso, nombres in A["assets"].items():
        if recurso not in item["assets"]:
            continue
        ds = gdal.Open(f"/vsicurl/{item['assets'][recurso]['href']}?{token}")
        for k, b in enumerate(nombres[:ds.RasterCount], 1):
            vrt = f"/vsimem/ile_core/{item['id']}_{b}.vrt"
            gdal.Translate(vrt, ds, format="VRT", bandList=[k])
            ucc = A["ucc"][b].get(ganancias.get(b[1:], "NOR"), A["ucc"][b]["NOR"])
            escala = np.pi * ucc * d ** 2 / (A["esun"][b] * cos_z) if b in A["esun"] else ucc
            bandas[b] = (vrt, float(escala), -float(escala))
        ds = None
    if "SWIR" not in item["assets"]:
        avisos.append("Escena sin SWIR (el detector SWIR de ASTER falló en abril de 2008): solo índices del visible, "
                      "NIR y térmico. Para Al-OH, Mg-OH y carbonatos busca entre 2000 y 2008.")
    return Escena("aster", item["id"], p["datetime"][:10], bandas, None, avisos)


def buscar_nube(sensor, bbox_lonlat, desde, hasta, nubes_max=10.0, limite=100):
    """Busca escenas del sensor en su repositorio abierto. Devuelve items STAC."""
    if sensor in _PLATAFORMAS:
        return buscar_landsat_nube(bbox_lonlat, desde, hasta, nubes_max, limite, sensor)
    f = {"sentinel2": buscar_s2_nube, "aster": buscar_aster_nube}[sensor]
    return f(bbox_lonlat, desde, hasta, nubes_max, limite)


def abrir_nube(sensor, items):
    """Escenas listas para leer a partir de los items STAC (pide el token de Planetary Computer una sola vez)."""
    if sensor == "sentinel2":
        return [abrir_s2_nube(i) for i in items]
    if sensor in _PLATAFORMAS:
        token = token_mpc("landsat-c2-l2")
        return [abrir_landsat_nube(i, token) for i in items]
    token = token_mpc("aster-l1t")
    return [abrir_aster_nube(i, token) for i in items]


def elegir_fechas(items, n):
    """Las n mejores fechas: primero las completas (ASTER con SWIR, Landsat 7 sin franjas); después, menos nubes en la
    peor tesela del día.

    Si la zona cae en varias teselas se usan TODAS las de ese día (mosaico). Devuelve [(fecha, [items])].
    """
    por_fecha = {}
    for it in items:
        por_fecha.setdefault(it["properties"]["datetime"][:10], []).append(it)

    def defectuosa(i):
        p = i["properties"]
        if i.get("collection") == "aster-l1t":
            return "SWIR" not in i["assets"]                                            # ASTER sin SWIR (desde 2008)
        return p.get("platform") == "landsat-7" and p["datetime"][:10] > "2003-05-31"   # Landsat 7 con franjas (SLC)

    def calidad(f):
        g = por_fecha[f]
        return any(defectuosa(i) for i in g), max(i["properties"].get("eo:cloud_cover", 100) for i in g)
    fechas = sorted(sorted(por_fecha, key=calidad)[:n])
    return [(f, sorted(por_fecha[f], key=lambda i: i["id"])) for f in fechas]


def utm_de(bbox_lonlat):
    """EPSG del huso UTM del centro de la zona."""
    lon, lat = (bbox_lonlat[0] + bbox_lonlat[2]) / 2, (bbox_lonlat[1] + bbox_lonlat[3]) / 2
    return (32600 if lat >= 0 else 32700) + int((lon + 180) // 6) + 1


# ----------------------------------------------------------------------------------------------- lectura en malla común

def _srs(epsg):
    s = osr.SpatialReference()
    s.ImportFromEPSG(int(epsg))
    s.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
    return s


def epsg_de(escena):
    """EPSG de la primera banda de la escena."""
    ds = gdal.Open(next(iter(escena.bandas.values()))[0])
    s = osr.SpatialReference(wkt=ds.GetProjection())
    s.AutoIdentifyEPSG()
    return int(s.GetAuthorityCode(None))


def leer(escena, bandas=None, res=20.0, limites=None, epsg_limites=None, epsg_salida=None, poligono_wkt=None,
         mascara_valida=S.SCL_VALIDO_POR_DEFECTO):
    """Lee bandas en reflectancia sobre una malla común.

    limites: (minx, miny, maxx, maxy) en epsg_limites (por defecto, el de la escena). None = escena completa.
    poligono_wkt: si se da (en epsg_limites), se enmascara lo que caiga fuera.
    Devuelve (dict banda -> array float32 con NaN donde no hay dato válido, geotransform, wkt_proyeccion).
    """
    bandas = bandas or list(escena.bandas)
    faltan = [b for b in bandas if b not in escena.bandas]
    if faltan:
        raise KeyError(f"La escena {escena.id} no tiene las bandas {faltan}")
    epsg_out = epsg_salida or epsg_de(escena)
    opciones = dict(format="MEM", xRes=res, yRes=res, dstSRS=_srs(epsg_out).ExportToWkt(), targetAlignedPixels=True,
                    srcNodata=0, dstNodata=0, multithread=True)
    if limites is not None:
        opciones.update(outputBounds=limites, outputBoundsSRS=_srs(epsg_limites or epsg_out).ExportToWkt())

    def warp(ruta, alg):
        try:
            return gdal.Warp("", ruta, resampleAlg=alg, **opciones)
        except RuntimeError as e:
            if "illegal" in str(e) or "larger than zero" in str(e):
                raise ValueError("La zona de estudio no se solapa con la escena (o es demasiado pequeña).") from e
            raise

    datos, gt, wkt, valido = {}, None, None, None
    for b in bandas:
        ruta, escala, offset = escena.bandas[b]
        nativa = S.SENSORES[escena.sensor]["bandas"].get(b, (None, res))[1]
        ds = warp(ruta, "average" if nativa < res else "bilinear")
        dn = ds.GetRasterBand(1).ReadAsArray().astype("float32")
        gt, wkt = ds.GetGeoTransform(), ds.GetProjection()
        refl = dn * escala + offset
        refl[dn == 0] = np.nan
        datos[b] = refl
        ds = None

    if escena.mascara:
        tipo, ruta = escena.mascara
        dsm = warp(ruta, "near")  # mantener la referencia: si no, GDAL libera el dataset antes de leer
        m = dsm.GetRasterBand(1).ReadAsArray()
        dsm = None
        if tipo == "SCL":
            valido = np.isin(m, list(mascara_valida))
        else:
            malos = sum(1 << bit for bit in S.SENSORES[escena.sensor].get("qa_bits_invalidos",
                                                                          S.LANDSAT_C2L2["qa_bits_invalidos"]))
            valido = (m & malos) == 0
        for b in datos:
            datos[b][~valido] = np.nan

    if poligono_wkt:
        alto, ancho = next(iter(datos.values())).shape
        dst = gdal.GetDriverByName("MEM").Create("", ancho, alto, 1, gdal.GDT_Byte)
        dst.SetGeoTransform(gt)
        dst.SetProjection(wkt)
        mem = ogr.GetDriverByName("Memory").CreateDataSource("")
        capa = mem.CreateLayer("aoi", _srs(epsg_limites or epsg_out))
        f = ogr.Feature(capa.GetLayerDefn())
        f.SetGeometry(ogr.CreateGeometryFromWkt(poligono_wkt))
        capa.CreateFeature(f)
        gdal.RasterizeLayer(dst, [1], capa, burn_values=[1])
        dentro = dst.GetRasterBand(1).ReadAsArray() == 1
        for b in datos:
            datos[b][~dentro] = np.nan
    return datos, gt, wkt
