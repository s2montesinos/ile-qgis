"""Estilos derivados del propio dato, sin rangos fijos en QML.

Cada índice trae DOS estilos con nombre (clic derecho en la capa > Estilos):
  «Anomalías (z robusto)»  z = (valor - mediana) / (1,4826 · MAD). Transparente por debajo de 1,5: sobre el color natural
                           solo se ven las anomalías, en tres grados (1,5-2, 2-3, >= 3) con el color de su familia.
  «Continuo (p2–p98)»      rampa de la familia (óxidos férricos en naranjas, Al-OH en violetas...) estirada entre los
                           percentiles 2 y 98 del propio dato.
Los índices de composición (posición de una absorción) solo llevan el continuo, con rampa divergente azul-rojo.
"""
from qgis.core import (QgsCategorizedSymbolRenderer, QgsColorRampShader, QgsContrastEnhancement, QgsFillSymbol,
                       QgsMarkerSymbol, QgsMultiBandColorRenderer, QgsRendererCategory,
                       QgsPalettedRasterRenderer, QgsPalLayerSettings, QgsProcessingLayerPostProcessorInterface,
                       QgsRasterLayer, QgsRasterShader, QgsSingleBandGrayRenderer, QgsSingleBandPseudoColorRenderer,
                       QgsSingleSymbolRenderer, QgsTextBufferSettings, QgsTextFormat, QgsVectorLayer,
                       QgsVectorLayerSimpleLabeling)
from qgis.PyQt.QtGui import QColor, QPainter
from .i18n import tr, idioma, tr_nucleo

ANOMALIAS, CONTINUO = tr("Anomalías (z robusto)"), tr("Continuo (p2–p98)")

# Rampas propias por familia (de claro a oscuro; tipo ColorBrewer). No dependen de la biblioteca de estilos del usuario,
# que puede no estar cargada (modo sin interfaz) o haber sido modificada.
PALETAS = {
    "fe3": ["#fff5eb", "#fdd0a2", "#fd8d3c", "#d94801", "#7f2704"],      # óxidos férricos: naranjas
    "fe2": ["#f7fcf5", "#c7e9c0", "#74c476", "#238b45", "#00441b"],      # silicatos ferrosos: verdes
    "oh": ["#f7fbff", "#c6dbef", "#6baed6", "#2171b5", "#08306b"],       # hidroxilos y carbonatos: azules
    "aloh": ["#fcfbfd", "#dadaeb", "#9e9ac8", "#6a51a3", "#3f007d"],     # Al-OH: violetas
    "mgoh": ["#f6fbfb", "#b7e4e0", "#5fbfb5", "#1f8a84", "#0b4f4c"],     # Mg-OH y carbonatos: verde azulado
    "sio2": ["#fff7f3", "#fcc5c0", "#f768a1", "#ae017e", "#49006a"],     # sílice: rosa-púrpura
    "co3": ["#f7fcf0", "#ccebc5", "#7bccc4", "#2b8cbe", "#084081"],      # carbonatos (térmico): azul verdoso
    "mafico": ["#f7f7f7", "#cccccc", "#969696", "#525252", "#1a1a1a"],   # máficas: grises
    "composicion": ["#2c7bb6", "#abd9e9", "#ffffbf", "#fdae61", "#d7191c"],  # divergente: bajo azul, alto rojo
    "relieve": ["#3a7d44", "#a8c66c", "#f0e3a1", "#c79a5b", "#8b5a2b", "#f2efe9"],  # hipsométrica
    "pendiente": ["#ffffcc", "#fed976", "#fd8d3c", "#e31a1c", "#800026"],
    "tpi": ["#2166ac", "#92c5de", "#f7f7f7", "#dfc27d", "#8c510a"],     # vaguadas azul, crestas y resaltes marrón
    "objetivo": ["#fcfdbf", "#feb078", "#f1605d", "#b5367a", "#2c115f"],  # objetivos de exploración: amarillo a púrpura
}
GRADOS = [(1.5, 2.0, tr("débil")), (2.0, 3.0, tr("media")), (3.0, None, tr("fuerte"))]


def _dec(texto):
    """Coma decimal en español, punto en inglés."""
    return texto if idioma() == "en" else texto.replace(".", ",")


def _num(v):
    return _dec(f"{v:.3f}")


def _aplicar_rampa(capa, items, tipo, lo, hi):
    fn = QgsColorRampShader(lo, hi)
    fn.setColorRampType(tipo)
    fn.setColorRampItemList(items)
    sh = QgsRasterShader()
    sh.setRasterShaderFunction(fn)
    r = QgsSingleBandPseudoColorRenderer(capa.dataProvider(), 1, sh)
    r.setClassificationMin(lo)
    r.setClassificationMax(hi)
    capa.setRenderer(r)


