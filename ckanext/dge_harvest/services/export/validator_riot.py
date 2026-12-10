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
import os
import subprocess
from ckantoolkit import h as tkh
from ...export.rdf_generation_result import RDFGenerationResultConstants
from ...harvester_config_reader import HarvesterConfigReader
from ...constants import DCATAPESConfigConstants as ConfigConstants

log = logging.getLogger(__name__)

class ValidatorRiotException(Exception):
    pass

class ValidatorRiot:
    """  Implement the technical validation of RDF/XML structure using riot """
    default_timeout=90

    def __init__(self, config_reader:HarvesterConfigReader):
        # Riot binary
        self.riot = config_reader.get_property(ConfigConstants.SECTION_RDF_EXPORT, 'rdf.export.riot_binary_path')
        # Java binary used by Riot, independent from the system default.
        self.java = config_reader.get_property(
            ConfigConstants.SECTION_RDF_EXPORT,
            'rdf.export.riot_java_binary_path',
            'java',
        )
        self.java_home = config_reader.get_property(
            ConfigConstants.SECTION_RDF_EXPORT,
            'rdf.export.riot_java_home',
            '',
        )
        try:
            timeout = int(config_reader.get_property(ConfigConstants.SECTION_RDF_EXPORT, 'rdf.export.riot_timeout', '50'))
        except ValueError as error:
            timeout = self.default_timeout
            log.exception(error)
        self.timeout = timeout
        # Riot validate with --check param
        self.riot_check = tkh.asbool(config_reader.get_property(ConfigConstants.SECTION_RDF_EXPORT, 'rdf.export.riot_check'))
        # Command history logs
        self.command_history = []

    def validate(self, filepath):
        if not self._check_riot_library():
            raise ValidatorRiotException(
                'Riot cannot run with configured Java environment'
            )
        self.run_riot_validation(filepath)

    def run_riot_validation(self, filepath):
        # Specific property that allows selecting the validation type
        if self.riot_check: # This validation show the error and save in logs, but never throw Exception
            command = [
                self.riot,  # Ejecutable Riot configurado.
                "--check",  # Activa comprobaciones adicionales de literales e IRIs.
                "--sink",  # Descarta los triples generados y evita escribir el RDF por stdout.
                "--syntax=RDF/XML",  # Fuerza RDF/XML como sintaxis de entrada.
                str(filepath),  # Fichero RDF que se valida.
            ]
        else:
            command = [
                self.riot,  # Ejecutable Riot configurado.
                "--validate",  # Valida estrictamente la entrada sin generar salida RDF.
                "--syntax=RDF/XML",  # Fuerza RDF/XML como sintaxis de entrada.
                str(filepath),  # Fichero RDF que se valida.
            ]
            
        try:
            result = subprocess.run(
                command,  # Comando y argumentos que ejecuta Riot.
                stdout=subprocess.DEVNULL,  # Descarta los triples RDF de salida.
                stderr=subprocess.PIPE,  # Conserva diagnósticos y errores para el informe.
                text=True,  # Devuelve stderr como texto, no como bytes.
                timeout=self.timeout,  # Tiempo máximo permitido para la validación.
                env=self._get_java_environment(),  # Entorno Java configurado para Riot.
            )
        except (subprocess.TimeoutExpired, OSError) as error:
            self.add_command_history(
                " ".join(map(str, command)),
                RDFGenerationResultConstants.ERROR,
                error.errno if isinstance(error, OSError) else None,
                str(error),
            )
            if not self.riot_check:
                raise ValidatorRiotException(
                    f"Error running riot validation of {filepath} -> {error}"
                ) from error
            return

        if result.returncode != 0:
            self.add_command_history(" ".join(map(str, command)), RDFGenerationResultConstants.ERROR, str(result.returncode), result.stderr)
            if not self.riot_check:
                raise ValidatorRiotException(f"Error running riot validation of {filepath} -> {result.stderr}")
        else:
            self.add_command_history(
                " ".join(map(str, command)),
                RDFGenerationResultConstants.OK,
                str(result.returncode),
                result.stderr,
            )

    def _check_riot_library(self) -> bool:
        """Return whether Riot starts with configured Java environment."""
        command = [self.riot, "--version"]
        try:
            result = subprocess.run(
                command,  # Comando y argumentos para comprobar Riot.
                capture_output=True,  # Captura la salida de --version.
                text=True,  # Devuelve la salida como texto, no como bytes.
                timeout=self.timeout,  # Tiempo máximo para iniciar Riot.
                env=self._get_java_environment(),  # Entorno Java configurado para Riot.
            )
        except (subprocess.TimeoutExpired, OSError) as error:
            self.add_command_history(
                " ".join(map(str, command)),
                RDFGenerationResultConstants.ERROR,
                error.errno if isinstance(error, OSError) else None,
                str(error),
            )
            return False

        if result.returncode != 0:
            self.add_command_history(
                " ".join(map(str, command)),
                RDFGenerationResultConstants.ERROR,
                str(result.returncode),
                result.stderr,
            )
            return False
        return True

    def _get_java_environment(self):
        """Build environment used by all Riot commands."""
        environment = os.environ.copy()
        environment['JAVA'] = self.java
        if self.java_home:
            environment['JAVA_HOME'] = self.java_home
        else:
            environment.pop('JAVA_HOME', None)
        return environment
    
    def add_command_history(self, command:str, status:str, return_code:str = None, error:str = None):
        ''' Stack Command registry '''
        log = { RDFGenerationResultConstants.CO_COMMAND: command, RDFGenerationResultConstants.CO_STATUS: status, RDFGenerationResultConstants.CO_RETURN_CODE: return_code, RDFGenerationResultConstants.CO_ERROR: error }
        self.command_history.append(log)

    def get_command_history(self): 
        return self.command_history
    
    def __str__(self) -> str:
        return f"{self.__class__.__name__}()"
