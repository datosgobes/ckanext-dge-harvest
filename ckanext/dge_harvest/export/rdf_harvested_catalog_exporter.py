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
"""Stream scoped federated RDF graphs into a catalog export."""

import inspect
import logging
from itertools import chain

from rdflib import Graph, Literal, URIRef
from rdflib.namespace import Namespace

import ckan.model as model
from ckan.plugins.toolkit import config
from ckanext.harvest.model import HarvestJob

from ..constants import (
    CommonPackageConstants,
    DCATAPESConfigConstants as ConfigConstants,
    DCATAPESHarvesterConstants as HarvesterConstants,
    DCATAPESPrefixConstants,
    DcatClassNameEnum,
    DCATAPESSerializerConstants as SerializerConstants,
    ExportCatalogConstants,
)
from ..constants.dcat_ap_es_constants import DCAT, DCT, RDF, SKOS_NAMESPACE
from ..rdf_store import RDFStoreQuery
from ..processors import DGEDCAPAPESRDFSerializer
from ..utils import (
    dge_harvest_build_catalog_record_uriref,
    generate_graph_uri_and_catalog_uri_from_source_id,
)
from .rdf_export_scope import RDFExportScope
from .rdf_xml_parser import RDFXmlParser


log = logging.getLogger(__name__)

SERIALIZED_FORMAT = 'xml'


class RDFExportGeneratorException(Exception):
    """Raised when a federated catalog RDF export cannot be completed."""


