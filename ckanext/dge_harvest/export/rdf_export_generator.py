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

#!/usr/bin/env python
# -*- coding: utf-8 -*-

import datetime
import inspect
import logging

from rdflib import Literal, URIRef

from ckan.plugins import toolkit
from ckan.plugins.toolkit import config
from ckanext.dcat.utils import catalog_uri

from ..constants import (
    CommonPackageConstants,
    DCATAPESConfigConstants as ConfigConstants,
    DCATAPESHarvesterConstants as HarvesterConstants,
    DCATAPESPrefixConstants,
    DCATAPESSerializerConstants as SerializerConstants,
    DcatClassNameEnum,
    ExportCatalogConstants,
)
from ..constants.dcat_ap_es_constants import DCAT, DCT, FOAF, RDF, SKOS_NAMESPACE
from ..decorators import log_debug, log_info
from ..export import export_utils
from ..harvester_config_reader import HarvesterConfigReader
from ..helpers import dge_harvest_organizations_available
from ..processors import DGEDCAPAPESRDFSerializer
from ..rdf_store import RDFStoreQuery
from ..utils import (
    dge_harvest_build_catalog_record_uriref,
    get_extra_value,
)
from .rdf_export_paths import RDFExportPaths
from .rdf_export_scope import RDFExportScope
from .rdf_harvested_catalog_exporter import (
    RDFExportGeneratorException,
    RDFHarvestedCatalogExporter,
)
from .rdf_xml_parser import RDFXmlParser


log = logging.getLogger(__name__)

RDF_FORMAT = 'rdf'


