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
import gzip
import shutil
from pathlib import Path

log = logging.getLogger(__name__)

class CompressRdfException(Exception):
    pass

class CompressRdf:
    """Generar el .rdf.gz a partir del RDF ya validado y publicado."""

    def __init__(self, final_rdf:Path):
        self.final_rdf = final_rdf
        self.final_rdf_compress = None

    def compression(self):
        try:
            self.compress_file_in_gzip(self.final_rdf)
        except CompressRdfException as compress_e:
            log.debug(f'Error compressing rdf -> trying once again -> {compress_e}')
            self.compress_file_in_gzip(self.final_rdf)

        return self.final_rdf_compress

    def compress_file_in_gzip(self, filepath:Path):
        ''' Compress a file into GZIP format. '''

        if not filepath.is_file():
            raise CompressRdfException(f"File not found: {filepath}")
        
        gzip_filepath = filepath.with_suffix(filepath.suffix + '.gz')

        try:
            with filepath.open('rb') as f_in, gzip.open(gzip_filepath, 'wb', compresslevel=9) as f_out:
                shutil.copyfileobj(f_in, f_out)
        except OSError as e:
            # Remove broken/partial file if it exists
            if gzip_filepath.exists():
                try:
                    gzip_filepath.unlink()
                except OSError as rm_err:
                    raise CompressRdfException(f"Could not remove broken file: {gzip_filepath}") from rm_err
            error = f'File {filepath} could not be compressed in gzip. Excepcion {type(e)}: {str(e)}'
            raise CompressRdfException(error) from e
        
        self.final_rdf_compress = gzip_filepath

    def __str__(self) -> str:
        return f"{self.__class__.__name__}()"