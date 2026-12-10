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
import subprocess
from ...export.rdf_generation_result import RDFGenerationResultConstants
from ...harvester_config_reader import HarvesterConfigReader
from ...constants import DCATAPESConfigConstants as ConfigConstants

log = logging.getLogger(__name__)

class ValidatorXmllintException(Exception):
    pass

class ValidatorXmllint:
    """  Implement the technical validation of XML structure using xmllint """

    default_timeout=50

    def __init__(self, config_reader:HarvesterConfigReader):
        # Xmllint binary
        self.xmllint = config_reader.get_property(ConfigConstants.SECTION_RDF_EXPORT, 'rdf.export.xmllint_binary_path', 'xmllint')
        try:
            timeout = int(config_reader.get_property(ConfigConstants.SECTION_RDF_EXPORT, 'rdf.export.xmllint_timeout', '50'))
        except ValueError as error:
            timeout = self.default_timeout
            log.exception(error)
        self.timeout = timeout
        # Command history logs
        self.command_history = []

    def validate(self, filepath):
        if not self._check_xmllint_library():
            raise ValidatorXmllintException('Xmllint library not found')
        self.run_xmllint_validation(filepath)

    def run_xmllint_validation(self, filepath):
        command = [
            self.xmllint,  # Executable xmllint configurado.
            "--stream",  # Procesa el XML mediante la API de streaming.
            "--noout",  # No escribe el árbol XML resultante en stdout.
            str(filepath),  # Fichero XML/RDF que se valida.
        ]
        try:
            result = subprocess.run(
                command,  # Comando y argumentos que ejecuta xmllint.
                stdout=subprocess.DEVNULL,  # Descarta stdout; --noout evita salida RDF/XML.
                stderr=subprocess.PIPE,  # Conserva diagnósticos y errores para el informe.
                text=True,  # Devuelve stderr como texto, no como bytes.
                timeout=self.timeout,  # Tiempo máximo permitido para la validación.
            )
        except (subprocess.TimeoutExpired, OSError) as error:
            self.add_command_history(
                " ".join(map(str, command)),
                RDFGenerationResultConstants.ERROR,
                error.errno if isinstance(error, OSError) else None,
                str(error),
            )
            raise ValidatorXmllintException(
                f"Error running xmllint validation of {filepath} -> {error}"
            ) from error
        
        if result.returncode != 0:
            self.add_command_history(" ".join(map(str, command)),RDFGenerationResultConstants.ERROR, str(result.returncode), result.stderr)
            raise ValidatorXmllintException(f"Error running xmllint validation of {filepath} -> {result.stderr}")
        else:
            self.add_command_history(" ".join(map(str, command)),RDFGenerationResultConstants.OK, str(result.returncode))

    def _check_xmllint_library(self) -> bool:
        """Return whether configured xmllint executable can be resolved."""
        return shutil.which(self.xmllint) is not None
    
    def add_command_history(self, command:str, status:str, return_code:str = None, error:str = None):
        ''' Stack Command registry '''
        log = { RDFGenerationResultConstants.CO_COMMAND: command, RDFGenerationResultConstants.CO_STATUS: status, RDFGenerationResultConstants.CO_RETURN_CODE: return_code, RDFGenerationResultConstants.CO_ERROR: error }
        self.command_history.append(log)

    def get_command_history(self): 
        return self.command_history
    
    def __str__(self) -> str:
        return f"{self.__class__.__name__}()"