class RDFExportGenerator:
    """Orchestrate DGE catalog and package RDF serialization."""

    def __init__(self, config_filepath: str, is_edp: bool,
                 export_paths: RDFExportPaths = None):
        self._config_reader = self._get_config_reader(config_filepath)
        self._is_edp = bool(is_edp)
        self.all_available_publishers = dge_harvest_organizations_available()
        self.export_paths = export_paths
        self._scope = RDFExportScope()
        self._harvested_catalog_exporter = RDFHarvestedCatalogExporter(
            self._config_reader, self._is_edp, self.all_available_publishers)

    def _get_log_prefix(self, method_name):
        return f'[{self.__class__.__name__}][{method_name}]'

    @log_info
    def dge_harvest_catalog_show_rdf(self, context, data_dict):
        """Build RDF for complete catalog, constrained by export scope."""
        method_log_prefix = self._get_log_prefix(inspect.currentframe().f_code.co_name)
        started_at = datetime.datetime.now()
        toolkit.check_access('dge_harvest_catalog_show', context, data_dict)
        rdf_format = data_dict.get('format')
        export_scope = data_dict.get(
            'export_scope', ExportCatalogConstants.EXPORT_SCOPE_FULL)
        root_catalog, _ = self._serialize_catalog(rdf_format, True)
        parser = RDFXmlParser(
            self.export_paths, root_catalog, self.all_available_publishers)
        federation_sources = self._scope.get_dcatapes_export_sources(export_scope)
        recovery_summaries = self._harvested_catalog_exporter.add_dcat_ap_es_harvested_catalogs(
            parser, federation_sources, export_scope)
        self._add_datasets_and_dataservices_in_internal_subcatalog(
            context, data_dict, rdf_format, parser, export_scope)
        parser_result = parser.write_catalog_rdf()
        parser_result.set_recovery_summaries(recovery_summaries)
        elapsed_ms = int((datetime.datetime.now() - started_at).total_seconds() * 1000)
        log.info(f'{method_log_prefix} Time in serialize {rdf_format} catalog in [{self.export_paths.filepath_final_rdf}] ... {elapsed_ms} milliseconds')
        return parser_result

    @log_debug
    def _add_datasets_and_dataservices_in_internal_subcatalog(
            self, context, data_dict, rdf_format: str,
            rdf_xml_parser: RDFXmlParser, export_scope: str):
        """Serialize internal datasets and Data Services page by page."""
        serialized_internal_catalog = False

        def append_serialized(serialized_rdf):
            nonlocal serialized_internal_catalog
            if not serialized_rdf:
                return
            if not serialized_internal_catalog:
                self._add_internal_subcatalog(rdf_format, rdf_xml_parser)
                serialized_internal_catalog = True
            rdf_xml_parser.append_datasets_and_dataservices(serialized_rdf)

        self._serialize_internal_entity_pages(
            context, data_dict, rdf_format, rdf_xml_parser, export_scope,
            DcatClassNameEnum.DATASERVICE, append_serialized)
        self._serialize_internal_entity_pages(
            context, data_dict, rdf_format, rdf_xml_parser, export_scope,
            DcatClassNameEnum.DATASET, append_serialized)

    def _serialize_internal_entity_pages(
            self, context, data_dict, rdf_format, rdf_xml_parser, export_scope,
            entity_type, append_serialized):
        """Fetch, scope and append pages for one internal entity type."""
        page_data = export_utils.get_first_page_data_dicts(
            context, data_dict, entity_type, True)
        total_entities = page_data.get('total_entities')
        if entity_type == DcatClassNameEnum.DATASET:
            limit = data_dict.get('limit', -1)
            if limit > -1 and limit < total_entities:
                total_entities = limit
        page = 1
        processed = 0
        while page_data:
            packages = self._scope.filter_internal_package_dicts(
                page_data.get('data_dicts'), export_scope)
            if entity_type == DcatClassNameEnum.DATASET:
                self._scope.filter_internal_dataset_dataservice_relations(
                    packages, export_scope)
                serialized_rdf = self._serialize_datasets_or_dataservices(
                    rdf_format, packages, None)
            else:
                serialized_rdf = self._serialize_datasets_or_dataservices(
                    rdf_format, None, packages)
            append_serialized(serialized_rdf)
            returned = len(page_data.get('data_dicts') or [])
            processed += returned
            if page == 1 or page % 10 == 0 or processed >= total_entities:
                log.info(
                    f'{self._get_log_prefix(inspect.currentframe().f_code.co_name)} '
                    f'progress entity_type={entity_type}, page={page}, '
                    f'processed={processed}/{total_entities}'
                )
            if processed >= total_entities:
                break
            page += 1
            page_data = export_utils.get_data_dicts_by_page(
                context, data_dict, entity_type, page,
                total_entities - processed, True)

        log.info(
            f'{self._get_log_prefix(inspect.currentframe().f_code.co_name)} '
            f'completed entity_type={entity_type}, pages={page}, '
            f'processed={processed}/{total_entities}'
        )

    def _add_internal_subcatalog(self, rdf_format: str,
                                 rdf_xml_parser: RDFXmlParser):
        """Initialize internal subcatalog template before first entity."""
        subcatalog, subcatalog_uri = self._serialize_catalog(rdf_format, False)
        rdf_xml_parser.initialize_internal_subcatalog_rdf_template(
            subcatalog, subcatalog_uri)

    def _serialize_datasets_or_dataservices(
            self, rdf_format, dataset_dicts, dataservice_dicts):
        """Serialize one internal page of datasets or Data Services."""
        if rdf_format != RDF_FORMAT or not (dataset_dicts or dataservice_dicts):
            return ''
        catalog_dict, _ = self._get_catalog_config(False)
        theme_mapping = (
            self._get_mapping_between_nti_and_european_themes()
            if self._is_edp else None)
        for package_dict in (dataset_dicts or []) + (dataservice_dicts or []):
            self._get_dataset_or_dataservice_config(
                theme_mapping, package_dict, True)
        try:
            serializer = DGEDCAPAPESRDFSerializer(
                profiles=[HarvesterConstants.HARVESTER_PROFILE])
            return serializer.serialize_catalog_with_dataservices(
                catalog_dict, dataset_dicts, dataservice_dicts,
                _format=RDF_FORMAT, pagination_info=None)
        except Exception as error:
            message = '{} -> Exception {} serializing catalog with datasets or dataservices: {}.'.format(
                self._get_log_prefix(inspect.currentframe().f_code.co_name),
                type(error), error)
            log.error(message, exc_info=True)
            raise RDFExportGeneratorException(message) from error

    def _get_dataset_or_dataservice_config(
            self, theme_mapping, data_dict, is_dataset):
        """Attach serializer context to one internal package dictionary."""
        data_dict = data_dict or {}
        data_dict[SerializerConstants.CONFIG_READER] = self._config_reader
        data_dict[SerializerConstants.EUROPEAN_CATALOG_EXPORT] = self._is_edp
        data_dict[SerializerConstants.AVAILABLE_ORGANIZATIONS] = self.all_available_publishers
        if is_dataset and theme_mapping:
            data_dict[SerializerConstants.MAPPING_NTI_RISP_THEMES_EUROPEAN_THEMES] = theme_mapping

    def _serialize_catalog(self, rdf_format, is_root_catalog):
        """Serialize root or internal catalog metadata."""
        catalog_dict, catalog_uri_ref = self._get_catalog_config(is_root_catalog)
        try:
            serializer = DGEDCAPAPESRDFSerializer(
                profiles=[HarvesterConstants.HARVESTER_PROFILE])
            return serializer.serialize_catalog(
                catalog_dict, None, _format=rdf_format, pagination_info=None), catalog_uri_ref
        except Exception as error:
            message = '{} -> Exception: {} serializing catalog: {}.'.format(
                self._get_log_prefix(inspect.currentframe().f_code.co_name),
                error, catalog_uri_ref)
            log.exception(message, exc_info=True)
            raise RDFExportGeneratorException(message) from error

    def _get_catalog_config(self, is_root_catalog):
        """Build serializer configuration for root or internal catalog."""
        if is_root_catalog:
            property_prefix = ConfigConstants.ROOT_CATALOG_EXPORT_PROPERTIES_PREFIX
            catalog_uri_ref = self._config_reader.get_property(
                ConfigConstants.SECTION_RDF_EXPORT,
                f'{property_prefix}uriref', catalog_uri())
        else:
            property_prefix = ConfigConstants.SUBCATALOG_EXPORT_PROPERTIES_PREFIX
            catalog_uri_ref = self._config_reader.get_property(
                ConfigConstants.SECTION_RDF_EXPORT,
                f'{property_prefix}uriref', 'http://datos.gob.es/subcatalog')
        catalog_dict = {
            SerializerConstants.CONFIG_READER: self._config_reader,
            SerializerConstants.CATALOG_EXPORT_PROPERTIES_PREFIX: property_prefix,
            SerializerConstants.CATALOG_URI_REF: catalog_uri_ref,
            SerializerConstants.EUROPEAN_CATALOG_EXPORT: self._is_edp,
            SerializerConstants.AVAILABLE_ORGANIZATIONS: self.all_available_publishers,
        }
        if self._is_edp:
            catalog_dict[SerializerConstants.EUROPEAN_THEME_TAXONOMY] = (
                self._get_european_theme_taxonomy())
        return catalog_dict, catalog_uri_ref

    def _get_config_reader(self, filepath=None):
        """Return configured harvester configuration reader."""
        return HarvesterConfigReader(filepath or config.get(
            'ckanext.dge_harvest.export.config.filepath', ''))

    def _get_european_theme_taxonomy(self):
        return self._config_reader.get_property(
            ConfigConstants.SECTION_RDF_EXPORT,
            ConfigConstants.PROP_EUROPEAN_THEME_TAXONOMY)

    def _get_mapping_between_nti_and_european_themes(self):
        return self._config_reader.get_section_property_as_a_str_dict(
            ConfigConstants.SECTION_RDF_EXPORT,
            ConfigConstants.PROP_MAPPING_NTI_THEME_EUROPEAN_THEME, {})

    def dge_harvest_package_show_rdf(self, package_dict, rdf_format):
        """Build RDF for one dataset or Data Service."""
        if not rdf_format:
            return None
        package_type = package_dict.get('type')
        if package_type not in (
                CommonPackageConstants.KEY_TYPE_DATASET_VALUE,
                CommonPackageConstants.KEY_TYPE_DATASERVICE_VALUE):
            return None
        serializer = DGEDCAPAPESRDFSerializer()
        rdf_format = serializer._url_to_rdflib_format(rdf_format)
        harvest_source_id = get_extra_value('harvest_source_id', package_dict)
        application_profile = get_extra_value(
            CommonPackageConstants.KEY_EXTRAS_APPLICATION_PROFILE, package_dict)
        ckan_uri = get_extra_value(
            CommonPackageConstants.KEY_EXTRAS_CKAN_URI, package_dict)
        editorial_note = (
            package_dict.get(CommonPackageConstants.KEY_EXTRAS_EDITORIAL_NOTE)
            or get_extra_value(
                CommonPackageConstants.KEY_EXTRAS_EDITORIAL_NOTE, package_dict))
        guid = get_extra_value(CommonPackageConstants.KEY_EXTRAS_GUID, package_dict)
        if (guid and ckan_uri and harvest_source_id and application_profile
                == CommonPackageConstants.KEY_EXTRAS_APPLICATION_PROFILE_DCAT_AP_ES_100_VALUE):
            output = self._package_rdf_from_store(
                package_type, harvest_source_id, ckan_uri, rdf_format,
                editorial_note)
            if output:
                return output
        return self._package_rdf_from_serializer(
            package_type, package_dict, rdf_format)

    def _package_rdf_from_store(
            self, package_type, harvest_source_id, ckan_uri, rdf_format,
            editorial_note=None):
        """Serialize a harvested package graph, with serializer fallback caller."""
        try:
            rdf_store = RDFStoreQuery(
                self._harvested_catalog_exporter.get_graph_uri(harvest_source_id))
            excluded = [DCAT.Catalog, DCAT.CatalogRecord, DCAT.DataService,
                        DCAT.Dataset]
            if package_type == CommonPackageConstants.KEY_TYPE_DATASERVICE_VALUE:
                excluded.append(DCAT.Distribution)
            graph = rdf_store.get_complete_node(ckan_uri, excluded)
            record_graph = rdf_store.get_complete_node(
                dge_harvest_build_catalog_record_uriref(ckan_uri), None)
            if record_graph and len(record_graph) > 0:
                graph += record_graph
            if not graph or len(graph) == 0:
                return None
            self._add_organization_data({
                obj for _, predicate, obj in graph
                if predicate in (DCT.creator, DCT.publisher)
                and str(obj).startswith(DCATAPESPrefixConstants.PUBLISHER_PREFIX)}, graph)
            if not self._is_edp and editorial_note:
                editorial_note_triple = (
                    URIRef(ckan_uri), SKOS_NAMESPACE.editorialNote,
                    Literal(editorial_note))
                graph.add(editorial_note_triple)
            return graph.serialize(format=rdf_format)
        except Exception as error:
            log.error('%s Exception %s serializing package from rdf store: %s',
                      self._get_log_prefix(inspect.currentframe().f_code.co_name),
                      type(error), error, exc_info=True)
            return None

    def _add_organization_data(self, organizations, graph):
        """Add locally known publisher details referenced by graph."""
        for organization in organizations or []:
            minhap = organization.upper().split('/')[-1]
            available = self.all_available_publishers.get(minhap)
            if available and len(available) > 1 and available[1]:
                organization_uri = URIRef(
                    f'{DCATAPESPrefixConstants.PUBLISHER_PREFIX}{minhap}')
                graph.add((organization_uri, RDF.type, FOAF.Agent))
                graph.add((organization_uri, FOAF.name, Literal(
                    available[1], lang=config.get(
                        ConfigConstants.CKAN_PROP_LOCALE_DEFAULT, 'es'))))
                graph.add((organization_uri, DCT.identifier, Literal(minhap)))

    def _package_rdf_from_serializer(
            self, package_type, package_dict, rdf_format):
        """Serialize a local package when its RDF graph is unavailable."""
        try:
            serializer = DGEDCAPAPESRDFSerializer()
            if package_type == CommonPackageConstants.KEY_TYPE_DATASET_VALUE:
                return serializer.serialize_dataset(package_dict, _format=rdf_format)
            return serializer.serialize_dataservice(package_dict, _format=rdf_format)
        except Exception as error:
            log.exception('%s Exception %s serializing package from serializer: %s',
                      self._get_log_prefix(inspect.currentframe().f_code.co_name),
                      type(error), error, exc_info=True)
            return None
