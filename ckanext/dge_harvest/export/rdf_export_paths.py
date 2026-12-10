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
from pathlib import Path

from ..harvester_config_reader import HarvesterConfigReader
from ..constants import DCATAPESConfigConstants as ConfigConstants
from ..export import export_utils

log = logging.getLogger(__name__)

class RDFExportPathsException(Exception):
  pass

class RDFExportPaths:
    """Route abstraction class"""

    def __init__(self, config_reader:HarvesterConfigReader, data_dict,
                 process: str, is_edp: bool):
        self.config_reader = config_reader
        self.data_dict = data_dict
        self.process = process
        self.is_edp = True if is_edp else False
        self.export_scope = self.data_dict.get('export_scope')
        self.working_base = self.config_reader.get_property(ConfigConstants.SECTION_RDF_EXPORT, 'rdf.export.working_base.path')

        self.set_temp_working_dir()
        self.set_backup_working_dir()
        self.set_final_dir()

        filename_rdf = export_utils.get_filename_rdf(
            self.is_edp, self.config_reader, self.export_scope)
        self.filepath_final_rdf = self._set_filepath_temp_working_dir(
            filename_rdf)
        if self.data_dict.get('filename'):
            self.filepath_final_rdf = Path(export_utils._get_final_filepath(
                self.filepath_final_rdf, self.data_dict.get('filename')))

        self.filepath_rdf_root_catalog_template = (
            self._set_filepath_temp_working_dir(self.config_reader.get_property(
                ConfigConstants.SECTION_RDF_EXPORT,
                'rdf.export.root_catalog_template.file_name',
                'datosgobes_root_catalog.rdf')))
        self.filepath_rdf_internal_subcatalog_template = (
            self._set_filepath_temp_working_dir(self.config_reader.get_property(
                ConfigConstants.SECTION_RDF_EXPORT,
                'rdf.export.internal_subcatalog_template.file_name',
                'datosgobes_subcatalog.rdf')))
        self.filepath_datasets_dataservices = (
            self._set_filepath_temp_working_dir(self.config_reader.get_property(
                ConfigConstants.SECTION_RDF_EXPORT,
                'rdf.export.datasets_dataservices.file_name',
                'datasets_dataservices.xml')))
        self.filepath_metadata = self._set_filepath_temp_working_dir(
            self.config_reader.get_property(
                ConfigConstants.SECTION_RDF_EXPORT,
                'rdf.export.metadata.file_name', 'metadata.xml'))
        self.filepath_subcatalogs = self._set_filepath_temp_working_dir(
            self.config_reader.get_property(
                ConfigConstants.SECTION_RDF_EXPORT,
                'rdf.export.subcatalogs.file_name', 'subcatalogs.xml'))

    def __repr__(self):
        return f"RDFExportPaths: {self.process}"
    
    def _set_filepath_temp_working_dir(self, filename):
        return Path(self.temp_working_dir) / filename 
    
    def _create_dir(self, path: Path) -> Path:
        try:
            path.mkdir(parents=True, exist_ok=True)
        except PermissionError as e:
            error = f"Permission denied: unable to create directory '{path}'."
            raise RDFExportPathsException(error) from e
        except OSError as e:
            error = f"Unable to create directory '{path}': {e}"
            raise RDFExportPathsException(error) from e
        return path
    
    def set_temp_working_dir(self):
        ''' create a subdir working for current execution '''
        working_temp = self.config_reader.get_property(ConfigConstants.SECTION_RDF_EXPORT, 'rdf.export.folder_temp.path')
        temp_path = Path(working_temp) / self.process
        self.temp_working_dir = self._create_dir(temp_path)

    def get_temp_working_dir(self):
        return self.temp_working_dir
        
    def get_filepath_final_rdf(self):
        return self.filepath_final_rdf


    def set_backup_working_dir(self):
        ''' Create General backup folder '''
        backup = self.config_reader.get_property(ConfigConstants.SECTION_RDF_EXPORT, 'rdf.export.folder_backup.path')
        backup_path = Path(backup)
        self.backup_working_dir = self._create_dir(backup_path)

    def set_final_dir(self):
        ''' Create Final folder'''
        final = self.config_reader.get_property(ConfigConstants.SECTION_RDF_EXPORT, 'rdf.export.folder_final.path')
        final_path = Path(final)
        self.final_working_dir = self._create_dir(final_path)

    def get_resume(self):
        resume = (f" Working temporary dir generated at: {self.temp_working_dir} \n"
                    f"Temp final_rdf: {self.get_working_base_file(self.filepath_final_rdf)}.\n"
                    f"Temp rdf_root_catalog_template: {self.get_working_base_file(self.filepath_rdf_root_catalog_template)}.\n"
                    f"Temp rdf_internal_subcatalog_template: {self.get_working_base_file(self.filepath_rdf_internal_subcatalog_template)}.\n"
                    f"Temp datasets_dataservices: {self.get_working_base_file(self.filepath_datasets_dataservices)}.\n"
                    f"Temp metadata: {self.get_working_base_file(self.filepath_metadata)}.\n"
                    f"Temp subcatalogs: {self.get_working_base_file(self.filepath_subcatalogs)} \n")
        return resume
    
    def get_working_base_file(self, filepath:Path):
        base_file = str(filepath.relative_to(self.working_base))
        return base_file
