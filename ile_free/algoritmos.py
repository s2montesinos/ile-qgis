"""Algoritmos de Processing de ILE Free: se ejecutan en segundo plano, admiten lotes y el Modelador gráfico.

Dos entradas, nada más:
  · «Calcular ILE desde la nube»: se elige el satélite (Sentinel-2, Landsat 8/9, Landsat 4-5/7 o ASTER) y se lee solo la zona
    de estudio de su archivo abierto, sin descargar escenas.
  · «Calcular ILE sobre una escena descargada» (Sentinel-2 o Landsat).
La lista de índices es la de todos los satélites, marcada con a cuáles se aplica; con cada satélite se calcula lo que admite.
"""
import os

from qgis.core import (QgsCoordinateReferenceSystem, QgsCoordinateTransform, QgsGeometry, QgsProcessing,
                       QgsProcessingAlgorithm, QgsProcessingContext, QgsProcessingException,
                       QgsProcessingOutputMultipleLayers, QgsProcessingParameterBoolean, QgsProcessingParameterDateTime,
                       QgsProcessingParameterEnum, QgsProcessingParameterExtent, QgsProcessingParameterFeatureSource,
                       QgsProcessingParameterAuthConfig, QgsProcessingParameterFile,
                       QgsProcessingParameterFolderDestination, QgsProcessingParameterNumber, QgsProcessingUtils)
from qgis.PyQt.QtCore import QDate, QDateTime
from qgis.PyQt.QtGui import QIcon

from . import motor
from .estilo import EstiloAlCargar
from .ile_core import aster_l2, catalogo, indices, lectura
from .i18n import tr, traducir_catalogo

CAT = traducir_catalogo(catalogo.cargar())
NIVEL = "free"
ICONO = os.path.join(os.path.dirname(__file__), "icon.png")


def icono():
    """Icono de ILE con un dibujo propio por tamaño: los pequeños (barra de QGIS) sin la curva, para que se lean."""
    carpeta = os.path.dirname(__file__)
    i = QIcon()
    for f in sorted(os.listdir(carpeta)):
        if f.startswith("icono_") and f.endswith(".png"):
            i.addFile(os.path.join(carpeta, f))
    i.addFile(ICONO)
    return i

# Satélites: (clave interna, nombre, abreviatura en las listas, resolución automática, archivo del repositorio o None)
SATELITES = [("sentinel2", "Sentinel-2", "S2", 20.0, None),
             ("landsat_oli", "Landsat 8/9", "L8/9", 30.0, None),
             ("landsat_tm", tr("Landsat 4-5 TM / 7 ETM+ (archivo 1984-2013)"), "L4-7", 30.0, ("1984-03-01", "2013-04-06")),
             ("aster", tr('ASTER (SWIR y térmico, archivo 2000-2006)'), "ASTER", 30.0, lectura.ASTER_PC)]
CLAVES = [s[0] for s in SATELITES]
RESOLUCIONES = [None, 10.0, 15.0, 20.0, 30.0, 90.0]           # None = automática (la del satélite)
RES_MINIMA = {"landsat_oli": 30.0, "landsat_tm": 30.0, "aster": 15.0}


def _todos(funcion, sensores=CLAVES):
    """Elementos del catálogo de cualquiera de los sensores, en el orden del catálogo, con los sensores a los que se aplican."""
    out = {}
    for s in sensores:
        for i in funcion(CAT, s, NIVEL):
            out.setdefault(i["id"], (i, []))[1].append(s)
    orden = {x["id"]: k for k, x in enumerate(CAT["indices"] + CAT.get("acp", []) + CAT["rgb"])}
    return [out[k] for k in sorted(out, key=orden.get)]


def _etiqueta(item, sensores, todos=CLAVES):
    if set(sensores) >= set(todos):
        return item["nombre"]
    abrev = [a for clave, _, a, _, _ in SATELITES if clave in sensores]
    return f"{item['nombre']}  [{'solo ' if len(abrev) == 1 else ''}{', '.join(abrev)}]"


