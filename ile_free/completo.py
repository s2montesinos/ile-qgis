"""«Análisis completo» de un clic: con el satélite y la zona, todo a la vez y en segundo plano:

    1. todos los índices del satélite, las componentes principales dirigidas (Crósta) y las composiciones RGB;
    2. los objetivos de exploración del catálogo (alteración hidrotermal, gossan, máficas, sílice, argílica avanzada) y la
       puntuación combinada;
    3. el contexto de la zona (relieve, geomorfología, geología, litología GLiM e indicios del USGS);
    4. la validación por objetivo (y por índice) con los indicios del USGS de la zona o con tus puntos, con el relieve de
       control.

Cada paso es también su propio algoritmo de la caja de herramientas (se pueden encadenar en el Modelador gráfico); este los
hace todos con una sola ventana.
"""
import os

from qgis.core import (QgsCoordinateReferenceSystem, QgsFeature, QgsProcessing, QgsProcessingContext, QgsProcessingException,
                       QgsProcessingOutputFile, QgsProcessingOutputMultipleLayers, QgsProcessingParameterBoolean,
                       QgsProcessingParameterDateTime, QgsProcessingParameterDefinition, QgsProcessingParameterEnum,
                       QgsProcessingParameterExtent,
                       QgsProcessingParameterFeatureSource, QgsProcessingParameterFolderDestination,
                       QgsProcessingParameterNumber, QgsProcessingParameterString, QgsProcessingUtils, QgsRasterLayer,
                       QgsSettings, QgsVectorFileWriter, QgsVectorLayer, QgsWkbTypes)
from qgis.PyQt.QtCore import QDate, QDateTime

from . import motor
from .algoritmos import CAT, NIVEL, RESOLUCIONES, SATELITES, ILENube
from .herramientas import ILEContexto, ILEValidar
from .i18n import tr
from .ile_core import catalogo, lectura

MIN_PUNTOS = 5


class _Tramo:
    """Feedback que reparte la barra de progreso: cada paso del análisis ocupa su tramo (p0-p1)."""

    def __init__(self, feedback, p0, p1):
        self._f, self._p0, self._p1 = feedback, p0, p1

    def setProgress(self, p):
        self._f.setProgress(self._p0 + (self._p1 - self._p0) * float(p) / 100.0)

    def __getattr__(self, nombre):
        return getattr(self._f, nombre)


