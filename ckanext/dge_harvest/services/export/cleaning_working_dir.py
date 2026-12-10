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
import re
from pathlib import Path
from datetime import datetime, timezone, timedelta
from ...harvester_config_reader import HarvesterConfigReader
from ...constants import DCATAPESConfigConstants as ConfigConstants

log = logging.getLogger(__name__)

class CleaningWorkingDirException(Exception):
    pass

class CleaningWorkingDir:
    """ Implement the cleaning of the temporary workdir and the retention policy """
    default_days_failed_wordirs = 2

    def __init__(self, process: str, config_reader:HarvesterConfigReader):
        self.process = process
        try:
            days_failed_wordirs = int(config_reader.get_property(ConfigConstants.SECTION_RDF_EXPORT, 'rdf.export.days_failed_workdirs', '2'))
        except ValueError as error:
            days_failed_wordirs = self.default_days_failed_wordirs
            log.exception(error)
        self.days_failed_wordirs = days_failed_wordirs
        self.working_base = config_reader.get_property(ConfigConstants.SECTION_RDF_EXPORT, 'rdf.export.working_base.path')
        self.temp_working_dir = config_reader.get_property(ConfigConstants.SECTION_RDF_EXPORT, 'rdf.export.folder_temp.path')

    def cleaning(self):
        # Delete the temp working_dir when the execution finishes successfully,
        temp_working_dir = Path(self.temp_working_dir) / self.process
        try:
            self.delete_folder(temp_working_dir)
        except Exception as e:
            raise CleaningWorkingDirException(f"Error cleaning up temp working dir. {str(e)}") from e
        
        self.cleaning_old_temp_folders()

    def cleaning_old_temp_folders(self):
        ''' Cleaning up temp folders '''
        deleted_workdir = datetime.now(timezone.utc) - timedelta(days=self.days_failed_wordirs)
        deleted_workdir = deleted_workdir.strftime("%Y%m%d_%H%M%S_%f")[:-3]
        temp_dir = Path(self.temp_working_dir)
        pattern = r'^[0-9]{8}_[0-9]{6}_[0-9]{3}$'
        try:
            for src in sorted(temp_dir.iterdir()):
                if re.match(pattern, src.name) and (src.name < deleted_workdir):
                    self.delete_folder(src)
        except Exception as e:
            raise CleaningWorkingDirException(f"Error cleaning up temp working dir old folders. {str(e)}") from e

    def delete_folder(self,folder:Path):
        
        if not self.is_path_within_base(folder):
            raise CleaningWorkingDirException(f"Error deleting folder. Not valid path: {folder} must be inside: {self.working_base}")
        
        if not self.is_path_within_base_temp(folder):
            raise CleaningWorkingDirException(f"Error deleting folder. Not valid path: {folder} must be inside: {self.temp_working_dir}")
        
        if folder.is_file():
            folder.unlink()
        else:
            for child in folder.iterdir():
                self.delete_folder(child)
            folder.rmdir()

    '''
        Validate the delete path, it must be inside of config path rdf.export.working_base.path
    '''
    def is_path_within_base(self, path: Path):

        working_base = Path(self.working_base)
        try:
            path.relative_to(working_base)
            return True
        except ValueError:
            return False
        
    '''
        Validate the delete path, it must be inside of temp_working_dir
    '''
    def is_path_within_base_temp(self, path: Path):

        temp_working_dir = Path(self.temp_working_dir)
        try:
            path.relative_to(temp_working_dir)
            return True
        except ValueError:
            return False
    
    def __str__(self) -> str:
        return f"{self.__class__.__name__}()"
