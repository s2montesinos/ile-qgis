"""Clase principal de ILE Free: registra el proveedor de Processing y añade su menú e icono a Complementos."""
import os

from qgis.core import QgsApplication
from qgis.PyQt.QtCore import QUrl
from qgis.PyQt.QtGui import QDesktopServices
from qgis.PyQt.QtWidgets import QAction, QMenu

from .algoritmos import icono as icono_ile
from .provider import ILEProvider
from .i18n import tr

MENU = "&ILE"
CARPETA = os.path.dirname(__file__)


class ILEFree:
    def __init__(self, iface):
        self.iface = iface
        self.provider = None
        self.acciones = []        # entradas de primer nivel del menú (para quitarlas al descargar)
        self.barra = []
        self.submenu = None

    def initProcessing(self):
        self.provider = ILEProvider()
        QgsApplication.processingRegistry().addProvider(self.provider)

    def _accion(self, texto, alg, icono):
        a = QAction(icono, texto, self.iface.mainWindow())
        a.triggered.connect(lambda _=False, alg=alg: self._abrir(alg))
        return a

    def initGui(self):
        self.initProcessing()
        icono = icono_ile()
        # Entradas principales (menú + barra): el análisis completo de un clic (lo primero para quien llega nuevo) y el
        # cálculo de índices desde la nube.
        for texto, alg in [(tr('Análisis completo (un clic): índices, objetivos, contexto y validación'), "ile:ile_completo"),
                           (tr('Calcular ILE desde la nube (Sentinel-2, Landsat o ASTER)'), "ile:ile_nube")]:
            a = self._accion(texto, alg, icono)
            self.iface.addPluginToMenu(MENU, a)
            self.iface.addToolBarIcon(a)
            self.acciones.append(a)
            self.barra.append(a)
        # Resto de herramientas, en un submenú «Más» para no recargar el menú (están también en la Caja de herramientas).
        self.submenu = QMenu(tr('Más herramientas'), self.iface.mainWindow())
        self.submenu.setIcon(icono)
        for texto, alg in [(tr('Calcular ILE sobre una escena descargada'), "ile:ile_escena_local"),
                           (tr('Contexto de la zona: relieve, geología e indicios minerales'), "ile:ile_contexto"),
                           (tr('Validar ILE con puntos conocidos'), "ile:ile_validar")]:
            self.submenu.addAction(self._accion(texto, alg, icono))
        self.iface.addPluginToMenu(MENU, self.submenu.menuAction())
        self.acciones.append(self.submenu.menuAction())
        # Ayuda
        ayuda = QAction(tr('Qué puede y qué no puede distinguir cada índice'), self.iface.mainWindow())
        ayuda.triggered.connect(lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(os.path.join(CARPETA, "ayuda.html"))))
        self.iface.addPluginToMenu(MENU, ayuda)
        self.acciones.append(ayuda)

    def _abrir(self, alg):
        import processing  # disponible cuando QGIS ya ha cargado Processing
        processing.execAlgorithmDialog(alg, {})

    def unload(self):
        for a in self.acciones:
            self.iface.removePluginMenu(MENU, a)
        for a in self.barra:
            self.iface.removeToolBarIcon(a)
        if self.submenu is not None:
            self.submenu.deleteLater()
            self.submenu = None
        if self.provider:
            QgsApplication.processingRegistry().removeProvider(self.provider)