class ILECompleto(ILENube):
    CONTEXTO, PUNTOS, MATERIA, TABLA = "CONTEXTO", "PUNTOS", "MATERIA", "TABLA"

    def name(self):
        return "ile_completo"

    def displayName(self):
        return tr("Análisis completo: índices, ACP, objetivos, contexto y validación")

    def shortHelpString(self):
        return tr(
            "<p><b>Todo a la vez, con un clic</b>: elige el satélite, la zona y las fechas, y se calculan en segundo plano:</p>"
            "<ol><li><b>Todos los índices</b> del satélite, las <b>componentes principales dirigidas</b> (Crósta: óxidos de "
            "hierro, hidroxilos e imagen F+H) y las <b>composiciones RGB</b>, sobre el color natural.</li>"
            "<li><b>Objetivos de exploración</b>: alteración hidrotermal (arcillas y óxidos de hierro), gossan y sulfuros "
            "oxidados y, con ASTER, rocas máficas y carbonatización, sílice y silicificación, y argílica avanzada. Cada uno es "
            "la media de las anomalías (z robusto) de sus índices, con un filtro de mediana 3 × 3; se calcula si el satélite "
            "tiene al menos dos de sus índices. La <b>puntuación combinada</b> muestra, en cada píxel, el objetivo más alto.</li>"
            "<li><b>Contexto de la zona</b>: relieve, geomorfología, geología, litología GLiM e indicios del USGS.</li>"
            "<li><b>Validación por objetivo</b>: ¿caen los indicios conocidos del USGS de la zona (o tus puntos) en valores "
            "altos de cada objetivo y de cada índice más de lo esperable al azar? AUC con intervalo de confianza, por bloques "
            "de ~1 km y con el relieve de control. Hacen falta al menos 5 puntos en la zona.</li></ol>"
            "<p>Es un mapa para mirar y validar, no una lista de blancos. Cada objetivo dice qué busca y qué no distingue "
            "(Propiedades de la capa &gt; Información). Cada paso es también su propio algoritmo en la caja de herramientas.</p>")

    def initAlgorithm(self, config=None):
        self.addParameter(QgsProcessingParameterEnum(self.SATELITE, tr("Satélite"), options=[s[1] for s in SATELITES],
                                                     defaultValue=0))
        hoy = QDate.currentDate()
        self.addParameter(QgsProcessingParameterDateTime(self.DESDE, tr("Desde"), QgsProcessingParameterDateTime.Date,
                                                         defaultValue=QDateTime(hoy.addYears(-1))))
        self.addParameter(QgsProcessingParameterDateTime(self.HASTA, tr("Hasta"), QgsProcessingParameterDateTime.Date,
                                                         defaultValue=QDateTime(hoy)))
        self.addParameter(QgsProcessingParameterNumber(self.NUBES_MAX, tr("Nubosidad máxima de la escena (%)"),
                                                       QgsProcessingParameterNumber.Double, 10.0, minValue=0, maxValue=100))
        self.addParameter(QgsProcessingParameterNumber(self.N, tr("Número de fechas para la mediana (1 = la mejor)"),
                                                       QgsProcessingParameterNumber.Integer, 1, minValue=1, maxValue=10))
        self.addParameter(QgsProcessingParameterFeatureSource(
            self.CAPA_AOI, tr("Zona de estudio: capa de polígonos (recorta por su contorno; respeta la selección)"),
            [QgsProcessing.TypeVectorPolygon], optional=True))
        self.addParameter(QgsProcessingParameterExtent(self.EXTENSION, tr("… o rectángulo de la zona de estudio"), optional=True))
        self.addParameter(QgsProcessingParameterEnum(
            self.RES, tr("Resolución de salida"), defaultValue=0,
            options=[tr("Automática (la del satélite: 20 m Sentinel-2, 30 m Landsat y ASTER)")]
            + [f"{r:.0f} m" for r in RESOLUCIONES[1:]]))
        self.addParameter(QgsProcessingParameterBoolean(self.NATURAL, tr("Añadir la imagen en color natural de fondo"), True))
        self.addParameter(QgsProcessingParameterBoolean(self.NUBES, tr("Quitar nubes y sombras (SCL / QA_PIXEL)"), True))
        self.addParameter(QgsProcessingParameterBoolean(self.SUELO, tr("Solo suelo desnudo (quitar vegetación, agua y sombra)"),
                                                        True))
        self._parametros_ast05()
        self.addParameter(QgsProcessingParameterBoolean(
            self.CONTEXTO, tr("Contexto de la zona (relieve, geomorfología, geología, GLiM e indicios del USGS)"), True))
        self.addParameter(QgsProcessingParameterFeatureSource(
            self.PUNTOS, tr("Puntos conocidos para validar (opcional; si no, los indicios del USGS de la zona)"),
            [QgsProcessing.TypeVectorAnyGeometry], optional=True))
        self.addParameter(QgsProcessingParameterString(
            self.MATERIA, tr("Validar solo con estas materias primas (códigos del USGS: AU, CU, LI…; opcional)"), optional=True))
        self.addParameter(QgsProcessingParameterFolderDestination(self.SALIDA, tr("Carpeta de resultados")))
        self.addOutput(QgsProcessingOutputMultipleLayers(self.CAPAS, tr("Capas generadas")))
        self.addOutput(QgsProcessingOutputFile(self.TABLA, tr("Tabla de validación por objetivo")))
        # Interfaz más limpia: a la vista quedan solo los esenciales (satélite, fechas, zona y carpeta); todo lo demás
        # (nubosidad, nº de fechas, resolución, máscaras, cuenta Earthdata, contexto, puntos, materias) se pliega como «Avanzado».
        _esenciales = {self.SATELITE, self.DESDE, self.HASTA, self.CAPA_AOI, self.EXTENSION, self.SALIDA}
        for _d in self.parameterDefinitions():
            if _d.name() not in _esenciales:
                _d.setFlags(_d.flags() | QgsProcessingParameterDefinition.FlagAdvanced)

    def checkParameterValues(self, parameters, context):
        if not parameters.get(self.CAPA_AOI) and not parameters.get(self.EXTENSION):
            return False, tr("Indica la zona de estudio: una capa de polígonos o un rectángulo.")
        desde = self.parameterAsDateTime(parameters, self.DESDE, context)
        hasta = self.parameterAsDateTime(parameters, self.HASTA, context)
        if desde.isValid() and hasta.isValid() and desde > hasta:
            return False, tr("La fecha «Desde» es posterior a «Hasta».")
        return super(ILENube, self).checkParameterValues(parameters, context)

    def processAlgorithm(self, parameters, context, feedback):
        carpeta = self.parameterAsString(parameters, self.SALIDA, context)
        os.makedirs(carpeta, exist_ok=True)
        feedback.pushInfo(tr("1/4 · Escenas, índices, componentes principales y composiciones RGB"))
        escenas, aoi, poligono = self._buscar(parameters, context, feedback)
        sensor = escenas[0].sensor
        termico = self._termico(escenas, parameters, context, feedback)
        ids = [i["id"] for i in catalogo.indices(CAT, sensor, NIVEL)]
        ids_acp = [a["id"] for a in catalogo.acps(CAT, sensor, NIVEL)]
        ids_rgb = [r["id"] for r in catalogo.rgbs(CAT, sensor, NIVEL)]
        resultados = self._calcular(escenas, parameters, context, _Tramo(feedback, 0, 50), aoi, poligono,
                                    lectura.utm_de(aoi), ids=ids, ids_acp=ids_acp, ids_rgb=ids_rgb, carpeta=carpeta,
                                    termico=termico)
        if feedback.isCanceled():
            return {self.CAPAS: [], self.TABLA: None}
        for r in resultados:                     # a la vista solo el fondo: encima va la puntuación combinada
            r["visible"] = r["tipo"] == "natural"

        feedback.pushInfo("\n" + tr("2/4 · Objetivos de exploración"))
        objetivos = motor.objetivos(resultados, carpeta, NIVEL, log=feedback.pushInfo, cancelado=feedback.isCanceled)
        if not objetivos:
            feedback.pushInfo(tr("  Con este satélite no se puede calcular ningún objetivo (hace falta al menos dos índices "
                                 "de cada uno)."))
        feedback.setProgress(60)

        contexto_ = []
        if self.parameterAsBool(parameters, self.CONTEXTO, context) and not feedback.isCanceled():
            feedback.pushInfo("\n" + tr("3/4 · Contexto de la zona"))
            contexto_ = ILEContexto().calcular_contexto(
                aoi, poligono, 30.0, True, True, QgsSettings().value(ILEContexto.AJUSTE_GLIM, "") or "",
                carpeta, feedback, progreso=(60, 85))
        feedback.setProgress(85)

        feedback.pushInfo("\n" + tr("4/4 · Validación por objetivo"))
        tabla = self._validar(parameters, context, feedback, carpeta, aoi, poligono, objetivos, resultados, contexto_)
        feedback.setProgress(100)

        todos = resultados + objetivos + contexto_
        self._cargar(todos, context)
        if tabla:
            detalles = QgsProcessingContext.LayerDetails(tr("Validación por objetivo"), context.project(), self.TABLA)
            detalles.forceName = True
            detalles.layerTypeHint = QgsProcessingUtils.LayerHint.Vector
            context.addLayerToLoadOnCompletion(tabla, detalles)
        feedback.pushInfo(tr("Cada índice y cada objetivo traen dos estilos: «Anomalías» y «Continuo» (clic derecho en la "
                             "capa > Estilos)."))
        return {self.CAPAS: [r["ruta"] for r in todos], self.TABLA: tabla}

    # ------------------------------------------------------------------------------------------------ validación

    def _validar(self, parameters, context, feedback, carpeta, aoi, poligono, objetivos, resultados, contexto_):
        """Validación de objetivos, índices y controles del relieve con los puntos. Devuelve la ruta de la tabla o None."""
        materias = {x.strip().upper() for x in (self.parameterAsString(parameters, self.MATERIA, context) or "").split(",")
                    if x.strip()}
        fuente = self.parameterAsSource(parameters, self.PUNTOS, context) if parameters.get(self.PUNTOS) else None
        origen = tr("tus puntos")
        if fuente is None:
            ruta = next((r["ruta"] for r in contexto_ if r.get("tipo") == "indicios"), None)
            if not ruta:
                feedback.pushInfo(tr("  Sin puntos para validar: no hay indicios del USGS en la zona (o no se trajo el "
                                     "contexto). Con tus puntos, usa «Validar ILE con puntos conocidos»."))
                return None
            fuente = QgsVectorLayer(ruta, "indicios", "ogr")
            origen = tr("indicios del USGS (MRDS)")
        dentro = self._puntos_en_zona(fuente, aoi, poligono, materias, context)
        if dentro < MIN_PUNTOS:
            feedback.pushInfo(tr("  Solo {n} puntos ({o}{m}) dentro de la zona: hacen falta al menos {k} para validar. Con tus "
                                 "puntos, usa «Validar ILE con puntos conocidos».").format(
                n=dentro, o=origen, m=(" " + ", ".join(sorted(materias))) if materias else "", k=MIN_PUNTOS))
            return None
        feedback.pushInfo(tr("  {n} puntos dentro de la zona ({o}{m}).").format(
            n=dentro, o=origen, m=(": " + ", ".join(sorted(materias))) if materias else ""))
        capas = [QgsRasterLayer(r["ruta"], r["nombre"]) for r in objetivos + resultados
                 if r.get("tipo") == "indice" or r.get("id") == "zonacion_alteracion"]       # la zonación: puntos por zona
        capas += [QgsRasterLayer(r["ruta"], r["nombre"]) for r in contexto_
                  if r["ruta"].endswith(".tif") and "sombreado" not in r["ruta"]]
        capas = [c for c in capas if c.isValid()]
        validar = ILEValidar()
        try:
            filas, formas = validar.validar(capas, fuente, None, materias, context, _Tramo(feedback, 85, 99))
        except QgsProcessingException as e:
            feedback.pushInfo(f"  {e}")
            return None
        campos = validar.campos_tabla()
        entidades = validar.filas_tabla(filas, formas, campos, feedback)
        ruta_tabla = os.path.join(carpeta, "ILE_validacion_por_objetivo.gpkg")
        if os.path.exists(ruta_tabla):
            os.remove(ruta_tabla)
        opciones = QgsVectorFileWriter.SaveVectorOptions()
        opciones.driverName = "GPKG"
        opciones.layerName = "validacion"
        escritor = QgsVectorFileWriter.create(ruta_tabla, campos, QgsWkbTypes.NoGeometry,
                                              QgsCoordinateReferenceSystem("EPSG:4326"), context.transformContext(), opciones)
        escritor.addFeatures(entidades)
        del escritor
        from .herramientas import figura_curvas_exito
        curva = figura_curvas_exito(os.path.join(carpeta, "ILE_curva_tasa_exito.png"), filas)
        if curva:
            feedback.pushInfo(tr("  Curva de tasa de éxito: {r}").format(r=curva))
        resumen = [r for r in filas if r.get("objetivo")]
        if resumen:
            feedback.pushInfo("\n" + tr("Validación por objetivo (de más a menos separación):"))
            for r in resumen:
                feedback.pushInfo(f"  {r['capa']}: {r['veredicto']}")
        return ruta_tabla + "|layername=validacion"

    @staticmethod
    def _puntos_en_zona(fuente, aoi, poligono, materias, context):
        from qgis.core import QgsCoordinateTransform, QgsGeometry, QgsRectangle
        transf = QgsCoordinateTransform(fuente.sourceCrs(), QgsCoordinateReferenceSystem("EPSG:4326"), context.transformContext())
        zona = QgsGeometry.fromWkt(poligono) if poligono else QgsGeometry.fromRect(QgsRectangle(*aoi))
        nombres = [f.name() for f in fuente.fields()]
        campo_mat = next((c for c in ("materias", "code_list", "commod1", "commodity") if c in nombres), None)
        n = 0
        for f in fuente.getFeatures():
            if not f.hasGeometry():
                continue
            if materias:
                if not campo_mat:
                    continue
                propias = {x.strip().upper() for x in str(f[campo_mat] or "").replace(";", ",").split(",")}
                if not propias & materias:
                    continue
            g = QgsGeometry(f.geometry())
            g.transform(transf)
            if zona.contains(g.centroid()):
                n += 1
        return n

    def createInstance(self):
        return ILECompleto()