def _ayuda_indices(indices, acps):
    # Panel de ayuda del diálogo: qué realza y qué no distingue cada índice, por familias; las fórmulas van en ayuda.html
    familias = {}
    for i, sensores in indices + acps:
        familias.setdefault(i["familia"], []).append((i, sensores))
    bloques = "".join(
        f"<p><b>{f}</b></p><ul>" + "".join(
            f"<li><b>{_etiqueta(i, s)}</b>: {i.get('lectura') or i['que_mide']} <i>No distingue: {i['que_no_distingue']}</i> "
            f"({i['referencia']})</li>" for i, s in lista) + "</ul>" for f, lista in familias.items())
    return (tr('<p>Un índice multiespectral mide una <b>familia</b> de absorciones, no un mineral concreto.</p>{a0}<p><b>Estilos.</b> Cada índice se carga con dos estilos (clic derecho en la capa &gt; Estilos): <i>Anomalías</i>, transparente salvo donde el valor se aparta de lo normal en la zona (z robusto ≥ 1,5), y <i>Continuo</i>, con la rampa de su familia entre los percentiles 2 y 98. Debajo va el color natural de la escena como referencia, y todo queda en un grupo con el nombre del satélite y la fecha.</p>').format(a0=bloques))


class _Base(QgsProcessingAlgorithm):
    EXTENSION, CAPA_AOI, RES, INDICES, ACP, RGB, NATURAL, NUBES, SUELO, SALIDA, CAPAS = (
        "EXTENSION", "CAPA_AOI", "RESOLUCION", "INDICES", "ACP", "RGB", "COLOR_NATURAL", "MASCARA_NUBES",
        "SOLO_SUELO_DESNUDO", "CARPETA_SALIDA", "CAPAS")
    SENSORES = tuple(CLAVES)

    def __init__(self):
        super().__init__()
        self.lista_indices = _todos(catalogo.indices, self.SENSORES)
        self.lista_acp = _todos(catalogo.acps, self.SENSORES)
        self.lista_rgb = _todos(catalogo.rgbs, self.SENSORES)

    def group(self):
        return tr('Índices litológicos')

    def groupId(self):
        return "indices"

    def icon(self):
        return icono()

    def _comunes(self):
        etiqueta = lambda par: _etiqueta(par[0], par[1], self.SENSORES)
        self.addParameter(QgsProcessingParameterFeatureSource(
            self.CAPA_AOI, tr('Zona de estudio: capa de polígonos (recorta por su contorno; respeta la selección)'),
            [QgsProcessing.TypeVectorPolygon], optional=True))
        self.addParameter(QgsProcessingParameterExtent(self.EXTENSION, tr('… o rectángulo de la zona de estudio'), optional=True))
        self.addParameter(QgsProcessingParameterEnum(
            self.RES, tr('Resolución de salida'), defaultValue=0,
            options=[tr('Automática (la del satélite: 20 m Sentinel-2, 30 m Landsat y ASTER)')] + [f"{r:.0f} m" for r in RESOLUCIONES[1:]]))
        self.addParameter(QgsProcessingParameterEnum(self.INDICES, tr('Índices (cocientes de bandas)'),
                                                     options=[etiqueta(p) for p in self.lista_indices], allowMultiple=True,
                                                     optional=True, defaultValue=list(range(len(self.lista_indices)))))
        self.addParameter(QgsProcessingParameterEnum(self.ACP, tr('Componentes principales dirigidas (Crósta)'),
                                                     options=[etiqueta(p) for p in self.lista_acp], allowMultiple=True,
                                                     optional=True, defaultValue=list(range(len(self.lista_acp)))))
        self.addParameter(QgsProcessingParameterEnum(self.RGB, tr('Composiciones RGB'), options=[etiqueta(p) for p in self.lista_rgb],
                                                     allowMultiple=True, optional=True, defaultValue=[0]))
        self.addParameter(QgsProcessingParameterBoolean(self.NATURAL, tr('Añadir la imagen en color natural de fondo'), True))
        self.addParameter(QgsProcessingParameterBoolean(self.NUBES, tr('Quitar nubes y sombras (SCL / QA_PIXEL)'), True))
        self.addParameter(QgsProcessingParameterBoolean(self.SUELO, tr('Solo suelo desnudo (quitar vegetación, agua y sombra)'), True))
        self.addParameter(QgsProcessingParameterFolderDestination(self.SALIDA, tr('Carpeta de resultados')))
        self.addOutput(QgsProcessingOutputMultipleLayers(self.CAPAS, tr('Capas generadas')))

    def _aoi(self, parameters, context):
        """Zona de estudio en grados (EPSG:4326): (bbox, wkt_del_polígono | None), o (None, None) si no se indica.

        Prioridad: capa de polígonos (se recorta por su contorno; si hay selección, solo lo seleccionado) > rectángulo.
        """
        wgs84 = QgsCoordinateReferenceSystem("EPSG:4326")
        if parameters.get(self.CAPA_AOI):
            fuente = self.parameterAsSource(parameters, self.CAPA_AOI, context)
            geoms = [f.geometry() for f in fuente.getFeatures() if f.hasGeometry()] if fuente else []
            if not geoms:
                raise QgsProcessingException(tr('La capa de la zona de estudio no tiene polígonos (¿selección vacía?).'))
            g = QgsGeometry.unaryUnion(geoms)
            g.transform(QgsCoordinateTransform(fuente.sourceCrs(), wgs84, context.transformContext()))
            r = g.boundingBox()
            return (r.xMinimum(), r.yMinimum(), r.xMaximum(), r.yMaximum()), g.asWkt()
        if not parameters.get(self.EXTENSION):
            return None, None
        r = self.parameterAsExtent(parameters, self.EXTENSION, context)
        crs = self.parameterAsExtentCrs(parameters, self.EXTENSION, context)
        if r.isEmpty():
            return None, None
        r = QgsCoordinateTransform(crs, wgs84, context.transformContext()).transformBoundingBox(r)
        return (r.xMinimum(), r.yMinimum(), r.xMaximum(), r.yMaximum()), None

    def _ejecutar(self, escenas, parameters, context, feedback, aoi, poligono=None, epsg_salida=None, termico=None):
        resultados = self._calcular(escenas, parameters, context, feedback, aoi, poligono, epsg_salida, termico=termico)
        self._cargar(resultados, context)
        if resultados:
            feedback.pushInfo(tr('Cada índice trae dos estilos: «Anomalías» y «Continuo» (clic derecho en la capa > Estilos).'))
        return {self.CAPAS: [r["ruta"] for r in resultados]}

    def _calcular(self, escenas, parameters, context, feedback, aoi, poligono=None, epsg_salida=None, ids=None, ids_acp=None,
                  ids_rgb=None, carpeta=None, termico=None):
        """Índices, ACP y RGB elegidos en el diálogo (o los ids que se pasen) sobre las escenas. Devuelve los resultados."""
        sensor = escenas[0].sensor
        res = RESOLUCIONES[self.parameterAsEnum(parameters, self.RES, context)]
        if res is None:
            res = next(s[3] for s in SATELITES if s[0] == sensor)
        minima = RES_MINIMA.get(sensor, 0.0)
        if res < minima:
            feedback.pushInfo(tr('{a0} no baja de {a1:.0f} m: se calcula a {a2:.0f} m.').format(a0=motor.NOMBRE_SENSOR[sensor], a1=minima, a2=minima))
            res = minima
        feedback.pushInfo(tr('Resolución de salida: {a0:.0f} m').format(a0=res))
        if ids is None:
            ids = [self.lista_indices[k][0]["id"] for k in self.parameterAsEnums(parameters, self.INDICES, context)]
            ids_acp = [self.lista_acp[k][0]["id"] for k in self.parameterAsEnums(parameters, self.ACP, context)]
            ids_rgb = [self.lista_rgb[k][0]["id"] for k in self.parameterAsEnums(parameters, self.RGB, context)]
            ajenos = [i for i, s in self.lista_indices if i["id"] in ids and sensor not in s]
            if ajenos:
                feedback.pushInfo(tr('{a0} de los índices elegidos son de otro satélite y no se calculan con {a1}.').format(a0=len(ajenos), a1=motor.NOMBRE_SENSOR[sensor]))
        carpeta = carpeta or self.parameterAsString(parameters, self.SALIDA, context)
        try:
            return motor.calcular(
                escenas, carpeta, ids, ids_rgb or [], res=res, limites=aoi, epsg_limites=4326 if aoi else None,
                epsg_salida=epsg_salida, poligono_wkt=poligono, ids_acp=ids_acp or [],
                color_natural=self.parameterAsBool(parameters, self.NATURAL, context),
                mascara_nubes=self.parameterAsBool(parameters, self.NUBES, context),
                solo_suelo_desnudo=self.parameterAsBool(parameters, self.SUELO, context), nivel=NIVEL,
                progreso=feedback.setProgress, cancelado=feedback.isCanceled, log=feedback.pushInfo, termico=termico)
        except (ValueError, KeyError, RuntimeError, OSError) as e:
            raise QgsProcessingException(str(e))

    def _cargar(self, resultados, context, salida_capas=None):
        """Carga los resultados al terminar: en su grupo, en orden, con nombre legible y su estilo."""
        for r in resultados:
            detalles = QgsProcessingContext.LayerDetails(r["nombre"], context.project(), salida_capas or self.CAPAS)
            # Nombre legible aunque QGIS tenga activado «preferir el nombre del fichero» (opción por defecto)
            detalles.forceName = True
            if r.get("tipo") in ("tabla", "indicios", "litologia", "clases_ile"):
                detalles.layerTypeHint = QgsProcessingUtils.LayerHint.Vector
            # Grupo y orden en el panel de capas (QGIS 3.32 o posterior; en versiones anteriores se cargan sueltas)
            if hasattr(detalles, "groupName"):
                detalles.groupName = r["grupo"]
            if hasattr(detalles, "layerSortKey"):
                detalles.layerSortKey = r["orden"]
            context.addLayerToLoadOnCompletion(r["ruta"], detalles)
            if r.get("tipo") != "tabla":
                context.layerToLoadOnCompletionDetails(r["ruta"]).setPostProcessor(EstiloAlCargar(r))


