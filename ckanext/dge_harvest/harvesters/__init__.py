# Copyright (C) 2026 Entidad Pública Empresarial Red.es
#
# This file is part of "dge-harvest (datos.gob.es)".
#
# This program is free software: you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation, either version 2 of the License, or
# (at your option) any later version.
#
# This program is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See the
# GNU General Public License for more details.
#
# You should have received a copy of the GNU General Public License
# along with this program. If not, see <http://www.gnu.org/licenses/>.

#!/usr/bin/env python
# -*- coding: utf-8 -*-

"""Harvester package with lazy exports to avoid import cycles at startup."""

__all__ = (
    "DGERDFHarvester",
    "DGENTIRDFHarvester",
    "DGEDCATAPESRDFHarvester",
)


def __getattr__(name):
    """Load concrete harvester classes only when requested."""
    modules = {
        "DGERDFHarvester": "dge_harvester",
        "DGENTIRDFHarvester": "dge_nti_harvester",
        "DGEDCATAPESRDFHarvester": "dge_dcat_ap_es_harvester",
    }
    module_name = modules.get(name)
    if module_name is None:
        raise AttributeError(name)

    module = __import__(
        "ckanext.dge_harvest.harvesters." + module_name,
        fromlist=[name],
    )
    return getattr(module, name)
