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
import datetime
from tabulate import tabulate
import textwrap

log = logging.getLogger(__name__)

class RDFGenerationResultConstants:
    # Export type
    RDF = 'rdf'
    RDF_EDP = 'rdf_edp'

    # Possible final estatus
    ERROR = 'Error'
    OK = 'Ok'
    WARNING = 'Warning'

    # Log item fields
    LOG_STEP = 'step'
    LOG_STATUS = 'status'
    LOG_MESSAGE = 'message'
    LOG_COMMAND_HISTORY = 'command_history'

    # Command history fields
    CO_COMMAND = 'command'
    CO_STATUS = 'status'
    CO_RETURN_CODE = 'return_code'
    CO_ERROR = 'error'

    # Steps for global process
    STEP_WORKING_DIR='working_dir'
    STEP_GENERATION_RDF='generation_rdf'
    STEP_RDF_PARSER='rdf_parser'
    STEP_VALIDATION='validation'
    STEP_VALIDATION_LOCAL='validation_local'
    STEP_VALIDATION_XMLLINT='validation_xmllint'
    STEP_VALIDATION_RIOT='validation_riot'
    STEP_BACKUP='backup'
    STEP_PROMOTION='promotion'
    STEP_COMPRESS='compress'
    STEP_NOTIFICATION='notification'
    STEP_CLEANING_UP='cleaning_working_dir'

    statuses = (OK, ERROR, WARNING)
    steps = (STEP_WORKING_DIR, STEP_GENERATION_RDF, STEP_RDF_PARSER, STEP_VALIDATION, STEP_VALIDATION_LOCAL, STEP_VALIDATION_XMLLINT, STEP_VALIDATION_RIOT, STEP_BACKUP, STEP_PROMOTION, STEP_COMPRESS, STEP_CLEANING_UP, STEP_NOTIFICATION)

