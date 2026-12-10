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
from datetime import datetime, timezone
from ckantoolkit import h as tkh
from ckan.plugins.toolkit import config

from ...constants import DCATAPESConfigConstants as ConfigConstants
from ...constants import ExportCatalogConstants
from ...harvester_config_reader import HarvesterConfigReader
from ...export.rdf_generation_result import RDFGenerationResult, RDFGenerationResultConstants
from ...export.rdf_export_paths import RDFExportPaths, RDFExportPathsException
from ...export.rdf_export_generator import RDFExportGenerator, RDFExportGeneratorException
from ...export.rdf_xml_parser_base import RDFXmlParserException
from .backup_rdf import BackupRdf, BackupRdfException
from .validator_local_rdf import ValidatorLocalRdf, ValidatorLocalRdfException
from .validator_riot import ValidatorRiot, ValidatorRiotException
from .validator_xmllint import ValidatorXmllint, ValidatorXmllintException
from .notification_rdf import NotificacionExportRdf, NotificationExportRdfException
from .cleaning_working_dir import CleaningWorkingDir, CleaningWorkingDirException
from .promotion_rdf import PromotionRdf, PromotionRdfException
from .compress_rdf import CompressRdf, CompressRdfException


log = logging.getLogger(__name__)

class RDFExportServiceException(Exception):
  pass

