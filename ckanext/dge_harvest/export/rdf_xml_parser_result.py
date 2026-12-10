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
# coding=utf-8
import logging

log = logging.getLogger(__name__)

class RDFXmlParserResult():
    ''' Information about the rdf parser result  '''

    def __init__(self, datasets=None, dataservices=None, subcatalogs_size=None, subcatalogs_of_main_catalog = None):
        #  Number of root catalogs
        self.root_catalog = 1
        # Subcatalog in main catalog
        self.subcatalogs_of_main_catalog = subcatalogs_of_main_catalog
        # Subcatalogs size
        self.subcatalogs_size = subcatalogs_size
        # Total number of Datasets
        self.datasets = datasets
        # Total number of dataservices
        self.dataservices = dataservices
        # Bounded details of entities rebuilt from CKAN during RDF export.
        self.recovery_summaries = []

    def set_datasets(self, datasets):
        self.datasets = datasets

    def set_dataservices(self, dataservices):
        self.dataservices = dataservices

    def set_subcatalogs_size(self, subcatalogs_size):
        self.subcatalogs_size = subcatalogs_size

    def set_subcatalogs_of_main_catalog(self, subcatalogs_main_catalog):
        self.subcatalogs_main_catalog = subcatalogs_main_catalog

    def get_root_catalog(self):
        return self.root_catalog
    
    def get_subcatalogs_main_catalog(self):
        return self.subcatalogs_of_main_catalog
    
    def get_subcatalogs_size(self):
        return self.subcatalogs_size
    
    def get_datasets(self):
        return self.datasets

    def get_dataservices(self):
        return self.dataservices

    def set_recovery_summaries(self, recovery_summaries):
        """Store bounded diagnostics of CKAN recoveries during export."""
        self.recovery_summaries = recovery_summaries or []

    def get_recovery_summaries(self):
        """Return bounded diagnostics of CKAN recoveries during export."""
        return self.recovery_summaries

    def get_resume(self):
        resume = (f" -- Number of elements writing in final export file --\n"
                    f"Number of root catalogs = {self.root_catalog}.\n"
                    f"Number Subcatalogs in main: {len(self.subcatalogs_of_main_catalog)}.\n"
                    f"Number of subcatalogs in other subcatalogs = {self.subcatalogs_size - len(self.subcatalogs_of_main_catalog)}. \n"
                    f"Datasets: {self.datasets}.\n"
                    f"Dataservices: {self.dataservices}.\n")
        return resume
    
    def get_resume_full(self):
        resume = (f" -- Number of elements writing in final export file --\n"
                    f"Number of root catalogs = {self.root_catalog}.\n"
                    f"Number of subcatalogs in main catalog = {len(self.subcatalogs_of_main_catalog)}.\n"
                    f"Subcatalogs in main: {str(self.subcatalogs_of_main_catalog)}.\n"
                    f"Number of subcatalogs = {self.subcatalogs_size}.\n"
                    f"Number of subcatalogs in other subcatalogs = {self.subcatalogs_size - len(self.subcatalogs_of_main_catalog)}.\n"
                    f"Datasets: {self.datasets}.\n"
                    f"Dataservices: {self.dataservices}.\n")
        return resume