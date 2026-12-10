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
"""Focused regression tests for RDF export scopes."""

import xml.etree.ElementTree as ET

from rdflib import Graph, URIRef
from rdflib.namespace import DCAT
import pytest

from ckanext.dge_scheming.constants import DataEntityClassifier
from ckanext.dge_harvest.constants import (
    CommonPackageConstants,
    DcatClassNameEnum,
    DCATAPESDatasetConstants as DatasetConstants,
    DCATAPESDistributionConstants as DistributionConstants,
    ExportCatalogConstants,
)
from ckanext.dge_harvest.export.rdf_export_scope import RDFExportScope
from ckanext.dge_harvest.export.rdf_export_generator import RDFExportGenerator
from ckanext.dge_harvest.export.rdf_harvested_catalog_exporter import (
    RDFHarvestedCatalogExporter,
)
from ckanext.dge_harvest.export.rdf_xml_parser import (
    RDFXmlParser,
    RDFXmlParserException,
)
from ckanext.dge_harvest.export.rdf_xml_parser_base import (
    RDFXmlParserConstants,
)


def _scope():
    return object.__new__(RDFExportScope)


def test_internal_packages_are_classified_by_export_scope():
    """Internal scope keeps open entities or protected datasets as applicable."""
    packages = [
        {'name': 'open-dataset', 'type': 'dataset'},
        {'name': 'protected-dataset', 'type': 'dataset',
         'editorial_note': DataEntityClassifier.PROTECTED},
        {'name': 'open-dataservice', 'type': 'dataservice'},
        {'name': 'protected-dataservice', 'type': 'dataservice',
         'editorial_note': DataEntityClassifier.PROTECTED},
    ]
    scope = _scope()

    open_packages = scope.filter_internal_package_dicts(
        packages, ExportCatalogConstants.EXPORT_SCOPE_OPEN)
    protected_packages = scope.filter_internal_package_dicts(
        packages, ExportCatalogConstants.EXPORT_SCOPE_PROTECTED)

    assert [package['name'] for package in open_packages] == [
        'open-dataset', 'open-dataservice']
    assert [package['name'] for package in protected_packages] == [
        'protected-dataset']


def test_internal_relations_keep_only_exported_dataservices():
    """Internal datasets do not retain references to excluded dataservices."""
    allowed_uri = 'https://datos.example/catalogo/open-service'
    excluded_uri = 'https://datos.example/catalogo/protected-service'
    datasets = [{
        DatasetConstants.KEY_DATASET_SERVED_BY_DATASERVICE:
            [allowed_uri, excluded_uri],
        CommonPackageConstants.KEY_RESOURCES: [{
            DistributionConstants.KEY_DISTRIBUTION_ACCESS_SERVICE:
                [allowed_uri, excluded_uri],
        }],
    }]
    scope = _scope()
    scope._get_internal_exported_package_uris = (
        lambda _uris, _type, _scope: {allowed_uri})

    scope.filter_internal_dataset_dataservice_relations(
        datasets, ExportCatalogConstants.EXPORT_SCOPE_OPEN)

    assert datasets[0][DatasetConstants.KEY_DATASET_SERVED_BY_DATASERVICE] == [
        allowed_uri]
    assert datasets[0][CommonPackageConstants.KEY_RESOURCES][0][
        DistributionConstants.KEY_DISTRIBUTION_ACCESS_SERVICE] == [allowed_uri]


def test_open_federated_dataservice_removes_excluded_dataset_links():
    """Open federation removes servesDataset triples to protected datasets."""
    dataservice_uri = URIRef('https://source.example/service')
    allowed_uri = URIRef('https://source.example/open-dataset')
    excluded_uri = URIRef('https://source.example/protected-dataset')
    graph = Graph()
    graph.add((dataservice_uri, DCAT.servesDataset, allowed_uri))
    graph.add((dataservice_uri, DCAT.servesDataset, excluded_uri))
    scope = _scope()
    scope.get_harvested_entity_uris_for_export_scope = (
        lambda _source, _uris, _type, _scope: {str(allowed_uri)})

    scope.remove_harvested_entity_references_outside_export_scope(
        graph, 'harvest-source-id', DCAT.servesDataset,
        DcatClassNameEnum.DATASET, ExportCatalogConstants.EXPORT_SCOPE_OPEN)

    assert (dataservice_uri, DCAT.servesDataset, allowed_uri) in graph
    assert (dataservice_uri, DCAT.servesDataset, excluded_uri) not in graph


def test_full_scope_keeps_current_internal_package_selection():
    """Full export preserves the unfiltered package page."""
    packages = [{'name': 'open'}, {'name': 'protected'}]

    assert _scope().filter_internal_package_dicts(
        packages, ExportCatalogConstants.EXPORT_SCOPE_FULL) is packages