class RDFGenerationResult():
    ''' exit information of the generator method to accurately inform the orchestrator service RDFExportService '''

    STEP_WIDTH = 20
    STATUS_WIDTH = 10
    MESSAGE_WIDTH = 45
    COMMAND_HISTORY_WIDTH = 45

    def __init__(self, process: str, export_profile: str = None):
        # Registry time process started
        self.start_time = datetime.datetime.now(datetime.timezone.utc)
        # Process identificator
        self.process = process
        # Configuration profile used by the export
        self.export_profile = export_profile
        # Scope used by the export
        self.export_scope = None
        # Logs registry
        self.logs = []
        # Registry time process started
        self.end_time = None
        # Object with information about the parser step
        self.rdf_xml_parser_result = None
        # Class route abstraction
        self.export_paths = None
        # Final status (ok or nok)
        self.final_status = None
        # final rdf file
        self.final_rdf = None
        # final compressed RDF file
        self.final_rdf_gzip = None
        # export type
        self.type = None
        # Bounded CKAN fallback diagnostics, included in the email report.
        self.recovery_summaries = []

    def __repr__(self):
        repr = (f"\n---------------------------------- Process ID: {self.process} ------------------------------------- \n"
                f"Type: {self.type} \n"
                f"Export profile: {self.export_profile} \n"
                f"Export scope: {self.export_scope} \n"
                f"Start Time: {self.start_time} \n"
                f"Logs: \n{ self.print_logs_tabulate() } \n")
        
        if self.final_rdf:
           repr +=(f"Final Rdf: {self.final_rdf}. \n")
        if self.final_rdf_gzip:
           repr +=(f"Final Rdf gzip: {self.final_rdf_gzip}. \n")

        if self.end_time:
            repr +=(f"End Time: {self.end_time}. \n"
                    f"Duration seconds: {self.get_duration_seconds()}. \n"
                    f"Final Status: {self.final_status}\n")
        repr += (f"\n---------------------------------- Process ID: {self.process} ------------------------------------- \n")
        return repr

    def _get_log_prefix(self, method_name):
        return f'[{self.__class__.__name__}][{method_name}]'

    def set_start_time(self, start_time): 
        self.start_time = start_time

    def set_end_time(self, end_time): 
        self.end_time = end_time

    def set_final_status(self, final_status): 
        self.final_status = final_status

    def get_final_status(self): 
        return self.final_status

    def get_end_time(self):
        if self.end_time:
            return self.end_time
        else: return ''

    def get_duration_seconds(self):
        '''Return elapsed export time in seconds once the export has ended.'''
        if not self.end_time:
            return None
        return (self.end_time - self.start_time).total_seconds()

    def get_report(self, catalog):
        '''Return the operational report shared by email and the RDF sidecar.'''
        return '\n'.join((
            f'Catálogo: {catalog}',
            f'Process Id: {self.process}',
            f'Perfil: {self.export_profile}',
            f'Ámbito: {self.export_scope}',
            f'Inicio: {self.start_time}',
            f'Fin: {self.end_time}',
            f'Duración (segundos): {self.get_duration_seconds()}',
            f'Estado final: {self.final_status}',
            f'RDF final: {self.final_rdf}',
            f'RDF gzip: {self.final_rdf_gzip}',
            'Logs:',
            self.print_logs_tabulate(),
            'Notas:',
            self.get_recovery_report(),
        ))

    def add_recovery_summary(self, recovery_summary):
        """Add one source-level bounded CKAN recovery summary."""
        self.recovery_summaries.append(recovery_summary)

    def has_recoveries(self):
        """Return whether the export rebuilt any RDF from CKAN."""
        return bool(self.recovery_summaries)

    def get_recovery_report(self):
        """Render bounded CKAN fallback diagnostics for report and email."""
        if not self.recovery_summaries:
            return 'Recuperaciones desde CKAN: ninguna'
        lines = ['Recuperaciones desde CKAN:']
        for summary in self.recovery_summaries:
            lines.append(
                'Fuente source_id={source_id} graph_uri={graph_uri} '
                'recovery_catalog_uri={recovery_catalog_uri} '
                'catalog_recovered={catalog_recovered}'.format(**summary))
            for entity_type, counts in summary['entities'].items():
                lines.append('  {}: {}'.format(
                    entity_type,
                    ', '.join('{}={}'.format(key, value)
                              for key, value in counts.items())))
            for sample in summary['samples']:
                lines.append(
                    '  Muestra action={action} type={type} package_id={package_id} '
                    'name={name} entity_uri={entity_uri} reason={reason}'.format(
                        **sample))
        return '\n'.join(lines)

    def get_export_profile(self):
        return self.export_profile

    def set_export_scope(self, export_scope):
        self.export_scope = export_scope

    def get_export_scope(self):
        return self.export_scope

    def set_rdf_xml_parser_result(self, rdf_xml_parser_result): 
        self.rdf_xml_parser_result = rdf_xml_parser_result

    def set_export_paths(self, export_paths): 
        self.export_paths = export_paths

    def get_final_rdf(self): 
        return self.final_rdf

    def set_final_rdf(self, final_rdf): 
        self.final_rdf = final_rdf

    def get_final_rdf_gzip(self):
        return self.final_rdf_gzip

    def set_final_rdf_gzip(self, final_rdf_gzip):
        self.final_rdf_gzip = final_rdf_gzip

    def get_type(self):
        return self.type

    def set_type(self, type): 
        self.type = type
        
    def add_log(self, step:str, status:str, message:str = None, command_history=None):
        ''' Stack log registry '''
        log = {RDFGenerationResultConstants.LOG_STEP: step, RDFGenerationResultConstants.LOG_STATUS: status, RDFGenerationResultConstants.LOG_MESSAGE: message, RDFGenerationResultConstants.LOG_COMMAND_HISTORY: command_history }
        self.logs.append(log)

    def get_status_from_log(self, step):
        ''' Retrieve the status for de step passed by argument, OK or Error '''
        for logi in self.logs:
            if logi.get(RDFGenerationResultConstants.LOG_STEP) == step:
                return logi.get(RDFGenerationResultConstants.LOG_STATUS)
        return None
    
    def is_generation_finished_ok(self):
        ''' Is finished the generation step correctly in current execution '''
        for logi in self.logs:
            if logi.get(RDFGenerationResultConstants.LOG_STEP) == RDFGenerationResultConstants.STEP_GENERATION_RDF:
                if logi.get(RDFGenerationResultConstants.LOG_STATUS) == RDFGenerationResultConstants.OK:
                    return True
        return False
    
    def print_logs_tabulate(self):
        data = []
        headers = ['Step', 'Status', 'Message', 'Command History' ]
        for logi in self.logs:
            step = self.wrap_text(logi.get('step'), self.STEP_WIDTH)
            status = self.wrap_text(logi.get('status'), self.STATUS_WIDTH)
            if logi.get('message') is not None:
                message = self.wrap_text(str(logi.get('message')), self.MESSAGE_WIDTH)
            else: message = ''
            if logi.get('command_history') is not None:
                command_history = self.wrap_text(str(logi.get('command_history')), self.COMMAND_HISTORY_WIDTH)
            else: command_history = ''
            data.append([step, status, message , command_history])
        return tabulate(data, headers=headers, tablefmt="grid")
    
    def wrap_text(self, text:str, width):
        text_final = ""
        lines = text.split("\n")
        for line in lines:
            if len(line) > width:
                w = textwrap.TextWrapper(width=width)
                line = '\n'.join(w.wrap(line))
            text_final += line + "\n"
        return text_final