def continuo(capa, lo, hi, paleta="oh"):
    pal = PALETAS.get(paleta, PALETAS["oh"])
    n = len(pal)
    items = [QgsColorRampShader.ColorRampItem(lo + (hi - lo) * i / (n - 1), QColor(c), _num(lo + (hi - lo) * i / (n - 1)))
             for i, c in enumerate(pal)]
    _aplicar_rampa(capa, items, QgsColorRampShader.Interpolated, lo, hi)


def anomalias(capa, mediana, sigma, paleta="oh"):
    """Clases de z robusto: transparente bajo 1,5 y tres grados de anomalía con los tonos fuertes de la familia."""
    pal = PALETAS.get(paleta, PALETAS["oh"])
    corte = lambda z: mediana + z * sigma
    items = [QgsColorRampShader.ColorRampItem(corte(1.5), QColor(0, 0, 0, 0), tr("Fondo (z < 1,5; < {v})").format(v=_num(corte(1.5))))]
    for (z0, z1, grado), color in zip(GRADOS, pal[2:]):
        etiqueta = (tr("Anomalía {g} (z {z0}–{z1}; {v0}–{v1})").format(g=grado, z0=_dec(str(z0)), z1=_dec(str(z1)),
                                                                          v0=_num(corte(z0)), v1=_num(corte(z1)))
                    if z1 else tr("Anomalía {g} (z ≥ 3; ≥ {v})").format(g=grado, v=_num(corte(z0))))
        items.append(QgsColorRampShader.ColorRampItem(corte(z1) if z1 else float("inf"), QColor(color), etiqueta))
    _aplicar_rampa(capa, items, QgsColorRampShader.Discrete, mediana, corte(3.0))


def pseudocolor(capa, lo, hi):
    """Compatibilidad con la v0.8: continuo con la rampa de hidroxilos."""
    continuo(capa, lo, hi)


def rgb(capa, p2s, p98s):
    r = QgsMultiBandColorRenderer(capa.dataProvider(), 1, 2, 3)
    for i, (lo, hi) in enumerate(zip(p2s, p98s), 1):
        if lo is None:
            continue
        ce = QgsContrastEnhancement(capa.dataProvider().dataType(i))
        ce.setContrastEnhancementAlgorithm(QgsContrastEnhancement.StretchToMinimumMaximum)
        ce.setMinimumValue(lo)
        ce.setMaximumValue(hi)
        (r.setRedContrastEnhancement, r.setGreenContrastEnhancement, r.setBlueContrastEnhancement)[i - 1](ce)
    capa.setRenderer(r)


def ficha(res):
    """Texto de la capa (Propiedades > Información y la ayuda emergente del panel de capas)."""
    if res["tipo"] == "natural":
        return tr('Fondo de referencia, sin máscara de vegetación ni agua. Estirado entre los percentiles 2 y 98 de cada banda.')
    partes = []
    if res.get("familia"):
        partes.append(res["familia"])
    if res.get("que_mide"):
        partes.append(tr('Qué mide: {a0}').format(a0=res['que_mide']))
    if res.get("lectura"):
        partes.append(tr('Cómo leerlo: {a0}').format(a0=res['lectura']))
    if res.get("que_no_distingue"):
        partes.append(tr('Qué NO distingue: {a0}').format(a0=res['que_no_distingue']))
    if res["tipo"] == "indice" and res.get("escala") == "cantidad" and res.get("sigma"):
        partes.append(tr('Estilos: «{a0}» (mediana {a1}, desviación robusta {a2}; transparente por debajo de z 1,5) y «{a3}». Se cambian con clic derecho en la capa > Estilos.').format(a0=ANOMALIAS, a1=_num(res['mediana']), a2=_num(res['sigma']), a3=CONTINUO))
    partes.append(tr("Referencia: {r}").format(r=res.get("referencia", "")))
    return "\n\n".join(partes)


def sombreado(capa, lo, hi):
    """Sombreado en grises con fusión «multiplicar»: oscurece lo que tiene debajo sin taparlo (relieve sobre la geología)."""
    r = QgsSingleBandGrayRenderer(capa.dataProvider(), 1)
    ce = QgsContrastEnhancement(capa.dataProvider().dataType(1))
    ce.setContrastEnhancementAlgorithm(QgsContrastEnhancement.StretchToMinimumMaximum)
    ce.setMinimumValue(lo)
    ce.setMaximumValue(hi)
    r.setContrastEnhancement(ce)
    capa.setRenderer(r)
    capa.setBlendMode(QPainter.CompositionMode_Multiply)


