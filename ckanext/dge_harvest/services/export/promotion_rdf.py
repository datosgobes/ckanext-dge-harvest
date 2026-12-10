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
import os
from pathlib import Path
from ...export.rdf_export_paths import RDFExportPaths
import tempfile

log = logging.getLogger(__name__)

class PromotionRdfException(Exception):
    pass

class PromotionRdf:
    """Promoción controlada del RDF definitivo"""

    def __init__(self, process: str, export_paths:RDFExportPaths):
        self.process = process
        self.export_paths = export_paths
        self.final_path = self.export_paths.final_working_dir

    def promote(self):
        ''' Promover el RDF temporal a publicado con tratamiento controlado de errores de filesystem. '''
        self.check_final_path()
        final_rdf = self.promote_file(self.export_paths.filepath_final_rdf)
        return final_rdf

    def promote_file(self, file: Path):
        ''' Promote export path file to final dir '''
        if not file.is_file():
            raise PromotionRdfException(f"Error promoting: {file}. is not a file.")
        
        temp_path = None
        try:
            # Create a temporary file; delete=False so we can move it later
            with tempfile.NamedTemporaryFile(
                dir=self.final_path,
                prefix=f".{file.stem}.",
                suffix=".tmp",
                delete=False,
            ) as tmp:
                temp_path = Path(tmp.name)

            final_file = self.final_path / file.name

            # Copy to temporary file
            shutil.copy2(file, temp_path)
        
            # Move to final destination
            os.replace(temp_path, final_file)

        except Exception as e:
            # Remove temporary file
            if temp_path and temp_path.exists():
                temp_path.unlink()
            raise PromotionRdfException(f"Error promoting a file: {final_file}. {str(e)}") from e
        
        return final_file
        
    def check_final_path(self):
        ''' Check Final path situation '''
        if not self.final_path.exists():
            raise PromotionRdfException(f"Final Path does not exist: {self.final_path}")
        if not self.final_path.is_dir():
            raise PromotionRdfException(f"Final Path is not a directory: {self.final_path}")

    def __str__(self) -> str:
        return f"{self.__class__.__name__}()"