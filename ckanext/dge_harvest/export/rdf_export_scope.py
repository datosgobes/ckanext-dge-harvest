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
"""Scope selection and RDF relation filtering for catalog exports."""

from typing import List

from rdflib import Graph, URIRef
from sqlalchemy import or_
from sqlalchemy.orm import aliased

import ckan.model as model
from ckan.plugins.toolkit import config
from ckanext.dcat.utils import catalog_uri
from ckanext.dge_scheming.constants import DataEntityClassifier
from ckanext.harvest.model import HarvestObject, HarvestObjectExtra, HarvestSource

from ..constants import (
    CommonPackageConstants,
    DCATAPESConfigConstants as ConfigConstants,
    DCATAPESDatasetConstants as DatasetConstants,
    DCATAPESDistributionConstants as DistributionConstants,
    DCATAPESHarvesterConstants as HarvesterConstants,
    DcatClassNameEnum,
    ExportCatalogConstants,
    HarvestObjectExtraKeyConstants,
)
from ..constants.dcat_ap_es_constants import DCAT
from ..utils import (
    dge_harvest_build_catalog_record_uriref,
    dge_harvest_dataset_uri,
    dge_harvest_dataservice_uri,
    get_extra_value,
)


class RDFExportScope:
    """Select exportable CKAN entities and prune excluded RDF links."""

    def filter_internal_package_dicts(self, package_dicts, export_scope):
        """Keep current internal page packages selected for export scope."""
        package_dicts = package_dicts or []
        if export_scope == ExportCatalogConstants.EXPORT_SCOPE_FULL:
            return package_dicts

        filtered_packages = []
        for package in package_dicts:
            editorial_note = (
                package.get(CommonPackageConstants.KEY_EXTRAS_EDITORIAL_NOTE)
                or get_extra_value(
                    CommonPackageConstants.KEY_EXTRAS_EDITORIAL_NOTE, package)
            )
            if export_scope == ExportCatalogConstants.EXPORT_SCOPE_PROTECTED:
                if (
                    editorial_note == DataEntityClassifier.PROTECTED
                    and package.get('type')
                    != CommonPackageConstants.KEY_TYPE_DATASERVICE_VALUE
                ):
                    filtered_packages.append(package)
            elif editorial_note != DataEntityClassifier.PROTECTED:
                filtered_packages.append(package)
        return filtered_packages

    def get_dcatapes_export_sources(
            self, export_scope=ExportCatalogConstants.EXPORT_SCOPE_FULL,
            active_entities_only=True):
        """Return sources having current DCAT-AP-ES entities in export scope.

        Cleanup includes inactive packages too, so stale graphs remain reachable.
        """
        application_profile_extra = aliased(model.PackageExtra)
        sources = model.Session.query(HarvestSource).join(
            HarvestObject,
            (HarvestObject.harvest_source_id == HarvestSource.id)
            & (HarvestObject.current == True),
        ).join(
            model.Package, HarvestObject.package_id == model.Package.id,
        ).join(
            application_profile_extra,
            (application_profile_extra.package_id == model.Package.id)
            & (application_profile_extra.key
               == CommonPackageConstants.KEY_EXTRAS_APPLICATION_PROFILE),
        ).filter(
            application_profile_extra.value
            == CommonPackageConstants.KEY_EXTRAS_APPLICATION_PROFILE_DCAT_AP_ES_100_VALUE,
        )
        if active_entities_only:
            sources = sources.filter(
                model.Package.state == 'active',
                model.Package.type.in_([
                CommonPackageConstants.KEY_TYPE_DATASET_VALUE,
                CommonPackageConstants.KEY_TYPE_DATASERVICE_VALUE,
                ]),
            )
            if export_scope != ExportCatalogConstants.EXPORT_SCOPE_FULL:
                editorial_note_extra = aliased(model.PackageExtra)
                sources = sources.outerjoin(
                    editorial_note_extra,
                    (editorial_note_extra.package_id == model.Package.id)
                    & (editorial_note_extra.key
                       == CommonPackageConstants.KEY_EXTRAS_EDITORIAL_NOTE),
                )
                if export_scope == ExportCatalogConstants.EXPORT_SCOPE_PROTECTED:
                    sources = sources.filter(
                        model.Package.type
                        == CommonPackageConstants.KEY_TYPE_DATASET_VALUE,
                        editorial_note_extra.value == DataEntityClassifier.PROTECTED)
                else:
                    sources = sources.filter(or_(
                        editorial_note_extra.value == None,
                        editorial_note_extra.value
                        != DataEntityClassifier.PROTECTED,
                    ))
        return sources.distinct()

    def iter_dcatapes_export_entities(
            self, source_id, export_scope, batch_size):
        """Yield one source's scoped DCAT-AP-ES entities in bounded batches.

        The URI is the Virtuoso lookup key. Package models stay unloaded until
        a missing RDF entity needs CKAN fallback serialization.
        """
        ckan_uri_extra = aliased(model.PackageExtra)
        application_profile_extra = aliased(model.PackageExtra)
        editorial_note_extra = aliased(model.PackageExtra)
        rows = model.Session.query(
            model.Package.id, model.Package.type, ckan_uri_extra.value,
            editorial_note_extra.value,
        ).join(
            HarvestObject,
            (HarvestObject.package_id == model.Package.id)
            & (HarvestObject.current == True),
        ).join(
            ckan_uri_extra,
            (ckan_uri_extra.package_id == model.Package.id)
            & (ckan_uri_extra.key
               == CommonPackageConstants.KEY_EXTRAS_CKAN_URI),
        ).join(
            application_profile_extra,
            (application_profile_extra.package_id == model.Package.id)
            & (application_profile_extra.key
               == CommonPackageConstants.KEY_EXTRAS_APPLICATION_PROFILE),
        ).outerjoin(
            editorial_note_extra,
            (editorial_note_extra.package_id == model.Package.id)
            & (editorial_note_extra.key
               == CommonPackageConstants.KEY_EXTRAS_EDITORIAL_NOTE),
        ).filter(
            HarvestObject.harvest_source_id == source_id,
            application_profile_extra.value
            == CommonPackageConstants.KEY_EXTRAS_APPLICATION_PROFILE_DCAT_AP_ES_100_VALUE,
            model.Package.state == 'active',
            model.Package.type.in_([
                CommonPackageConstants.KEY_TYPE_DATASET_VALUE,
                CommonPackageConstants.KEY_TYPE_DATASERVICE_VALUE,
            ]),
        )
        if export_scope == ExportCatalogConstants.EXPORT_SCOPE_PROTECTED:
            rows = rows.filter(
                model.Package.type == CommonPackageConstants.KEY_TYPE_DATASET_VALUE,
                editorial_note_extra.value == DataEntityClassifier.PROTECTED)
        elif export_scope == ExportCatalogConstants.EXPORT_SCOPE_OPEN:
            rows = rows.filter(or_(
                editorial_note_extra.value == None,
                editorial_note_extra.value != DataEntityClassifier.PROTECTED,
            ))

        expected = {}
        for package_id, package_type, ckan_uri, editorial_note in rows.yield_per(
                batch_size):
            if not package_id or not ckan_uri:
                raise ValueError(
                    'Current DCAT-AP-ES HarvestObject lacks package or URI')
            dcat_class = (
                DcatClassNameEnum.DATASET
                if package_type
                == CommonPackageConstants.KEY_TYPE_DATASET_VALUE
                else DcatClassNameEnum.DATASERVICE)
            key = (dcat_class, ckan_uri)
            if key in expected:
                raise ValueError(
                    'Duplicate DCAT-AP-ES entity {} {}'.format(*key))
            expected[key] = (package_id, editorial_note)
            if len(expected) == batch_size:
                yield expected
                expected = {}
        if expected:
            yield expected

    @staticmethod
    def _is_package_in_export_scope(package_type, editorial_note, export_scope):
        """Return whether a harvested package belongs to an export scope."""
        if export_scope == ExportCatalogConstants.EXPORT_SCOPE_FULL:
            return True
        if export_scope == ExportCatalogConstants.EXPORT_SCOPE_PROTECTED:
            return (
                package_type == CommonPackageConstants.KEY_TYPE_DATASET_VALUE
                and editorial_note == DataEntityClassifier.PROTECTED)
        return editorial_note != DataEntityClassifier.PROTECTED

    def filter_internal_dataset_dataservice_relations(
            self, dataset_dicts, export_scope):
        """Remove links to dataservices excluded from internal export."""
        if export_scope == ExportCatalogConstants.EXPORT_SCOPE_FULL:
            return

        dataservice_uris = set()
        for dataset in dataset_dicts:
            dataservice_uris.update(
                dataset.get(DatasetConstants.KEY_DATASET_SERVED_BY_DATASERVICE)
                or [])
            for resource in dataset.get(
                    CommonPackageConstants.KEY_RESOURCES) or []:
                dataservice_uris.update(resource.get(
                    DistributionConstants.KEY_DISTRIBUTION_ACCESS_SERVICE) or [])

        allowed_uris = self._get_internal_exported_package_uris(
            dataservice_uris,
            CommonPackageConstants.KEY_TYPE_DATASERVICE_VALUE,
            export_scope)
        for dataset in dataset_dicts:
            dataset[DatasetConstants.KEY_DATASET_SERVED_BY_DATASERVICE] = [
                uri for uri in dataset.get(
                    DatasetConstants.KEY_DATASET_SERVED_BY_DATASERVICE) or []
                if str(uri) in allowed_uris]
            for resource in dataset.get(
                    CommonPackageConstants.KEY_RESOURCES) or []:
                resource[DistributionConstants.KEY_DISTRIBUTION_ACCESS_SERVICE] = [
                    uri for uri in resource.get(
                        DistributionConstants.KEY_DISTRIBUTION_ACCESS_SERVICE)
                    or [] if str(uri) in allowed_uris]

    def _get_internal_exported_package_uris(
            self, entity_uris, package_type, export_scope):
        """Return current-scope internal entity URIs from relation URIs."""
        if (export_scope == ExportCatalogConstants.EXPORT_SCOPE_PROTECTED
                and package_type
                == CommonPackageConstants.KEY_TYPE_DATASERVICE_VALUE):
            return set()

        prefix = '{}/catalogo/'.format(catalog_uri().rstrip('/'))
        names = {
            str(uri)[len(prefix):] for uri in entity_uris
            if str(uri).startswith(prefix) and str(uri)[len(prefix):]
        }
        if not names:
            return set()

        editorial_note = aliased(model.PackageExtra)
        guid = aliased(model.PackageExtra)
        application_profile = aliased(model.PackageExtra)
        packages = model.Session.query(
            model.Package.id, model.Package.name
        ).outerjoin(
            editorial_note,
            (editorial_note.package_id == model.Package.id)
            & (editorial_note.key
               == CommonPackageConstants.KEY_EXTRAS_EDITORIAL_NOTE),
        ).outerjoin(
            guid,
            (guid.package_id == model.Package.id)
            & (guid.key == CommonPackageConstants.KEY_EXTRAS_GUID),
        ).outerjoin(
            application_profile,
            (application_profile.package_id == model.Package.id)
            & (application_profile.key
               == CommonPackageConstants.KEY_EXTRAS_APPLICATION_PROFILE),
        ).filter(
            model.Package.name.in_(names),
            model.Package.type == package_type,
            model.Package.state == 'active',
            model.Package.private == False,
            or_(
                guid.value == None,
                application_profile.value == None,
                application_profile.value
                != CommonPackageConstants.KEY_EXTRAS_APPLICATION_PROFILE_DCAT_AP_ES_100_VALUE,
            ),
        )
        if export_scope == ExportCatalogConstants.EXPORT_SCOPE_PROTECTED:
            packages = packages.filter(
                editorial_note.value == DataEntityClassifier.PROTECTED)
        else:
            packages = packages.filter(or_(
                editorial_note.value == None,
                editorial_note.value != DataEntityClassifier.PROTECTED,
            ))
        uri_builder = (
            dge_harvest_dataservice_uri
            if package_type == CommonPackageConstants.KEY_TYPE_DATASERVICE_VALUE
            else dge_harvest_dataset_uri)
        return {
            uri_builder({'id': package.id, 'name': package.name})
            for package in packages
        }

    def get_harvest_sources_ids_for_export_scope(
            self, export_scope: str) -> List[str]:
        """Return federation sources with active entities in export scope."""
        if export_scope == ExportCatalogConstants.EXPORT_SCOPE_FULL:
            return self._get_harvest_sources_ids_of_a_harvester_type(
                HarvesterConstants.HARVESTER_TYPE)

        editorial_note_extra = aliased(model.PackageExtra)
        query = model.Session.query(HarvestObject.harvest_source_id).distinct().join(
            HarvestObjectExtra,
            HarvestObject.id == HarvestObjectExtra.harvest_object_id,
        ).join(
            model.Package,
            HarvestObject.package_id == model.Package.id,
        ).outerjoin(
            editorial_note_extra,
            (editorial_note_extra.package_id == model.Package.id)
            & (editorial_note_extra.key
               == CommonPackageConstants.KEY_EXTRAS_EDITORIAL_NOTE),
        ).filter(
            HarvestObject.current == True,
            HarvestObjectExtra.key
            == HarvestObjectExtraKeyConstants.HOE_HARVESTER_TYPE,
            HarvestObjectExtra.value == HarvesterConstants.HARVESTER_TYPE,
            model.Package.state == 'active',
        )
        if export_scope == ExportCatalogConstants.EXPORT_SCOPE_PROTECTED:
            query = query.filter(
                model.Package.type == CommonPackageConstants.KEY_TYPE_DATASET_VALUE,
                editorial_note_extra.value == DataEntityClassifier.PROTECTED)
        else:
            query = query.filter(or_(
                editorial_note_extra.value == None,
                editorial_note_extra.value != DataEntityClassifier.PROTECTED,
            )).filter(model.Package.type.in_([
                CommonPackageConstants.KEY_TYPE_DATASET_VALUE,
                CommonPackageConstants.KEY_TYPE_DATASERVICE_VALUE,
            ]))
        return sorted(source_id for source_id, in query if source_id)

    def _get_harvest_sources_ids_of_a_harvester_type(
            self, harvester_type: str) -> List[str]:
        """Return sources having current objects from harvester type."""
        if not harvester_type:
            return []
        source_ids = {
            source_id for source_id, in model.Session.query(
                HarvestObject.harvest_source_id).distinct().join(
                    HarvestObjectExtra).filter(
                        HarvestObject.id == HarvestObjectExtra.harvest_object_id,
                        HarvestObjectExtra.key
                        == HarvestObjectExtraKeyConstants.HOE_HARVESTER_TYPE,
                        HarvestObjectExtra.value == harvester_type,
                        HarvestObject.current == True,
                    ) if source_id
        }
        return list(source_ids)

    def get_harvested_entity_uris_for_export_scope(
            self, harvest_source_id: str, entity_uris: List[str],
            dcat_class_name: DcatClassNameEnum, export_scope: str):
        """Return scoped harvested entity URIs from one Virtuoso batch."""
        if export_scope == ExportCatalogConstants.EXPORT_SCOPE_FULL:
            return None
        if (export_scope == ExportCatalogConstants.EXPORT_SCOPE_PROTECTED
                and dcat_class_name == DcatClassNameEnum.DATASERVICE):
            return set()

        ckan_uri_extra = aliased(model.PackageExtra)
        editorial_note_extra = aliased(model.PackageExtra)
        query = model.Session.query(ckan_uri_extra.value).select_from(
            model.Package).join(
                HarvestObject,
                (HarvestObject.package_id == model.Package.id)
                & (HarvestObject.current == True),
            ).join(
                ckan_uri_extra,
                (ckan_uri_extra.package_id == model.Package.id)
                & (ckan_uri_extra.key
                   == CommonPackageConstants.KEY_EXTRAS_CKAN_URI),
            ).outerjoin(
                editorial_note_extra,
                (editorial_note_extra.package_id == model.Package.id)
                & (editorial_note_extra.key
                   == CommonPackageConstants.KEY_EXTRAS_EDITORIAL_NOTE),
            ).filter(
                HarvestObject.harvest_source_id == harvest_source_id,
                model.Package.state == 'active',
                model.Package.type == (
                    CommonPackageConstants.KEY_TYPE_DATASET_VALUE
                    if dcat_class_name == DcatClassNameEnum.DATASET
                    else CommonPackageConstants.KEY_TYPE_DATASERVICE_VALUE),
                ckan_uri_extra.value.in_(entity_uris),
            )
        if export_scope == ExportCatalogConstants.EXPORT_SCOPE_PROTECTED:
            query = query.filter(
                editorial_note_extra.value == DataEntityClassifier.PROTECTED)
        else:
            query = query.filter(or_(
                editorial_note_extra.value == None,
                editorial_note_extra.value != DataEntityClassifier.PROTECTED,
            ))
        return {entity_uri for entity_uri, in query if entity_uri}

    def remove_harvested_entity_references_outside_export_scope(
            self, graph: Graph, harvest_source_id: str, predicate: URIRef,
            dcat_class_name: DcatClassNameEnum, export_scope: str,
            remove_catalog_records: bool = False) -> None:
        """Remove RDF links to harvested entities excluded from export."""
        if export_scope == ExportCatalogConstants.EXPORT_SCOPE_FULL:
            return
        entity_uris = {
            str(entity_uri) for entity_uri in graph.objects(None, predicate)
            if isinstance(entity_uri, URIRef)
        }
        if not entity_uris:
            return

        allowed_entity_uris = set()
        batch_size = int(config.get(
            'ckanext.dcat.datasets_per_page', ConfigConstants.DATASETS_PER_PAGE))
        entity_uri_values = list(entity_uris)
        for start in range(0, len(entity_uri_values), batch_size):
            allowed_entity_uris.update(
                self.get_harvested_entity_uris_for_export_scope(
                    harvest_source_id,
                    entity_uri_values[start:start + batch_size],
                    dcat_class_name,
                    export_scope,
                ) or set())
        for entity_uri in entity_uris - allowed_entity_uris:
            entity_ref = URIRef(entity_uri)
            graph.remove((None, predicate, entity_ref))
            if remove_catalog_records:
                graph.remove((
                    None,
                    DCAT.record,
                    dge_harvest_build_catalog_record_uriref(entity_ref),
                ))