class ILENube(_Base):
    """Busca en el repositorio abierto del satélite elegido y lee SOLO la zona de estudio (no se descargan escenas)."""
    SATELITE, DESDE, HASTA, NUBES_MAX, N = "SATELITE", "FECHA_DESDE", "FECHA_HASTA", "NUBES_MAX", "N_ESCENAS"

    def name(self):
        return "ile_nube"

    def displayName(self):
        return tr('Calcular ILE desde la nube (Sentinel-2, Landsat o ASTER)')

    def shortHelpString(self):
        return (tr('<p>Busca escenas del satélite elegido en su archivo abierto (sin cuenta) y lee <b>solo la zona de estudio</b>: no se descarga la escena entera. Con varias fechas hace la <b>mediana por píxel</b> (reduce nubes residuales, polvo y ruido; para geología conviene la estación seca); si la zona cae en varias teselas del mismo día, las une.</p><ul><li><b>Sentinel-2</b> (Earth Search, AWS): 10-20 m, desde 2017.</li><li><b>Landsat 8/9</b> (Planetary Computer): 30 m, desde 2013.</li><li><b>Landsat 4-5 / 7</b> (Planetary Computer): archivo 1984-2013, útil para ver el terreno antes de obras, cultivos o embalses; se prefieren escenas sin las franjas de Landsat 7 (desde junio de 2003).</li><li><b>ASTER</b> (Planetary Computer, 2000-2006): el único gratuito con 6 bandas SWIR y 5 térmicas; separa Al-OH de micas y arcillas, caolinita, alunita, Mg-OH y carbonatos, y ve cuarzo, sílice, carbonatos y rocas máficas en el térmico (90 m). Reflectancia en el techo de la atmósfera y sin máscara de nubes: elige escenas despejadas.</li></ul><p>La lista de índices es la de todos los satélites; entre corchetes, a cuáles se aplica. Con cada satélite se calcula lo que admite. Si las fechas quedan fuera del archivo de Landsat 4-5/7 o de ASTER, se usa el archivo completo.</p>') + tr('<p><b>ASTER térmico</b>: sin cuenta, los índices térmicos se calculan con la radiancia en el sensor (L1T). Con una <b>cuenta gratuita de NASA Earthdata</b> (urs.earthdata.nasa.gov), guardada en QGIS como configuración de autenticación de tipo «Básica» y elegida en el parámetro opcional, se usa la <b>emisividad de superficie AST_05</b> (algoritmo TES), sobre la que se definieron esos índices: se descargan unos 6 MB por escena y se guardan en el perfil de QGIS.</p>')
                + _ayuda_indices(self.lista_indices, self.lista_acp))

    def initAlgorithm(self, config=None):
        self.addParameter(QgsProcessingParameterEnum(self.SATELITE, tr("Satélite"), options=[s[1] for s in SATELITES], defaultValue=0))
        hoy = QDate.currentDate()
        self.addParameter(QgsProcessingParameterDateTime(self.DESDE, tr("Desde"), QgsProcessingParameterDateTime.Date,
                                                         defaultValue=QDateTime(hoy.addYears(-1))))
        self.addParameter(QgsProcessingParameterDateTime(self.HASTA, tr("Hasta"), QgsProcessingParameterDateTime.Date,
                                                         defaultValue=QDateTime(hoy)))
        self.addParameter(QgsProcessingParameterNumber(self.NUBES_MAX, tr('Nubosidad máxima de la escena (%)'),
                                                       QgsProcessingParameterNumber.Double, 10.0, minValue=0, maxValue=100))
        self.addParameter(QgsProcessingParameterNumber(self.N, tr('Número de fechas para la mediana (1 = la mejor)'),
                                                       QgsProcessingParameterNumber.Integer, 1, minValue=1, maxValue=10))
        self._comunes()
        self._parametros_ast05()

    def checkParameterValues(self, parameters, context):
        # Validación en el diálogo, antes de lanzar nada
        if not parameters.get(self.CAPA_AOI) and not parameters.get(self.EXTENSION):
            return False, tr('Indica la zona de estudio: una capa de polígonos o un rectángulo.')
        # parameterAs... aplica los valores por defecto de lo que no se haya indicado
        desde = self.parameterAsDateTime(parameters, self.DESDE, context)
        hasta = self.parameterAsDateTime(parameters, self.HASTA, context)
        if desde.isValid() and hasta.isValid() and desde > hasta:
            return False, tr("La fecha «Desde» es posterior a «Hasta».")
        if not (self.parameterAsEnums(parameters, self.INDICES, context) or self.parameterAsEnums(parameters, self.ACP, context)
                or self.parameterAsEnums(parameters, self.RGB, context)):
            return False, tr('Elige al menos un índice, una componente principal o una composición RGB.')
        return super().checkParameterValues(parameters, context)

    def processAlgorithm(self, parameters, context, feedback):
        escenas, aoi, poligono = self._buscar(parameters, context, feedback)
        ids = [self.lista_indices[k][0]["id"] for k in self.parameterAsEnums(parameters, self.INDICES, context)]
        termico = self._termico(escenas, parameters, context, feedback, ids)
        # Proyección: huso UTM del centro de la zona (las teselas de otro huso se reproyectan al leer)
        return self._ejecutar(escenas, parameters, context, feedback, aoi, poligono, epsg_salida=lectura.utm_de(aoi),
                              termico=termico)

    def _buscar(self, parameters, context, feedback):
        """Busca y abre las mejores escenas del satélite elegido para la zona. Devuelve (escenas, aoi, polígono)."""
        sensor, nombre, _, _, archivo = SATELITES[self.parameterAsEnum(parameters, self.SATELITE, context)]
        aoi, poligono = self._aoi(parameters, context)
        if not aoi:
            raise QgsProcessingException(tr('Indica la zona de estudio: una capa de polígonos o un rectángulo.'))
        desde = self.parameterAsDateTime(parameters, self.DESDE, context).date().toString("yyyy-MM-dd")
        hasta = self.parameterAsDateTime(parameters, self.HASTA, context).date().toString("yyyy-MM-dd")
        if archivo and (hasta < archivo[0] or desde > archivo[1]):
            feedback.pushInfo(tr('Las fechas {a0} → {a1} quedan fuera del archivo de {a2}: se usa el archivo completo ({a3} → {a4}).').format(a0=desde, a1=hasta, a2=nombre, a3=archivo[0], a4=archivo[1]))
            desde, hasta = archivo
        nubes = self.parameterAsDouble(parameters, self.NUBES_MAX, context)
        n = self.parameterAsInt(parameters, self.N, context)
        repo = lectura.REPOSITORIO[sensor]
        feedback.pushInfo(tr("Buscando {s} {d} → {h}, nubes ≤ {n} % en {r}").format(s=nombre, d=desde, h=hasta,
                                                                                    n=f"{nubes:g}", r=repo))
        try:
            items = lectura.buscar_nube(sensor, aoi, desde, hasta, nubes, 100)
        except OSError as e:
            raise QgsProcessingException(tr('No se pudo consultar {a0}: {a1}').format(a0=repo, a1=e))
        if not items:
            raise QgsProcessingException(tr('No hay escenas con esas condiciones. Amplía fechas o nubosidad.'))
        elegidas = lectura.elegir_fechas(items, n)
        for f, grupo in elegidas:
            peor = max(i["properties"].get("eo:cloud_cover", 0) for i in grupo)
            feedback.pushInfo(f"  {f}: {', '.join(i['id'] for i in grupo)}  (nubes ≤ {peor:g} %)")
        try:
            escenas = lectura.abrir_nube(sensor, [i for _, g in elegidas for i in g])
        except (OSError, RuntimeError) as e:
            raise QgsProcessingException(tr('No se pudieron abrir las escenas: {a0}').format(a0=e))
        return escenas, aoi, poligono

    EARTHDATA = "EARTHDATA"

    def _parametros_ast05(self):
        """Cuenta de NASA Earthdata (opcional, solo ASTER): con ella los índices térmicos usan la emisividad AST_05."""
        self.addParameter(QgsProcessingParameterAuthConfig(
            self.EARTHDATA, tr("Cuenta de NASA Earthdata (opcional, solo ASTER): emisividad AST_05 en los índices térmicos"),
            optional=True))

    def _termico(self, escenas, parameters, context, feedback, ids=None):
        """De dónde salen las bandas térmicas de ASTER (motor.calcular, «termico»): None = radiancia L1T.

        Solo con ASTER, si algún índice elegido usa las bandas 10-14 (ids None = todos) y hay cuenta de Earthdata: busca el
        gránulo AST_05 de cada escena, lo descarga (unos 6 MB por escena; caché en el perfil de QGIS) y cambia las bandas.
        Cualquier problema (sin gránulo, cuenta rechazada, sin conexión) se avisa y se sigue con la radiancia."""
        if not escenas or escenas[0].sensor != "aster" or not _usa_termico(ids):
            return None
        cfg = self.parameterAsString(parameters, self.EARTHDATA, context)
        if not cfg:
            feedback.pushInfo(tr("Índices térmicos de ASTER con la radiancia en el sensor (L1T). Con una cuenta de NASA "
                                 "Earthdata (parámetro opcional) se usa la emisividad de superficie AST_05."))
            return None
        token = self._token_earthdata(cfg, feedback)
        if not token:
            return None
        feedback.pushInfo(tr("Emisividad AST_05: buscando y descargando los gránulos de {n} escena(s)…").format(n=len(escenas)))
        termico, motivo, detalle = aster_l2.sustituir_termico(escenas, _carpeta_ast05(), token)
        if termico is None:
            avisos = {"catalogo": tr("no se pudo consultar el catálogo de la NASA ({d})"),
                      "sin_granulo": tr("la escena {d} no tiene gránulo AST_05 (no se mezclan fechas en emisividad y en "
                                        "radiancia)"),
                      "cuenta": tr("NASA Earthdata no acepta la cuenta"),
                      "descarga": tr("falló la descarga ({d})")}
            if motivo in avisos:
                feedback.pushWarning(tr("Emisividad AST_05: {m}. Se queda la radiancia L1T.").format(
                    m=avisos[motivo].format(d=detalle)))
            return None
        termico["fuente"] = tr(aster_l2.FUENTE)
        feedback.pushInfo(tr("Bandas térmicas 10-14: emisividad AST_05 ({g}).").format(g=", ".join(termico["granulos"])))
        return termico

    def _token_earthdata(self, cfg, feedback):
        """Token de NASA Earthdata a partir de la configuración de autenticación de QGIS (tipo «Básica»: usuario y
        contraseña de Earthdata; o, sin usuario, un token de Earthdata en la contraseña). No se escribe en ningún sitio."""
        usuario, clave = _cuenta_qgis(cfg)
        if not clave:
            feedback.pushWarning(tr("La configuración de autenticación elegida no tiene usuario y contraseña (use el tipo "
                                    "«Básica»): se queda la radiancia L1T."))
            return None
        if not usuario and clave.startswith("eyJ"):
            return clave
        try:
            return aster_l2.pedir_token(usuario, clave)
        except aster_l2.SinCuenta:
            feedback.pushWarning(tr("NASA Earthdata no acepta ese usuario y contraseña (si la cuenta es nueva, confirme antes "
                                    "el correo de alta): se queda la radiancia L1T."))
        except OSError as e:
            feedback.pushWarning(tr("No se pudo pedir el token a NASA Earthdata ({e}): se queda la radiancia L1T.").format(e=e))
        return None

    def createInstance(self):
        return ILENube()