def test_dcatapes_open_scope_excludes_protected_dataset():
    """Open scope excludes protected DCAT-AP-ES datasets."""
    assert _scope()._is_package_in_export_scope(
        'dataset', None, ExportCatalogConstants.EXPORT_SCOPE_OPEN)
    assert not _scope()._is_package_in_export_scope(
        'dataset', DataEntityClassifier.PROTECTED,
        ExportCatalogConstants.EXPORT_SCOPE_OPEN)


def test_empty_internal_page_does_not_create_serialized_rdf():
    """An export scope without internal entities creates no subcatalog data."""
    assert object.__new__(RDFExportGenerator)._serialize_datasets_or_dataservices(
        'rdf', [], []) == ''


def test_recovery_catalog_publisher_uses_source_owner_organization():
    """Recovery catalog publisher is built from the source owner organization."""
    exporter = object.__new__(RDFHarvestedCatalogExporter)
    exporter._available_organizations = {
        'E05012301': ['organization-id', 'Organismo'],
    }

    assert exporter._get_source_publisher_uri('organization-id') == (
        'http://datos.gob.es/recurso/sector-publico/org/Organismo/E05012301')


def test_recovery_catalog_context_skips_missing_rdf_store():
    """Recovery catalog does not query Virtuoso when no graph exists."""
    exporter = object.__new__(RDFHarvestedCatalogExporter)
    exporter._is_edp = True

    context = exporter._get_export_context(None, object())

    assert context['catalogs_with_european_theme_taxonomy'] == []
    assert context['datasets_and_dataservices_with_european_themes'] == []


def test_source_without_scoped_entities_skips_catalog_export():
    """A source without scoped entities does not query or export its catalog."""
    exporter = object.__new__(RDFHarvestedCatalogExporter)
    exporter._scope = object.__new__(RDFExportScope)
    exporter._scope.iter_dcatapes_export_entities = (
        lambda _source, _scope, _batch: iter(()))
    exporter._get_batch_size = lambda: 1
    exporter.get_graph_uri = lambda _source: 'https://source.example/graph'
    rdf_store = type('RDFStore', (), {
        'get_root_catalog_uri': lambda self: (_ for _ in ()).throw(
            AssertionError('RDF store must not be queried')),
    })()
    source = type('Source', (), {'id': 'source-id'})()

    assert exporter._export_harvested_catalog(
        source, rdf_store, object(), ExportCatalogConstants.EXPORT_SCOPE_PROTECTED
    ) == set()


def test_federated_reconciliation_rejects_missing_entities():
    """A CKAN-authorized federated entity must reach the parser output."""
    parser = object.__new__(RDFXmlParser)
    parser._expected_federated_entities = {
        ('source', 'Dataset', 'https://source.example/dataset')}
    parser._exported_federated_entities = []

    with pytest.raises(RDFXmlParserException, match='missing=1'):
        parser.validate_federated_entities()


def test_retain_subcatalogs_prunes_empty_catalogs_and_relations(tmp_path):
    """Catalog staging keeps only retained branches without RDF graphs in memory."""
    root_uri = 'https://source.example/root'
    kept_uri = 'https://source.example/kept'
    removed_uri = 'https://source.example/removed'
    parser = object.__new__(RDFXmlParser)
    parser._filepath_subcatalogs = str(tmp_path / 'subcatalogs.xml')
    parser._subcatalogs_size = 3
    catalogs = []
    for uri in (root_uri, kept_uri, removed_uri):
        catalog = ET.Element(
            RDFXmlParserConstants.CATALOG_TAG,
            {RDFXmlParserConstants.RDF_ABOUT_ATTRIB_KEY: uri})
        catalogs.append(catalog)
    for child_uri in (kept_uri, removed_uri):
        ET.SubElement(catalogs[0], RDFXmlParserConstants.DCT_HAS_PART_ATTRIB_KEY,
                      {RDFXmlParserConstants.RDF_RESOURCE_ATTRIB_KEY: child_uri})
    ET.indent(catalogs[0])
    with open(parser._filepath_subcatalogs, 'w') as catalog_file:
        catalog_file.write('<Root>\n<TEMPLATE />\n')
        for catalog in catalogs:
            catalog_file.write(ET.tostring(catalog, encoding='unicode') + '\n')

    parser.retain_subcatalogs({root_uri, kept_uri})

    with open(parser._filepath_subcatalogs) as catalog_file:
        serialized_catalogs = catalog_file.read()
    assert removed_uri not in serialized_catalogs
    assert kept_uri in serialized_catalogs
    assert parser._subcatalogs_size == 2
    ET.fromstring(serialized_catalogs + '</Root>')