class RDFExportService():
    ''' Reusable orchestrator service for the complete RDF export workflow '''

    def __init__(self, config_filepath:str, is_edp:bool, context, data_dict):
        # config file path
        self.config_filepath = config_filepath
        # config object
        self.config_reader = self._get_config_reader(config_filepath)
        self.is_edp = True if is_edp else False
        self.context = context
        self.data_dict = data_dict
        self.export_profile = self._get_export_profile(self.is_edp, self.data_dict.get('export_scope'))
        # Define the process execution identifier for temp working dir based in datetime
        self.process = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S_%f")[:-3]
        # Validator local rdf files
        self.validator_local = None
        # validator riot
        self.validator_riot = None
        # validator xmllint
        self.validator_xmllint = None
        # generation result object
        self.generation_result = RDFGenerationResult(self.process, self.export_profile)
        self.generation_result.set_export_scope(
            self.data_dict.get('export_scope')
            or ExportCatalogConstants.EXPORT_SCOPE_FULL)
        # Object for route path abstraction
        self.export_paths = None
        # Object notificacion
        self.notification = None
        # Flag send notification if error happens, or always
        self.mail_notification_send_only_on_error = tkh.asbool(
            self._get_export_config_property(
                'mail_notification_send_only_on_error'))
        # Object cleaning working dir
        self.cleaning_working_dir = CleaningWorkingDir(self.process, self.config_reader)
        # backup object
        self.backups = None
        # use xmllint
        self.xmllint = tkh.asbool(
            self._get_export_config_property('xmllint'))
        # Continue if errors happens in xmllint
        self.xmllint_continue_if_error = tkh.asbool(
            self._get_export_config_property('xmllint_continue_if_error'))
        # use riot
        self.riot = tkh.asbool(self._get_export_config_property('riot'))
        # Continue if errors happens in riot
        self.riot_continue_if_error = tkh.asbool(
            self._get_export_config_property('riot_continue_if_error'))
        # Object for promotion 
        self.promotion = None
        # Object for compression
        self.compress = None
        # Flag compression
        self.compression_default = tkh.asbool(
            self._get_export_config_property(
                'compression', 'rdf.export.compresion_default'))

    def main_generate_export(self) -> RDFGenerationResult:
        ''' Main orchestation function, control the flow and delegate in _init functions to log messages and/or throw errors 
            Return:
                RDFGenerationResult
        '''
        try:
            # 1. STEP_WORKING_DIR
            self._init_export_paths()
            # 2. STEP_GENERATION_RDF & STEP_RDF_PARSER
            self._init_export_generation()
            # 3. STEP_VALIDATION_LOCAL
            self._init_validation_local()
            # 4. STEP_VALIDATION_XMLLINT
            if self.xmllint:
                self._init_validation_xmllint()
            # 5. STEP_VALIDATION_RIOT
            if self.riot:
                self._init_validation_riot()

            # 6. STEP_BACKUP
            self._init_backup()

            # 7. STEP_PROMOTION
            self._init_promotion()
            # 8. STEP_COMPRESS
            if self.compression_default:
                self._init_compression()

            # 9. STEP_CLEANING_UP
            self._init_cleaning_working_dir()

            self.generation_result.set_final_status(RDFGenerationResultConstants.OK)

        except RDFExportServiceException as error:
            # Cleaning up workings dir
            self.cleaning_working_dir.cleaning_old_temp_folders()
            log.exception(f'Exception in Export Service: {str(error)}')
            self.generation_result.set_final_status(RDFGenerationResultConstants.ERROR)
        finally:
            self.generation_result.set_end_time(datetime.now(timezone.utc))

        self._write_generation_report()
        
        try:
            # 11. STEP_NOTIFICATION
            # Send notification if and errors happens
            if ((self.generation_result.get_final_status()
                 == RDFGenerationResultConstants.ERROR
                 and self.mail_notification_send_only_on_error)
                    or self.generation_result.has_recoveries()):
                self._init_notification()
            # Send notification always
            elif not self.mail_notification_send_only_on_error:
                self._init_notification()
            # Not send notification
            else:
                pass
        except RDFExportServiceException as error:
            log.exception(
                'RDF export notification failed for process %s: %s',
                self.process, error)

        return self.generation_result

    def _write_generation_report(self):
        '''Write the notification report beside the final or failed temp RDF.'''
        final_rdf = self.generation_result.get_final_rdf()
        if (not final_rdf
                and self.generation_result.get_final_status()
                == RDFGenerationResultConstants.ERROR
                and self.export_paths):
            final_rdf = self.export_paths.filepath_final_rdf
        if not final_rdf:
            return
        catalog = (self.data_dict.get('catalog') or self.data_dict.get('catalog_id')
                   or self.data_dict.get('id') or self.data_dict.get('name')
                   or config.get('ckan.site_title', 'datos.gob.es'))
        try:
            report_path = final_rdf.with_suffix(final_rdf.suffix + '.txt')
            report_path.write_text(
                self.generation_result.get_report(catalog), encoding='utf-8')
        except OSError:
            log.exception('Unable to write RDF export report for %s', final_rdf)

    def _init_export_paths(self):
        ''' Create working dir and associated paths
            Returns: None
            Raises:
                RDFExportServiceException: if an error has occurred
        '''
        try:
            self.export_paths = RDFExportPaths(
                self.config_reader, self.data_dict, self.process, self.is_edp)
            self.generation_result.set_export_paths(self.export_paths)
            message = f"Temporary working dir: {str(self.export_paths.get_temp_working_dir())}"
            self.generation_result.add_log(RDFGenerationResultConstants.STEP_WORKING_DIR, RDFGenerationResultConstants.OK,message, self.export_paths.get_resume())
        except RDFExportPathsException as error:
            self.generation_result.add_log(RDFGenerationResultConstants.STEP_WORKING_DIR, RDFGenerationResultConstants.ERROR, str(error))
            raise RDFExportServiceException(error) from error
        except Exception as error:
            self.generation_result.add_log(RDFGenerationResultConstants.STEP_WORKING_DIR, RDFGenerationResultConstants.ERROR, str(error))
            raise RDFExportServiceException(error) from error

    def _init_export_generation(self):
        ''' Performs Generation and parser rdfs 
            Returns: None
            Raises:
                RDFExportServiceException: if an error has occurred
        '''
        rdf_export_generator = RDFExportGenerator(self.config_filepath, self.is_edp, self.export_paths)
        try:
            rdf_xml_parser_result = rdf_export_generator.dge_harvest_catalog_show_rdf(
                self.context, self.data_dict)
            self.generation_result.set_rdf_xml_parser_result(rdf_xml_parser_result)
            for recovery_summary in rdf_xml_parser_result.get_recovery_summaries():
                self.generation_result.add_recovery_summary(recovery_summary)
            self.generation_result.add_log(RDFGenerationResultConstants.STEP_RDF_PARSER, RDFGenerationResultConstants.OK, rdf_xml_parser_result.get_resume())
            message = f"Temporary Final file genereated: {str(self.export_paths.get_filepath_final_rdf())}"
            self.generation_result.add_log(RDFGenerationResultConstants.STEP_GENERATION_RDF, RDFGenerationResultConstants.OK, message)
        except RDFXmlParserException as error:
            self.generation_result.add_log(RDFGenerationResultConstants.STEP_RDF_PARSER, RDFGenerationResultConstants.ERROR, str(error))
            raise RDFExportServiceException(error) from error
        except RDFExportGeneratorException as error:
            self.generation_result.add_log(RDFGenerationResultConstants.STEP_GENERATION_RDF, RDFGenerationResultConstants.ERROR, str(error))
            raise RDFExportServiceException(error) from error
        except Exception as error:
            self.generation_result.add_log(RDFGenerationResultConstants.STEP_GENERATION_RDF, RDFGenerationResultConstants.ERROR, str(error))
            raise RDFExportServiceException(error) from error

    def _init_validation_local(self):
        ''' Validate local rdfs previously generated
            Returns: None
            Raises:
                RDFExportServiceException: if an error has occurred
        '''
        self.validator_local = ValidatorLocalRdf()
        try:
            self.validator_local.validate(self.export_paths.filepath_final_rdf)
            self.generation_result.add_log(RDFGenerationResultConstants.STEP_VALIDATION_LOCAL, RDFGenerationResultConstants.OK)
        except ValidatorLocalRdfException as error:
            self.generation_result.add_log(RDFGenerationResultConstants.STEP_VALIDATION_LOCAL, RDFGenerationResultConstants.ERROR, str(error))
            raise RDFExportServiceException(error) from error
        except Exception as error:
            self.generation_result.add_log(RDFGenerationResultConstants.STEP_VALIDATION_LOCAL, RDFGenerationResultConstants.ERROR, str(error))
            raise RDFExportServiceException(error) from error

    def _init_validation_xmllint(self):
        ''' Validate rdfs previously generated with xmllint
            Returns: None
            Raises:
                RDFExportServiceException: if an error has occurred
        '''
        self.validator_xmllint = ValidatorXmllint(self.config_reader)
        try:
            self.validator_xmllint.validate(self.export_paths.filepath_final_rdf)
            self.generation_result.add_log(RDFGenerationResultConstants.STEP_VALIDATION_XMLLINT, RDFGenerationResultConstants.OK, None, self.validator_xmllint.get_command_history())
        except ValidatorXmllintException as error:
            self.generation_result.add_log(RDFGenerationResultConstants.STEP_VALIDATION_XMLLINT, RDFGenerationResultConstants.ERROR, str(error), self.validator_xmllint.get_command_history())
            if not self.xmllint_continue_if_error: # if it is allowed to continue the export, but the problem is logged.
                raise RDFExportServiceException(error) from error
        except Exception as error:
            self.generation_result.add_log(RDFGenerationResultConstants.STEP_VALIDATION_XMLLINT, RDFGenerationResultConstants.ERROR, str(error), self.validator_xmllint.get_command_history())
            if not self.xmllint_continue_if_error:
                raise RDFExportServiceException(error) from error
        
    def _init_validation_riot(self):
        ''' Validate rdfs previously generated with riot
            Returns: None
            Raises:
                RDFExportServiceException: if an error has occurred
        '''
        self.validator_riot = ValidatorRiot(self.config_reader)
        try:
            self.validator_riot.validate(self.export_paths.filepath_final_rdf)
            self.generation_result.add_log(RDFGenerationResultConstants.STEP_VALIDATION_RIOT, RDFGenerationResultConstants.OK, None, self.validator_riot.get_command_history())
        except ValidatorRiotException as error:
            self.generation_result.add_log(RDFGenerationResultConstants.STEP_VALIDATION_RIOT, RDFGenerationResultConstants.ERROR, str(error), self.validator_riot.get_command_history())
            if not self.riot_continue_if_error: # if it is allowed to continue the export, but the problem is logged.
                raise RDFExportServiceException(error) from error
        except Exception as error:
            self.generation_result.add_log(RDFGenerationResultConstants.STEP_VALIDATION_RIOT, RDFGenerationResultConstants.ERROR, str(error), self.validator_riot.get_command_history())
            raise RDFExportServiceException(error) from error

    def _init_backup(self):
        ''' Backup of the final working dir
            Returns: None
            Raises:
                RDFExportServiceException: if an error has occurred
        '''
        self.backup = BackupRdf(self.process, self.config_reader, self.export_paths)
        try:
            temp_dir = self.backup.backup()
            if temp_dir:
                message = f"Backup generated succesfully in: {str(temp_dir)}"
            else:
                message = f"Final directory is empty, nothing to backup"
            self.generation_result.add_log(RDFGenerationResultConstants.STEP_BACKUP, RDFGenerationResultConstants.OK, message)
        except BackupRdfException as error:
            self.generation_result.add_log(RDFGenerationResultConstants.STEP_BACKUP, RDFGenerationResultConstants.ERROR, str(error))
            raise RDFExportServiceException(error) from error
        except Exception as error:
            self.generation_result.add_log(RDFGenerationResultConstants.STEP_BACKUP, RDFGenerationResultConstants.ERROR, str(error))
            raise RDFExportServiceException(error) from error

    def _init_cleaning_working_dir(self):
        ''' Backup of the final working dir
            Returns: None
        '''
        try:
            self.cleaning_working_dir.cleaning()
            message = f"Cleaning up working temporary dir succesfully"
            self.generation_result.add_log(RDFGenerationResultConstants.STEP_CLEANING_UP, RDFGenerationResultConstants.OK, message)
        except CleaningWorkingDirException as error:
            self.generation_result.add_log(RDFGenerationResultConstants.STEP_CLEANING_UP, RDFGenerationResultConstants.ERROR, str(error))
            log.exception(f'Exception Cleaning working dir: {str(error)}')
        except Exception as error:
            self.generation_result.add_log(RDFGenerationResultConstants.STEP_CLEANING_UP, RDFGenerationResultConstants.ERROR, str(error))
            log.exception(f'Exception Cleaning working dir: {str(error)}')

    def _init_promotion(self):
        ''' Promote final rdfs
            Returns: None
            Raises:
                RDFExportServiceException: if an error has occurred
        '''
        self.promotion = PromotionRdf(self.process, self.export_paths)
        try:
            final_rdf = self.promotion.promote()
            self.generation_result.set_final_rdf(final_rdf)
            message = f"New Final version published at: {self.export_paths.final_working_dir}"
            self.generation_result.add_log(RDFGenerationResultConstants.STEP_PROMOTION, RDFGenerationResultConstants.OK, message)
        except PromotionRdfException as error:
            self.generation_result.add_log(RDFGenerationResultConstants.STEP_PROMOTION, RDFGenerationResultConstants.ERROR, str(error))
            raise RDFExportServiceException(error) from error
        except Exception as error:
            self.generation_result.add_log(RDFGenerationResultConstants.STEP_PROMOTION, RDFGenerationResultConstants.ERROR, str(error))
            raise RDFExportServiceException(error) from error
    
    def _init_compression(self):
        ''' Compress final rdf already promoted
            Returns: None
            Raises:
                RDFExportServiceException: if an error has occurred
        '''
        self.compress = CompressRdf(self.generation_result.get_final_rdf())
        try:
            final_rdf_compress = self.compress.compression()
            self.generation_result.set_final_rdf_gzip(final_rdf_compress)
            message = f"New Final version compressed published at: {final_rdf_compress}"
            self.generation_result.add_log(RDFGenerationResultConstants.STEP_COMPRESS, RDFGenerationResultConstants.OK, message)
        except CompressRdfException as error:
            self.generation_result.add_log(RDFGenerationResultConstants.STEP_COMPRESS, RDFGenerationResultConstants.ERROR, str(error))
            raise RDFExportServiceException(error) from error
        except Exception as error:
            self.generation_result.add_log(RDFGenerationResultConstants.STEP_COMPRESS, RDFGenerationResultConstants.ERROR, str(error))
            raise RDFExportServiceException(error) from error
        
    def _init_notification(self):
        ''' Send Notification
            Returns: None
            Raises:
                NotificationExportRdfException: if an error has occurred
        '''
        self.notification = NotificacionExportRdf(
            self.config_reader, self.generation_result, self.data_dict)
        try:
            message = self.notification.notificate()
            self.generation_result.add_log(RDFGenerationResultConstants.STEP_NOTIFICATION, RDFGenerationResultConstants.OK, message)
        except NotificationExportRdfException as error:
            self.generation_result.add_log(RDFGenerationResultConstants.STEP_NOTIFICATION, RDFGenerationResultConstants.ERROR, str(error))
            raise RDFExportServiceException(error) from error
        except Exception as error:
            self.generation_result.add_log(RDFGenerationResultConstants.STEP_NOTIFICATION, RDFGenerationResultConstants.ERROR, str(error))
            raise RDFExportServiceException(error) from error
    
    def __repr__(self):
        return f"RDFExportService: {self.process}"

    def get_process(self): 
        return self.process
    
    def set_rdf_generation_result(self, generation_result:RDFGenerationResult):
        self.generation_result = generation_result
    
    def _get_log_prefix(self, method_name):
        return f'[{self.__class__.__name__}][{method_name}]'
    
    def _get_config_reader(self, harvester_config_filepath:str=None) -> HarvesterConfigReader:
        filepath = harvester_config_filepath if harvester_config_filepath else config.get('ckanext.dge_harvest.export.config.filepath', '')
        harvester_config_reader = HarvesterConfigReader(filepath)
        return harvester_config_reader

    @staticmethod
    def _get_export_profile(is_edp, export_scope):
        '''Return the canonical configuration profile for this export.'''
        if not is_edp:
            return ExportCatalogConstants.EXPORT_PROFILE_INTERNAL
        if export_scope == ExportCatalogConstants.EXPORT_SCOPE_OPEN:
            return ExportCatalogConstants.EXPORT_PROFILE_EDP_OPEN
        if export_scope == ExportCatalogConstants.EXPORT_SCOPE_PROTECTED:
            return ExportCatalogConstants.EXPORT_PROFILE_EDP_PROTECTED
        return ExportCatalogConstants.EXPORT_PROFILE_EDP_FULL

    def _get_export_config_property(self, property_name,
                                    legacy_property_name=None, default=None):
        '''Read a profile property, falling back to the current global key.'''
        missing = object()
        value = self.config_reader.get_property(
            ConfigConstants.SECTION_RDF_EXPORT,
            'rdf.export.{0}.{1}'.format(self.export_profile, property_name),
            missing)
        if value is not missing:
            return value
        return self.config_reader.get_property(
            ConfigConstants.SECTION_RDF_EXPORT,
            legacy_property_name or 'rdf.export.{0}'.format(property_name),
            default)
    
    def get_export_paths(self) -> RDFExportPaths:
        return self.export_paths