def aplicar(capa, res):
    """Estilos y ficha de una capa de resultados."""
    if res["tipo"] in ("rgb", "natural"):
        rgb(capa, res["p2s"], res["p98s"])
    elif res["tipo"] == "sombreado" and res.get("p2") is not None:
        sombreado(capa, res["p2"], res["p98"])
    elif res["tipo"] == "relieve" and res.get("p2") is not None:
        continuo(capa, res["p2"], res["p98"], res.get("estilo", "relieve"))
    elif res["tipo"] == "clases" and res.get("clases"):
        capa.setRenderer(QgsPalettedRasterRenderer(
            capa.dataProvider(), 1, [QgsPalettedRasterRenderer.Class(v, QColor(c), n) for v, n, c in res["clases"]]))
    elif res["tipo"] == "litologia":
        from .ile_core.contexto import GLIM_CLASES
        cats = []
        for xx, (nombre, color) in GLIM_CLASES.items():
            s = QgsFillSymbol.createSimple({"color": color, "outline_color": "#5a5a5a", "outline_width": "0.15"})
            cats.append(QgsRendererCategory(xx, s, nombre))
        capa.setRenderer(QgsCategorizedSymbolRenderer("xx", cats))
        capa.setOpacity(0.65)
    elif res["tipo"] == "clases_ile":
        from .ile_core import litologia as lit
        cats = []
        for c in lit.CLASES:
            s = QgsFillSymbol.createSimple({"color": lit.COLORES[c], "outline_color": "#5a5a5a", "outline_width": "0.15"})
            cats.append(QgsRendererCategory(c, s, tr_nucleo(lit.nombre(c))))
        capa.setRenderer(QgsCategorizedSymbolRenderer("clase", cats))
        capa.setOpacity(0.7)
    elif res["tipo"] == "indicios":
        simbolo = QgsMarkerSymbol.createSimple({"name": "triangle", "color": "#C00000", "outline_color": "#ffffff",
                                                "outline_width": "0.4", "size": "3.4"})
        capa.setRenderer(QgsSingleSymbolRenderer(simbolo))
        etiquetas = QgsPalLayerSettings()
        etiquetas.fieldName = "concat(\"nombre\", ' (', \"materias\", ')')"
        etiquetas.isExpression = True
        formato = QgsTextFormat()
        formato.setSize(8)
        formato.setColor(QColor("#002060"))
        borde = QgsTextBufferSettings()
        borde.setEnabled(True)
        borde.setSize(0.8)
        borde.setColor(QColor("#ffffff"))
        formato.setBuffer(borde)
        etiquetas.setFormat(formato)
        capa.setLabeling(QgsVectorLayerSimpleLabeling(etiquetas))
        capa.setLabelsEnabled(True)
    elif res["tipo"] == "indice" and res.get("p2") is not None:
        sm = capa.styleManager()
        composicion = res.get("escala") == "composicion"
        continuo(capa, res["p2"], res["p98"], "composicion" if composicion else res.get("estilo", "oh"))
        sm.renameStyle(sm.currentStyle(), CONTINUO)
        if not composicion and res.get("sigma"):
            sm.addStyleFromLayer(ANOMALIAS)
            sm.setCurrentStyle(ANOMALIAS)
            anomalias(capa, res["mediana"], res["sigma"], res.get("estilo", "oh"))
    texto = ficha(res)
    md = capa.metadata()
    md.setTitle(res["nombre"])
    md.setAbstract(texto)
    capa.setMetadata(md)
    if hasattr(capa, "setAbstract"):
        capa.setAbstract(texto)
    capa.triggerRepaint()


class EstiloAlCargar(QgsProcessingLayerPostProcessorInterface):
    """Se aplica cuando Processing carga la capa en el proyecto (ya colocada en su grupo y en orden)."""
    vivos = []  # Processing no guarda referencia: si no se retienen, Python los destruye antes de usarse

    def __init__(self, resultado):
        super().__init__()
        self.res = resultado
        EstiloAlCargar.vivos.append(self)

    def postProcessLayer(self, capa, context, feedback):
        if not isinstance(capa, (QgsRasterLayer, QgsVectorLayer)):
            return
        aplicar(capa, self.res)
        proyecto = context.project()
        nodo = proyecto.layerTreeRoot().findLayer(capa.id()) if proyecto else None
        if nodo is not None:
            nodo.setItemVisibilityChecked(bool(self.res.get("visible", True)))
            nodo.setExpanded(bool(self.res.get("visible", True)) and self.res["tipo"] != "sombreado")
            # Capas web que acompañan a esta (mapa geológico de Macrostrat, MAGNA del IGME): justo debajo, en el mismo grupo
            padre, pos = nodo.parent(), nodo.parent().children().index(nodo)
            for k, (uri, proveedor, nombre, visible, opacidad, resumen) in enumerate(self.res.get("capas_web", []), 1):
                web = QgsRasterLayer(uri, nombre, proveedor)
                if not web.isValid():
                    feedback.pushInfo(tr('No se pudo cargar «{a0}» (¿sin conexión?).').format(a0=nombre))
                    continue
                web.setOpacity(opacidad)
                md = web.metadata()
                md.setAbstract(resumen)
                web.setMetadata(md)
                proyecto.addMapLayer(web, False)
                hijo = padre.insertLayer(pos + k, web)
                hijo.setItemVisibilityChecked(visible)
                hijo.setExpanded(False)
