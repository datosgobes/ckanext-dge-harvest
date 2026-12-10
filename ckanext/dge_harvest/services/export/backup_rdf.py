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
import shutil
from ...harvester_config_reader import HarvesterConfigReader
from ...constants import DCATAPESConfigConstants as ConfigConstants
from ...export.rdf_export_paths import RDFExportPaths
from pathlib import Path

log = logging.getLogger(__name__)

class BackupRdfException(Exception):
    pass

class BackupRdf:
    """BackupRdf class"""
    default_num_backups=5

    def __init__(self, process: str, config_reader:HarvesterConfigReader, export_paths:RDFExportPaths):
        self.process = process
        self.config_reader = config_reader
        self.export_paths = export_paths
        self.backup_path = self.export_paths.backup_working_dir
        self.final_path = self.export_paths.final_working_dir
        try:
            num_backups = int(self.config_reader.get_property(ConfigConstants.SECTION_RDF_EXPORT, 'rdf.export.nums_files_backups','5'))
        except ValueError as error:
            num_backups = self.default_num_backups
            log.exception(error)
        self.num_backups = num_backups
        self.backup_temp_dir = None

    def backup(self):
        ''' Returns the backup dir created or None in case no backup executed '''
        final_file = self.final_path / self.export_paths.filepath_final_rdf.name
        if not self.check_final_dir(final_file):
            return None

        # Create a backup of final RDF
        self.create_backup_current_final_version()
        # Clean up backups
        self.clean_oldest_backups()
        return self.backup_temp_dir
        
    def create_backup_current_final_version(self):
        self.backup_temp_dir = self.create_backup_folder()
        target_file = None
        current_filename = self.export_paths.filepath_final_rdf.name
        try:
            for src in self.final_path.iterdir():
                if src.is_file() and src.name in (
                        current_filename, current_filename + '.gz',
                        current_filename + '.txt'):
                    target_file = self.backup_temp_dir / src.name
                    shutil.copy2(src, target_file)
        except Exception as e:
            raise BackupRdfException(f"Error creating backup of final folder {target_file} .{str(e)}") from e

    def clean_oldest_backups(self):
        '''
        - Keep the last n versions according to configuration
        - Automatically delete the oldest backups when the limit is exceeded.
        '''
        backups = self.backup_path
        try:
            # Sort by newest to oldest and preserve the num_backups
            num = 0
            for src in sorted(backups.iterdir(), reverse=True):
                num += 1
                if num > int(self.num_backups):
                    self.delete_folder(src)

        except Exception as e:
            raise BackupRdfException(f"Error cleaning up backups: {str(e)}") from e
        
    def create_backup_folder(self):
        directory = self.backup_path / self.process
        try:
            directory.mkdir(parents=True, exist_ok=True)
        except PermissionError as e:
            raise BackupRdfException(f"Permission denied: unable to create directory '{directory}'.") from e
        except OSError as e:
            raise BackupRdfException(f"Unable to create directory '{directory}': {e}") from e
        return directory

    def check_final_dir(self, final_file):
        """Check The final dir folder, return the Path abstracion or None if empty, launch appropiate Exception in case of error"""
        if not isinstance(self.final_path, Path):
            raise BackupRdfException(f"Path not valid: {self.final_path}")
        if not self.final_path.exists():
            raise BackupRdfException(f"Path does not exist: {self.final_path}")
        if not self.final_path.is_dir():
            raise BackupRdfException(f"Path is not a directory: {self.final_path}")

        return final_file.is_file()
        
    def get_final_path(self):
        return self.final_path
    
    def get_backup_temp_dir(self):
        return self.backup_temp_dir

    def delete_folder(self,folder:Path):
        if folder.is_file():
            folder.unlink()
        else:
            for child in folder.iterdir():
                self.delete_folder(child)
            folder.rmdir()

    def __str__(self) -> str:
        return f"{self.__class__.__name__}()"
