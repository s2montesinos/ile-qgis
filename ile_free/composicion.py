"""Plantilla de impresión (A4): una capa de ILE lista para imprimir o enviar, con mapa, título, leyenda, escala, norte, logo
y la ficha del índice (qué mide, qué no distingue, cómo leerlo, sensor, fechas y referencia), leída de los metadatos que ILE
guarda en cada GeoTIFF. La composición queda también en el proyecto (Proyecto > Composiciones) para retocarla a mano."""
import json
import os
import time

from qgis.core import (QgsApplication, QgsLayoutExporter, QgsLayoutItemLabel, QgsLayoutItemLegend, QgsLayoutItemMap,
                       QgsLayoutItemPicture, QgsLayoutItemScaleBar, QgsLayoutPoint, QgsLayoutSize, QgsPrintLayout,
                       QgsProcessingAlgorithm, QgsProcessingException, QgsProcessingOutputFile,
                       QgsProcessingParameterFileDestination, QgsProcessingParameterRasterLayer,
                       QgsProcessingParameterString, QgsProject, QgsUnitTypes)
from qgis.PyQt.QtGui import QFont

from .i18n import tr

MM = QgsUnitTypes.LayoutMillimeters


def ficha_de(capa):
    """Metadatos que ILE guardó en el GeoTIFF (qué mide, lectura, referencia…). {} si la capa no es de ILE."""
    try:
        from osgeo import gdal
        ds = gdal.Open(capa.source().split("|")[0])
        md = ds.GetMetadata() or {}
        b = ds.GetRasterBand(1)
        md.setdefault("nombre", b.GetDescription() or capa.name())
        return md
    except Exception:  # noqa: BLE001 - una capa ajena se imprime igual, sin ficha
        return {}


def texto_ficha(md):
    filas = []
    for clave, etiqueta in (("que_mide", tr("Qué mide")), ("que_no_distingue", tr("Qué no distingue")),
                            ("lectura", tr("Cómo leerlo")), ("expresion", tr("Expresión")), ("sensor", tr("Sensor")),
                            ("referencia", tr("Referencia"))):
        v = md.get(clave)
        if v:
            filas.append(f"{etiqueta}: {v}")
    esc = md.get("escenas")
    if esc:
        try:
            lista = json.loads(esc)
            fechas = sorted({str(x.get("fecha", x))[:10] if isinstance(x, dict) else str(x)[:40] for x in lista})
            filas.append(tr("Escenas: {e}").format(e=", ".join(fechas[:6])))
        except (ValueError, TypeError):
            filas.append(tr("Escenas: {e}").format(e=str(esc)[:120]))
    return "\n".join(filas) if filas else tr("Capa sin ficha de ILE.")


def componer(proyecto, capa, fondo=None, titulo=None):
    """QgsPrintLayout A4 apaisado con la capa (y el fondo debajo). Devuelve el layout (añadido al proyecto)."""
    nombre = tr("ILE · {c}").format(c=capa.name())
    gestor = proyecto.layoutManager()
    viejo = gestor.layoutByName(nombre)
    if viejo:
        gestor.removeLayout(viejo)
    lay = QgsPrintLayout(proyecto)
    lay.initializeDefaults()
    lay.setName(nombre)
    pagina = lay.pageCollection().page(0)
    pagina.setPageSize("A4", pagina.Landscape)
    md = ficha_de(capa)
    # título
    t = QgsLayoutItemLabel(lay)
    t.setText(titulo or md.get("nombre") or capa.name())
    t.setFont(QFont("Arial", 16, QFont.Bold))
    t.attemptMove(QgsLayoutPoint(10, 7, MM)); t.attemptResize(QgsLayoutSize(230, 12, MM))
    lay.addLayoutItem(t)
    # mapa
    mapa = QgsLayoutItemMap(lay)
    mapa.attemptMove(QgsLayoutPoint(10, 22, MM)); mapa.attemptResize(QgsLayoutSize(185, 160, MM))
    mapa.setCrs(capa.crs())
    mapa.setLayers([capa] + ([fondo] if fondo else []))
    mapa.setExtent(capa.extent())
    mapa.setFrameEnabled(True)
    lay.addLayoutItem(mapa)
    # leyenda (solo las capas del mapa)
    ley = QgsLayoutItemLegend(lay)
    ley.setLinkedMap(mapa)
    ley.setLegendFilterByMapEnabled(True)
    ley.setAutoUpdateModel(False)
    raiz = ley.model().rootGroup()
    raiz.removeAllChildren()
    for c in [capa] + ([fondo] if fondo else []):
        raiz.addLayer(c)
    ley.setTitle(tr("Leyenda"))
    from qgis.core import QgsLegendStyle
    for estilo_, tam in ((QgsLegendStyle.Title, 10), (QgsLegendStyle.Group, 8), (QgsLegendStyle.Subgroup, 7),
                         (QgsLegendStyle.SymbolLabel, 7)):
        try:
            fmt = ley.rstyle(estilo_).textFormat()
            fmt.setFont(QFont("Arial", tam)); fmt.setSize(tam)
            ley.rstyle(estilo_).setTextFormat(fmt)
        except AttributeError:                       # QGIS anterior a 3.30
            ley.setStyleFont(estilo_, QFont("Arial", tam))
    ley.setResizeToContents(False)
    ley.attemptMove(QgsLayoutPoint(200, 22, MM)); ley.attemptResize(QgsLayoutSize(88, 60, MM))
    lay.addLayoutItem(ley)
    # escala y norte
    esc = QgsLayoutItemScaleBar(lay)
    esc.setLinkedMap(mapa)
    esc.setStyle("Single Box")
    esc.setUnits(QgsUnitTypes.DistanceKilometers)
    esc.setUnitLabel("km")
    esc.applyDefaultSize(QgsUnitTypes.DistanceKilometers)
    esc.attemptMove(QgsLayoutPoint(12, 185, MM))
    lay.addLayoutItem(esc)
    norte = QgsLayoutItemPicture(lay)
    svg = next((os.path.join(p, "arrows", "NorthArrow_02.svg") for p in QgsApplication.svgPaths()
                if os.path.exists(os.path.join(p, "arrows", "NorthArrow_02.svg"))), "")
    norte.setPicturePath(svg)
    norte.setLinkedMap(mapa)
    norte.attemptMove(QgsLayoutPoint(180, 24, MM)); norte.attemptResize(QgsLayoutSize(12, 14, MM))
    lay.addLayoutItem(norte)
    # logo de ILE
    carpeta = os.path.dirname(__file__)
    iconos = sorted((f for f in os.listdir(carpeta) if f.startswith("icono_") and f.endswith(".png")),
                    key=lambda f: int("".join(ch for ch in f if ch.isdigit()) or 0))
    if iconos:
        logo = QgsLayoutItemPicture(lay)
        logo.setPicturePath(os.path.join(carpeta, iconos[-1]))
        logo.attemptMove(QgsLayoutPoint(275, 6, MM)); logo.attemptResize(QgsLayoutSize(13, 13, MM))
        lay.addLayoutItem(logo)
    # ficha del índice
    f = QgsLayoutItemLabel(lay)
    f.setText(texto_ficha(md))
    f.setFont(QFont("Arial", 7))
    f.setFrameEnabled(True)
    f.setMarginX(2); f.setMarginY(2)
    f.attemptMove(QgsLayoutPoint(200, 86, MM)); f.attemptResize(QgsLayoutSize(88, 60, MM))
    lay.addLayoutItem(f)
    # pie: sistema de referencia, fecha, programa
    version_plugin = "—"
    try:
        with open(os.path.join(carpeta, "metadata.txt"), encoding="utf-8") as fm:
            version_plugin = next((x.split("=", 1)[1].strip() for x in fm if x.startswith("version=")), "—")
    except OSError:
        pass
    pie = QgsLayoutItemLabel(lay)
    pie.setText(tr("Sistema de referencia: {crs} · {fecha} · ILE Free {v} (GEODIM)").format(
        crs=capa.crs().authid() or capa.crs().description(), fecha=time.strftime("%d/%m/%Y"), v=version_plugin))
    pie.setFont(QFont("Arial", 7))
    pie.attemptMove(QgsLayoutPoint(200, 190, MM)); pie.attemptResize(QgsLayoutSize(88, 10, MM))
    lay.addLayoutItem(pie)
    gestor.addLayout(lay)
    return lay


