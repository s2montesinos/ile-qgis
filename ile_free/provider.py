"""Proveedor de Processing: hace que los algoritmos de ILE aparezcan en la Caja de herramientas."""
from qgis.core import QgsProcessingProvider

from .algoritmos import ILEEscenaLocal, ILENube, icono
from .completo import ILECompleto
from .composicion import ILEComposicion
from .datos_mundiales import ILEDatosMundiales
from .herramientas import ILEContexto, ILEValidar
from .i18n import tr


class ILEProvider(QgsProcessingProvider):
    def loadAlgorithms(self):
        for alg in (ILECompleto(), ILENube(), ILEEscenaLocal(), ILEContexto(), ILEValidar(), ILEDatosMundiales(), ILEComposicion()):
            self.addAlgorithm(alg)

    def id(self):
        return "ile"

    def name(self):
        return tr('ILE — Índices Litológicos Espectrales')

    def icon(self):
        return icono()
