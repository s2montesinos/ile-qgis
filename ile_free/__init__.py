# -*- coding: utf-8 -*-
"""ILE Free — Índices Litológicos Espectrales para QGIS.

Copyright (C) 2024-2026 Salomón Montesinos Melendo (GEODIM).
Este programa es software libre: puede redistribuirlo y/o modificarlo bajo los términos de la Licencia Pública
General GNU publicada por la Free Software Foundation, versión 2 o (a su elección) cualquier versión posterior.
"""


def classFactory(iface):  # noqa: N802 (nombre exigido por QGIS)
    from .i18n import instalar
    instalar()          # idioma de QGIS, ANTES de importar el resto (hay textos que se leen al importar)
    from .plugin import ILEFree
    return ILEFree(iface)