class ILEComposicion(QgsProcessingAlgorithm):
    CAPA, FONDO, TITULO, PDF = "CAPA", "FONDO", "TITULO", "PDF"

    def name(self):
        return "ile_composicion"

    def displayName(self):
        return tr("Plantilla de impresión (A4): mapa, leyenda, escala, norte y ficha del índice")

    def group(self):
        return tr("Índices litológicos")

    def groupId(self):
        return "indices"

    def icon(self):
        from .algoritmos import icono
        return icono()

    def shortHelpString(self):
        return tr("<p>Compone una hoja <b>A4 apaisada</b> con la capa de ILE elegida (y, si quieres, una capa de fondo debajo): "
                  "título, mapa, leyenda, escala, norte, logo y la <b>ficha del índice</b> (qué mide, qué no distingue, cómo "
                  "leerlo, sensor, fechas y referencia), que ILE guarda en cada GeoTIFF. La exporta a PDF y la deja en el "
                  "proyecto (Proyecto &gt; Composiciones) para retocarla a mano.</p>")

    def initAlgorithm(self, config=None):
        self.addParameter(QgsProcessingParameterRasterLayer(self.CAPA, tr("Capa de ILE a imprimir")))
        self.addParameter(QgsProcessingParameterRasterLayer(self.FONDO, tr("Capa de fondo (opcional: color natural, relieve)"),
                                                            optional=True))
        self.addParameter(QgsProcessingParameterString(self.TITULO, tr("Título (por defecto, el nombre del índice)"),
                                                       optional=True))
        self.addParameter(QgsProcessingParameterFileDestination(self.PDF, tr("PDF de salida"), "PDF (*.pdf)"))

    def processAlgorithm(self, parameters, context, feedback):
        capa = self.parameterAsRasterLayer(parameters, self.CAPA, context)
        if capa is None:
            raise QgsProcessingException(tr("Elige la capa de ILE que quieres imprimir."))
        fondo = self.parameterAsRasterLayer(parameters, self.FONDO, context)
        titulo = self.parameterAsString(parameters, self.TITULO, context)
        pdf = self.parameterAsFileOutput(parameters, self.PDF, context)
        proyecto = context.project() or QgsProject.instance()
        lay = componer(proyecto, capa, fondo, titulo or None)
        res = QgsLayoutExporter(lay).exportToPdf(pdf, QgsLayoutExporter.PdfExportSettings())
        if res != QgsLayoutExporter.Success:
            raise QgsProcessingException(tr("No se pudo exportar el PDF ({r}).").format(r=res))
        feedback.pushInfo(tr("PDF: {p}. La composición «{n}» queda en el proyecto (Proyecto > Composiciones).").format(
            p=pdf, n=lay.name()))
        return {self.PDF: pdf}

    def createInstance(self):
        return ILEComposicion()