class RDFHarvestedCatalogExporter:
    """Export federated catalogs stored in RDF graph storage."""

    RECOVERY_SAMPLE_SIZE = 20

    def __init__(self, config_reader, is_edp, available_organizations=None):
        self._config_reader = config_reader
        self._is_edp = is_edp
        self._available_organizations = available_organizations or {}
        self._scope = RDFExportScope()
        self._recovery_summaries = []
        self._current_recovery = None

    def _get_log_prefix(self, method_name):
        return f'[{self.__class__.__name__}][{method_name}]'

    def add_dcat_ap_es_harvested_catalogs(
            self, rdf_xml_parser: RDFXmlParser, federation_sources,
            export_scope):
        """Append scoped dcat-ap-es harvested catalogs to XML parser."""
        method_log_prefix = self._get_log_prefix(inspect.currentframe().f_code.co_name)
        rdf_store = None
        try:
            retained_catalogs = set()
            self._recovery_summaries = []
            for source in federation_sources:
                retained_catalogs.update(self._export_harvested_catalog(
                    source, rdf_store, rdf_xml_parser, export_scope))
                recovery_summary = self._finish_recovery_tracking()
                if recovery_summary:
                    self._recovery_summaries.append(recovery_summary)
            rdf_xml_parser.retain_subcatalogs(retained_catalogs)
            return self._recovery_summaries
        except Exception as error:
            message = f'{method_log_prefix} -> {error} Adding dcatapes havervested catalogs.'
            log.error(message, exc_info=True)
            raise RDFExportGeneratorException(message) from error

    def _export_harvested_catalog(
            self, source, rdf_store, rdf_xml_parser, export_scope):
        """Export one federation source without retaining its whole inventory."""
        source_id = source.id
        method_log_prefix = self._get_log_prefix(inspect.currentframe().f_code.co_name)
        graph_uri = self.get_graph_uri(source_id)
        self._start_recovery_tracking(source_id, graph_uri)
        log.info(f'{method_log_prefix} Exporting harvested source with id {source_id} from graph {graph_uri}')
        entity_batches = self._scope.iter_dcatapes_export_entities(
            source_id, export_scope, self._get_batch_size())
        first_batch = next(entity_batches, None)
        if first_batch is None:
            log.info(
                '%s Skipping source %s: no entities in export scope',
                method_log_prefix, source_id)
            return set()
        if rdf_store:
            rdf_store.update_graph_uri(graph_uri)
        else:
            rdf_store = RDFStoreQuery(graph_uri)
        entity_batches = chain((first_batch,), entity_batches)
        root_catalog_uri = rdf_store.get_root_catalog_uri()
        if not root_catalog_uri:
            return self._export_recovery_catalog(
                source, entity_batches, rdf_xml_parser)
        self._current_recovery['recovery_catalog_uri'] = root_catalog_uri
        context = self._get_export_context(rdf_store, rdf_xml_parser)
        retained_catalogs = self._export_catalog_nodes(
            rdf_store, rdf_xml_parser, root_catalog_uri, graph_uri,
            method_log_prefix, context, source_id, export_scope)
        for expected in entity_batches:
            self._record_expected_entities(expected)
            rdf_xml_parser.register_expected_federated_entities(
                source_id, expected)
            self._set_editorial_notes(context, expected)
            recovered = self._export_expected_entities(
                rdf_store, expected, root_catalog_uri, rdf_xml_parser, context,
                source_id, export_scope)
            if len(recovered) != len(expected):
                self._export_missing_entities(
                    expected, recovered, root_catalog_uri, rdf_xml_parser,
                    context, source_id)
            rdf_xml_parser.validate_federated_entities()
        return retained_catalogs

    def _export_expected_entities(self, rdf_store, expected, root_catalog_uri,
                                  rdf_xml_parser, context, source_id,
                                  export_scope):
        """Append original RDF only for the CKAN-authorized entity inventory."""
        recovered = set()
        for dcat_class_name in (DcatClassNameEnum.DATASET,
                                DcatClassNameEnum.DATASERVICE):
            entity_uris = [uri for (kind, uri) in expected
                           if kind == dcat_class_name]
            for start in range(0, len(entity_uris), self._get_batch_size()):
                available = rdf_store.get_available_entity_uris(
                    dcat_class_name,
                    entity_uris[start:start + self._get_batch_size()])
                for entity_uri in available:
                    graph = self._get_entity_graph(
                        rdf_store, entity_uri, dcat_class_name)
                    if not self._has_content(graph):
                        continue
                    self._remove_excluded_references(
                        graph, source_id, DCAT.accessService,
                        DcatClassNameEnum.DATASERVICE, export_scope)
                    if dcat_class_name == DcatClassNameEnum.DATASERVICE:
                        self._remove_excluded_references(
                            graph, source_id, DCAT.servesDataset,
                            DcatClassNameEnum.DATASET, export_scope)
                    self._append_graph(graph, rdf_xml_parser,
                                       root_catalog_uri, context, source_id)
                    recovered.add((dcat_class_name, entity_uri))
        self._record_virtuoso_entities(recovered)
        return recovered

    def _start_recovery_tracking(self, source_id, graph_uri):
        """Start bounded fallback diagnostics for one federation source."""
        self._current_recovery = {
            'source_id': source_id,
            'graph_uri': graph_uri,
            'recovery_catalog_uri': None,
            'catalog_recovered': False,
            'entities': {},
            'samples': [],
        }

    def _entity_recovery_counts(self, dcat_class_name):
        """Return the per-type counters of the current source diagnostics."""
        if not self._current_recovery:
            return None
        return self._current_recovery['entities'].setdefault(
            dcat_class_name.value,
            {'expected': 0, 'virtuoso': 0, 'recovered': 0,
             'exported': 0, 'missing': 0, 'duplicates': 0})

    def _record_expected_entities(self, expected):
        """Count the scoped entities expected for the current source."""
        for dcat_class_name, _ in expected:
            counts = self._entity_recovery_counts(dcat_class_name)
            if counts:
                counts['expected'] += 1

    def _record_virtuoso_entities(self, recovered):
        """Count entities actually serialized from the RDF graph."""
        for dcat_class_name, _ in recovered:
            counts = self._entity_recovery_counts(dcat_class_name)
            if counts:
                counts['virtuoso'] += 1
                counts['exported'] += 1

    def _record_catalog_recovery(self, source_name, recovery_catalog_uri):
        """Record the catalog rebuilt from HarvestSource and CKAN metadata."""
        if not self._current_recovery:
            return
        recovery = self._current_recovery
        recovery['recovery_catalog_uri'] = recovery_catalog_uri
        recovery['catalog_recovered'] = True
        self._record_recovery_sample({
            'source_id': recovery['source_id'],
            'graph_uri': recovery['graph_uri'],
            'recovery_catalog_uri': recovery_catalog_uri,
            'package_id': recovery['source_id'],
            'name': source_name,
            'type': DcatClassNameEnum.CATALOG.value,
            'entity_uri': recovery_catalog_uri,
            'reason': 'missing_root_catalog_in_virtuoso',
            'action': 'rebuild_source_catalog_from_ckan',
        })

    def _record_ckan_entity_recovery(self, dcat_class_name, entity_uri,
                                     package_id, package_name):
        """Record one bounded CKAN fallback sample and its exact counters."""
        if not self._current_recovery:
            return
        recovery = self._current_recovery
        counts = self._entity_recovery_counts(dcat_class_name)
        counts['recovered'] += 1
        counts['exported'] += 1
        self._record_recovery_sample({
            'source_id': recovery['source_id'],
            'graph_uri': recovery['graph_uri'],
            'recovery_catalog_uri': recovery['recovery_catalog_uri'],
            'package_id': package_id,
            'name': package_name,
            'type': dcat_class_name.value,
            'entity_uri': entity_uri,
            'reason': 'missing_or_empty_entity_in_virtuoso',
            'action': 'serialize_entity_from_ckan',
        })

    def _record_recovery_sample(self, sample):
        """Keep only a bounded diagnostic sample per source."""
        samples = self._current_recovery['samples']
        if len(samples) < self.RECOVERY_SAMPLE_SIZE:
            samples.append(sample)

    def _finish_recovery_tracking(self):
        """Return and log the current source fallback summary when needed."""
        recovery = self._current_recovery
        self._current_recovery = None
        if not recovery:
            return None
        for counts in recovery['entities'].values():
            counts['missing'] = max(counts['expected'] - counts['exported'], 0)
        if not recovery['catalog_recovered'] and not recovery['samples']:
            return None
        log.warning(
            'CKAN recovery source_id=%s graph_uri=%s recovery_catalog_uri=%s '
            'catalog_recovered=%s entities=%s samples=%s',
            recovery['source_id'], recovery['graph_uri'],
            recovery['recovery_catalog_uri'], recovery['catalog_recovered'],
            recovery['entities'], recovery['samples'])
        return recovery

    def _export_missing_entities(self, expected, recovered, catalog_uri_ref,
                                 rdf_xml_parser, context, source_id):
        """Serialize CKAN entities missing from the harvested graph."""
        catalog_ref = URIRef(catalog_uri_ref)
        missing = [item for item in expected.items() if item[0] not in recovered]
        if not missing:
            return
        packages = model.Session.query(model.Package).filter(
            model.Package.id.in_([value[0] for _, value in missing])).all()
        packages_by_id = {package.id: package for package in packages}
        graph = Graph()
        recovered_entities = []
        for (dcat_class_name, entity_uri), (package_id, _) in missing:
            package = packages_by_id.get(package_id)
            if not package:
                continue
            package_dict = self._package_as_export_dict(package)
            package_dict.update(name='', uri=entity_uri)
            package_dict[SerializerConstants.CONFIG_READER] = self._config_reader
            package_dict[SerializerConstants.EUROPEAN_CATALOG_EXPORT] = self._is_edp
            serializer = DGEDCAPAPESRDFSerializer(
                profiles=[HarvesterConstants.HARVESTER_PROFILE])
            entity_ref = (serializer.graph_from_dataset(package_dict)
                          if dcat_class_name == DcatClassNameEnum.DATASET
                          else serializer.graph_from_dataservice(package_dict))
            graph += serializer.g
            graph.add((catalog_ref,
                       DCAT.dataset if dcat_class_name == DcatClassNameEnum.DATASET
                       else DCAT.service, entity_ref))
            recovered_entities.append(
                (dcat_class_name, entity_uri, package_id, package.name))
        if self._has_content(graph):
            self._append_graph(
                graph, rdf_xml_parser, catalog_uri_ref, context, source_id)
            for entity in recovered_entities:
                self._record_ckan_entity_recovery(*entity)

    @staticmethod
    def _package_as_export_dict(package):
        """Adapt the model representation to the serializer extras format."""
        package_dict = package.as_dict()
        extras = package_dict.get('extras', {})
        if isinstance(extras, dict):
            package_dict['extras'] = [
                {'key': key, 'value': value} for key, value in extras.items()]
        return package_dict

    def _export_recovery_catalog(self, source, entity_batches, rdf_xml_parser):
        """Build an in-memory source catalog when its original graph is unusable."""
        source_package = model.Session.query(
            model.Package.name, model.Package.owner_org).filter(
                model.Package.id == source.id).first()
        source_name = source_package.name if source_package else source.id
        title = source.title or source_name
        description = source.description or title
        publisher = self._get_source_publisher_uri(
            source_package.owner_org if source_package else None)
        recovery_uri = source_name
        self._record_catalog_recovery(source_name, recovery_uri)
        catalog_dict = {
            SerializerConstants.CONFIG_READER: self._config_reader,
            SerializerConstants.CATALOG_URI_REF: recovery_uri,
            SerializerConstants.CATALOG_EXPORT_PROPERTIES_PREFIX:
                ConfigConstants.SUBCATALOG_EXPORT_PROPERTIES_PREFIX,
            'title': title,
            'title_es': title,
            'description': description,
            'description_es': description,
        }
        serializer = DGEDCAPAPESRDFSerializer(
            profiles=[HarvesterConstants.HARVESTER_PROFILE])
        catalog_ref = serializer.graph_from_catalog(catalog_dict)
        serializer.g.add((catalog_ref, DCT.identifier, Literal(source.id)))
        serializer.g.remove((catalog_ref, DCT.publisher, None))
        serializer.g.remove((catalog_ref, DCT.issued, None))
        if publisher:
            serializer.g.add((catalog_ref, DCT.publisher, URIRef(publisher)))
        if source.created:
            serializer.g.add((catalog_ref, DCT.issued, Literal(source.created)))
        context = self._get_export_context(None, rdf_xml_parser)
        for expected in entity_batches:
            self._record_expected_entities(expected)
            rdf_xml_parser.register_expected_federated_entities(
                source.id, expected)
            self._set_editorial_notes(context, expected)
            self._export_missing_entities(
                expected, set(), recovery_uri, rdf_xml_parser, context,
                source.id)
            rdf_xml_parser.validate_federated_entities()
        self._append_graph(
            serializer.g, rdf_xml_parser, recovery_uri, context, source.id)
        return {recovery_uri}

    def _get_source_publisher_uri(self, owner_org):
        """Return the DCAT-AP-ES publisher URI for a source organization."""
        for dir3, organization in self._available_organizations.items():
            if organization[0] == owner_org:
                return '{}{}'.format(
                    DCATAPESPrefixConstants.PUBLISHER_PREFIX, dir3.upper())
        return None

    def _get_export_context(self, rdf_store, rdf_xml_parser):
        """Build shared state for one harvested source export."""
        context = {
            'rdf_xml_parser': rdf_xml_parser,
            'catalogs_with_european_theme_taxonomy': [],
            'datasets_and_dataservices_with_european_themes': [],
            'datasets_european_themes_dict': {},
            'editorial_notes': {},
        }
        if self._is_edp and rdf_store:
            context['catalogs_with_european_theme_taxonomy'] = (
                rdf_store.get_catalogs_with_europan_theme_taxonomy())
            context['datasets_and_dataservices_with_european_themes'] = (
                rdf_store.get_entities_with_europan_themes())
        return context

    @staticmethod
    def _set_editorial_notes(context, expected):
        """Keep only the current CKAN entity batch editorial classifiers."""
        context['editorial_notes'] = {
            uri: editorial_note
            for (_, uri), (_, editorial_note) in expected.items()
            if editorial_note}

    def _export_catalog_nodes(
            self, rdf_store, rdf_xml_parser, root_catalog_uri, graph_uri,
            method_log_prefix, context, source_id, export_scope):
        """Stream catalog nodes and retain only branches with scoped entities."""
        retained_catalogs = {root_catalog_uri}
        parents_by_catalog = {}
        for catalog_uri in rdf_store.get_catalogs_uris_sorted_by_depth_level() or []:
            catalog_ref = URIRef(catalog_uri)
            graph = rdf_store.get_complete_node(catalog_uri, [
                DCAT.Catalog, DCAT.CatalogRecord, DCAT.DataService,
                DCAT.Dataset, DCAT.Distribution])
            self._remove_excluded_references(
                graph, source_id, DCAT.dataset, DcatClassNameEnum.DATASET,
                export_scope, True)
            self._remove_excluded_references(
                graph, source_id, DCAT.service, DcatClassNameEnum.DATASERVICE,
                export_scope, True)
            for child_uri in graph.objects(catalog_ref, DCT.hasPart):
                parents_by_catalog.setdefault(str(child_uri), set()).add(catalog_uri)
            for parent_uri in graph.objects(catalog_ref, DCT.isPartOf):
                parents_by_catalog.setdefault(catalog_uri, set()).add(str(parent_uri))
            if (any(graph.objects(catalog_ref, DCAT.dataset))
                    or any(graph.objects(catalog_ref, DCAT.service))):
                retained_catalogs.add(catalog_uri)
            self._append_graph(
                graph, rdf_xml_parser, root_catalog_uri, context, source_id)

        pending = list(retained_catalogs)
        while pending:
            catalog_uri = pending.pop()
            for parent_uri in parents_by_catalog.get(catalog_uri, ()):
                if parent_uri not in retained_catalogs:
                    retained_catalogs.add(parent_uri)
                    pending.append(parent_uri)
        log.info(
            f'{method_log_prefix} Finished catalogs export for graph {graph_uri}. '
            f'retained_catalogs={len(retained_catalogs)}')
        return retained_catalogs

    def _remove_excluded_references(
            self, graph, source_id, predicate, dcat_class_name, export_scope,
            remove_catalog_records=False):
        """Delegate scoped RDF relation pruning to the common scope selector."""
        self._scope.remove_harvested_entity_references_outside_export_scope(
            graph, source_id, predicate, dcat_class_name, export_scope,
            remove_catalog_records)

    def _get_batch_size(self):
        """Return the configured RDF-store read batch size."""
        return int(config.get(
            'ckanext.dcat.datasets_per_page', ConfigConstants.DATASETS_PER_PAGE))

    @staticmethod
    def _has_content(graph):
        return bool(graph and len(graph) > 0)

    def _get_entity_graph(self, rdf_store, entity_uri, dcat_class_name):
        """Return entity graph plus its catalog record, when present."""
        excluded = [DCAT.Catalog, DCAT.CatalogRecord, DCAT.DataService, DCAT.Dataset]
        if dcat_class_name == DcatClassNameEnum.DATASERVICE:
            excluded.append(DCAT.Distribution)
        graph = rdf_store.get_complete_node(entity_uri, excluded)
        record_graph = rdf_store.get_complete_node(
            dge_harvest_build_catalog_record_uriref(entity_uri), None)
        if self._has_content(record_graph):
            graph += record_graph
        return graph

    def _append_graph(self, graph, rdf_xml_parser, root_catalog_uri, context,
                      source_id=None):
        """Prepare one graph block and append it to XML parser."""
        self._prepare_graph(graph, context)
        rdf_xml_parser.append_subcatalog(
            graph.serialize(format=SERIALIZED_FORMAT).encode('utf-8'),
            root_catalog_uri, source_id)

    def _prepare_graph(self, graph: Graph, context):
        """Normalize namespaces and enrich graph before serialization."""
        rdf_xml_parser = context['rdf_xml_parser']
        self._update_namespaces(graph, rdf_xml_parser)
        for organization in {
                organization for predicate in (DCT.creator, DCT.publisher)
                for organization in graph.objects(None, predicate)
                if isinstance(organization, URIRef)}:
            rdf_xml_parser.check_if_is_an_available_organization(str(organization))
        if self._is_edp:
            self._add_european_themes(graph, context)
        else:
            self._add_editorial_notes(graph, context)

    def _add_european_themes(self, graph, context):
        """Add configured European taxonomy and themes missing from graph."""
        catalog_uris = context['catalogs_with_european_theme_taxonomy']
        taxonomy = self._config_reader.get_property(
            ConfigConstants.SECTION_RDF_EXPORT,
            ConfigConstants.PROP_EUROPEAN_THEME_TAXONOMY)
        missing_taxonomies = [
            subject for subject, predicate, _ in graph
            if predicate == DCAT.themeTaxonomy and str(subject) not in catalog_uris
        ]
        for subject in missing_taxonomies:
            graph.add((subject, DCAT.themeTaxonomy, URIRef(taxonomy)))
        mapping = self._config_reader.get_section_property_as_a_str_dict(
            ConfigConstants.SECTION_RDF_EXPORT,
            ConfigConstants.PROP_MAPPING_NTI_THEME_EUROPEAN_THEME, {})
        entity_uris = context['datasets_and_dataservices_with_european_themes']
        themes_by_entity = context['datasets_european_themes_dict']
        missing_themes = [
            (subject, theme) for subject, predicate, theme in graph
            if predicate == DCAT.theme and str(subject) not in entity_uris
        ]
        for subject, theme in missing_themes:
            european_theme = mapping.get(str(theme))
            if european_theme and european_theme not in themes_by_entity.get(subject, []):
                graph.add((subject, DCAT.theme, URIRef(european_theme)))
                themes_by_entity.setdefault(subject, set()).add(european_theme)

    @staticmethod
    def _add_editorial_notes(graph: Graph, context):
        """Add CKAN stored editorial classifier to harvested entity graphs."""
        for entity_uri in {
                subject for entity_type in (DCAT.Dataset, DCAT.DataService)
                for subject in graph.subjects(RDF.type, entity_type)}:
            editorial_note = context['editorial_notes'].get(str(entity_uri))
            if editorial_note:
                graph.add((entity_uri, SKOS_NAMESPACE.editorialNote,
                           Literal(editorial_note)))

    @staticmethod
    def _update_namespaces(graph, rdf_xml_parser):
        namespaces_to_bind = {}
        namespaces = []

        def register_namespace(term):
            if not isinstance(term, URIRef):
                return
            namespace_uri, _ = rdf_xml_parser.parse_namespace_and_element(str(term))
            if namespace_uri not in namespaces:
                namespaces.append(namespace_uri)
                prefix, _ = rdf_xml_parser.add_namespace(None, namespace_uri)
                namespaces_to_bind[prefix] = Namespace(namespace_uri)

        for prefix, namespace_uri in graph.namespaces():
            added_prefix, _ = rdf_xml_parser.add_namespace(prefix, namespace_uri)
            namespaces.append(namespace_uri)
            if prefix != added_prefix:
                namespaces_to_bind[added_prefix] = Namespace(namespace_uri)
        for _, predicate, obj in graph:
            register_namespace(predicate)
            if predicate == RDF.type:
                register_namespace(obj)
        for prefix, namespace_uri in namespaces_to_bind.items():
            graph.bind(prefix, namespace_uri)

    @staticmethod
    def get_graph_uri(harvest_source_id):
        """Return active or previous graph URI while a gather job runs."""
        graph_uri, _ = generate_graph_uri_and_catalog_uri_from_source_id(
            harvest_source_id)
        if graph_uri:
            job = model.Session.query(HarvestJob).filter(
                HarvestJob.source_id == harvest_source_id,
                HarvestJob.status == 'Running').first()
            if job and job.gather_started and not job.gather_finished:
                return '{}{}'.format(
                    graph_uri,
                    HarvesterConstants.SUFFIX_GRAPH_NAME_OF_PREVIOUS_HARVEST)
        return graph_uri