class ILEEscenaLocal(_Base):
    ZIP, CARPETA = "ESCENA_ARCHIVO", "ESCENA_CARPETA"
    SENSORES = ("sentinel2", "landsat_oli", "landsat_tm")

    def name(self):
        return "ile_escena_local"

    def displayName(self):
        return tr('Calcular ILE sobre una escena descargada (Sentinel-2 o Landsat)')

    def shortHelpString(self):
        return (tr('<p>Calcula índices litológicos espectrales sobre una escena <b>Sentinel-2 L2A</b> (.SAFE.zip, carpeta .SAFE o carpeta con las bandas) o <b>Landsat Collection 2 Level-2</b> (8/9, 4-5 o 7; .tar o carpeta). No hace falta descomprimir. Aplica la corrección de reflectancia (offset de Sentinel-2 desde 2022) y las máscaras.</p>')
                + _ayuda_indices(self.lista_indices, self.lista_acp))

    def initAlgorithm(self, config=None):
        self.addParameter(QgsProcessingParameterFile(self.ZIP, tr('Escena comprimida (.zip / .tar)'), optional=True,
                                                     fileFilter=tr("Escenas") + " (*.zip *.ZIP *.tar *.TAR)"))
        self.addParameter(QgsProcessingParameterFile(self.CARPETA, tr('… o carpeta de la escena'), optional=True,
                                                     behavior=QgsProcessingParameterFile.Folder))
        self._comunes()

    def processAlgorithm(self, parameters, context, feedback):
        ruta = self.parameterAsFile(parameters, self.ZIP, context) or self.parameterAsFile(parameters, self.CARPETA, context)
        if not ruta or not os.path.exists(ruta):
            raise QgsProcessingException(tr('Indica la escena: un .zip/.tar o su carpeta.'))
        try:
            esc = lectura.abrir(ruta)
        except ValueError as e:
            raise QgsProcessingException(str(e))
        aoi, poligono = self._aoi(parameters, context)   # sin zona: escena completa
        return self._ejecutar([esc], parameters, context, feedback, aoi, poligono)

    def createInstance(self):
        return ILEEscenaLocal()


def _usa_termico(ids):
    """¿Algún índice (ids; None = todos) usa en ASTER las bandas térmicas 10-14?"""
    for i in catalogo.indices(CAT, "aster", NIVEL):
        if (ids is None or i["id"] in ids) and any(b in motor.TERMICAS_ASTER
                                                   for b in indices.bandas_de(i["expresion"]["aster"], "aster")):
            return True
    return False


def _cuenta_qgis(cfg):
    """(usuario, contraseña) de una configuración del gestor de autenticación de QGIS; ("", "") si no se puede leer."""
    from qgis.core import QgsApplication, QgsAuthMethodConfig
    c = QgsAuthMethodConfig()
    try:
        if not QgsApplication.authManager().loadAuthenticationConfig(cfg, c, True):
            return "", ""
    except Exception:  # noqa: BLE001 (gestor sin contraseña maestra o configuración borrada)
        return "", ""
    return c.config("username", "") or "", c.config("password", "") or ""


def _carpeta_ast05():
    """Caché de los gránulos AST_05 descargados (perfil de QGIS: sobrevive a las actualizaciones del complemento)."""
    from qgis.core import QgsApplication
    return os.path.join(QgsApplication.qgisSettingsDirPath(), "ile_free", "cache_ast05")
