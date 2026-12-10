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

import logging
import inspect
from decimal import Decimal, InvalidOperation
from typing import Iterator, List, Tuple
from collections import deque

from SPARQLWrapper import GET, POST, RDF as RDF_FORMAT, JSON

from urllib.error import HTTPError
from rdflib import ConjunctiveGraph, Literal, URIRef
from rdflib.exceptions import ParserError
from ..constants.dcat_ap_es_constants import DCAT, RDF_NAMESPACE, FOAF, XSD, ADMS
from ..constants.dcat_ap_es_constants import DcatClassNameEnum, DCATAPESPrefixConstants
from .rdf_store_helper import RDFStoreHelper, RDFStoreException, RDFStoreInternalException
from ..decorators import log_debug, log_info

log = logging.getLogger(__name__)

class RDFStoreQuery(RDFStoreHelper):
    '''
    Class that contains utils method to query data from RDF store (virtuso)
    '''

    def _normalize_virtuoso_duration_literals(self, graph: ConjunctiveGraph) -> ConjunctiveGraph:
        '''Normalize Virtuoso numeric duration lexicals before profile parsing.

        Virtuoso can return ``xsd:duration`` values as numeric seconds (for
        example ``1440.0`` for ``PT24M``). Convert only numeric duration
        lexicals to ISO-8601 before the harvested graph is processed.
        '''
        for subject, predicate, value in list(graph):
            if not isinstance(value, Literal) or value.datatype != XSD.duration:
                continue
            try:
                seconds = Decimal(str(value))
            except (InvalidOperation, ValueError):
                continue
            lexical_seconds = format(seconds.normalize(), 'f')
            normalized_value = Literal(
                '{}PT{}S'.format('-' if seconds < 0 else '', lexical_seconds.lstrip('-')),
                datatype=XSD.duration,
            )
            graph.remove((subject, predicate, value))
            graph.add((subject, predicate, normalized_value))
        return graph

    def _build_string_cursor_filter(self, ordered_var_name: str, last_value: str = None) -> str:
        '''
        Build a keyset filter for ordered string bindings.

        :param ordered_var_name: SPARQL binding name without leading `?`.
        :type ordered_var_name: str

        :param last_value: Last emitted ordered value.
        :type last_value: str | None

        :return: SPARQL FILTER clause or empty string.
        :rtype: str
        '''
        if not ordered_var_name or not last_value:
            return ''
        escaped_value = self._escape_sparql_string_literal(last_value)
        return f'FILTER (?{ordered_var_name} > "{escaped_value}")'

    def _get_namespace_from_uri(self, uri: str) -> str:
        if not uri:
            return None
        if '#' in uri:
            return uri.rsplit('#', 1)[0] + '#'
        if '/' in uri:
            return uri.rsplit('/', 1)[0] + '/'
        return None

    def _escape_sparql_string_literal(self, value: str) -> str:
        if value is None:
            return ''
        return value.replace('\\', '\\\\').replace('"', '\\"')

    def _get_catalog_entity_query_config(self, dcat_class_name: DcatClassNameEnum) -> Tuple[URIRef, URIRef]:
        '''
        Resolve RDF class and catalog predicate used to page referenced entities.

        :param dcat_class_name: Entity type to iterate.
        :type dcat_class_name: DcatClassNameEnum

        :return: Tuple with entity class URI and catalog relation predicate.
        :rtype: Tuple[URIRef, URIRef]
        '''
        if dcat_class_name == DcatClassNameEnum.DATASERVICE:
            return DCAT.DataService, DCAT.service
        if dcat_class_name == DcatClassNameEnum.DATASET:
            return DCAT.Dataset, DCAT.dataset
        raise ValueError("Unexpected value. Only DATASET or DATASERVICE are expected values.")

    def _build_referenced_entities_batch_query(
        self,
        graph_uri: str,
        class_uri: URIRef,
        catalog_predicate: URIRef,
        batch_size: int,
        last_uri: str = None,
    ) -> str:
        '''
        Build keyset query for one referenced entity URI batch.
        '''
        cursor_filter = self._build_string_cursor_filter('uri_order', last_uri)
        return f'''
            SELECT DISTINCT ?uri ?uri_order
            FROM {graph_uri}
            WHERE {{
                ?uri {self._get_uriref_to_query(RDF_NAMESPACE.type)} {self._get_uriref_to_query(class_uri)} .
                ?catalog {self._get_uriref_to_query(RDF_NAMESPACE.type)} {self._get_uriref_to_query(DCAT.Catalog)} ;
                         {self._get_uriref_to_query(catalog_predicate)} ?uri .
                BIND(STR(?uri) AS ?uri_order)
                {cursor_filter}
            }}
            ORDER BY ?uri_order
            LIMIT {batch_size}
        '''

    def _extract_uri_batch_from_results(self, results: dict) -> Tuple[List[str], str]:
        '''
        Extract URI batch and last cursor value from SPARQL JSON results.
        '''
        bindings = results["results"]["bindings"] if results and results.get("results") else []
        uri_batch = []
        last_uri = None
        for binding in bindings or []:
            uri_value = binding.get('uri', {}).get('value')
            if not uri_value:
                continue
            uri_batch.append(uri_value)
            last_uri = binding.get('uri_order', {}).get('value', uri_value)
        return uri_batch, last_uri

    @log_debug
    def iter_referenced_entities_uris_in_catalogs_of_a_graph(
        self,
        dcat_class_name: DcatClassNameEnum,
        batch_size: int = None,
    ) -> Iterator[List[str]]:
        '''
        Yield referenced dataset or dataservice URIs from catalogs using keyset pagination.

        This method avoids LIMIT/OFFSET scans that can trigger Virtuoso sorted TOP
        errors on large graphs.

        :param dcat_class_name: Entity type to iterate. Only DATASET or DATASERVICE.
        :type dcat_class_name: DcatClassNameEnum

        :param batch_size: Maximum URIs per batch.
        :type batch_size: int | None

        :yield: One ordered URI batch at a time.
        :rtype: Iterator[List[str]]

        :raise RDFStoreException
        '''
        method_log_prefix = self._get_log_prefix(inspect.currentframe().f_code.co_name)
        graph_uri = self.get_graph_uri_to_query()
        batch_size = batch_size or self.max_triples_per_query
        class_uri, catalog_predicate = self._get_catalog_entity_query_config(dcat_class_name)
        last_uri = None

        try:
            while True:
                query = self._build_referenced_entities_batch_query(
                    graph_uri,
                    class_uri,
                    catalog_predicate,
                    batch_size,
                    last_uri,
                )
                results = self._set_execute_and_convert_sparql_query_to_virtuoso(query=query, method=GET, return_format=JSON)
                uri_batch, last_uri = self._extract_uri_batch_from_results(results)
                if not uri_batch:
                    break

                log.debug(f'{method_log_prefix} Yielding {len(uri_batch)} {dcat_class_name} URIs from graph {graph_uri}.')
                yield uri_batch

                if len(uri_batch) < batch_size:
                    break
        except (RDFStoreInternalException) as e:
            log.error(f'{method_log_prefix} An exception has occurred getting referenced {dcat_class_name} uris in graph {graph_uri}. {type(e).__name__}: {str(e)}')
            raise self._get_raise_exception(e)

    @log_debug
    def get_available_entity_uris(self, dcat_class_name, entity_uris):
        """Return requested URIs that still have the expected RDF type."""
        if not entity_uris:
            return set()
        class_uri, _ = self._get_catalog_entity_query_config(dcat_class_name)
        graph_uri = self.get_graph_uri_to_query()
        values = ' '.join(self._get_uriref_to_query(URIRef(uri))
                          for uri in entity_uris)
        query = f'''SELECT DISTINCT ?uri FROM {graph_uri} WHERE {{
            VALUES ?uri {{ {values} }}
            ?uri {self._get_uriref_to_query(RDF_NAMESPACE.type)} {self._get_uriref_to_query(class_uri)} .
        }}'''
        try:
            return set(self.get_objects_by_query(query, 'uri', method=POST))
        except RDFStoreInternalException as error:
            raise self._get_raise_exception(error) from error

    @log_debug
    def get_distinct_objects_by_predicate(self, predicate_value: str) -> List[str]:
        '''
        Get objects for specific predicate in a graph

        :param predicate_value: predicate of the triple
        :type predicate_value: str

        :return: List of objects uri
        :rtype: List[str]

        :raise RDFStoreException
        '''
        method_log_prefix = self._get_log_prefix(inspect.currentframe().f_code.co_name)
        log.info(f'{method_log_prefix} Init method. Param predicate_value ={predicate_value}')
        try:
            result_uris = result_uris = self._get_objects_by_subject_and_predicate(None, predicate_value, True)
        except (RDFStoreInternalException) as e:
            log.error(f'{method_log_prefix} An exception has occurred getting distincts data objects by predicate_value ={predicate_value}. {type(e).__name__}: {str(e)}')
            raise self._get_raise_exception(e) from e
        log.info(f'{method_log_prefix} End method. Result = {result_uris}')
        return result_uris

    @log_debug
    def get_namespaces_used_in_predicates_and_types(self) -> List[str]:
        '''
        Get distinct namespaces used in predicates and rdf:type objects in a graph.

        :return: List of namespaces
        :rtype: List[str]

        :raise RDFStoreException
        '''
        method_log_prefix = self._get_log_prefix(inspect.currentframe().f_code.co_name)
        graph_uri = self.get_graph_uri_to_query()
        try:
            query = f"""
                SELECT DISTINCT ?term
                FROM {graph_uri}
                WHERE {{
                    {{ ?s ?term ?o . FILTER(isIRI(?term)) }}
                    UNION
                    {{ ?s {self._get_uriref_to_query(RDF_NAMESPACE.type)} ?term . FILTER(isIRI(?term)) }}
                }}
            """
            used_terms = self.get_objects_by_query(query, 'term')
            result_namespaces = sorted({
                namespace for namespace in
                (self._get_namespace_from_uri(term) for term in used_terms or [])
                if namespace
            })
        except (RDFStoreInternalException) as e:
            log.error(f'{method_log_prefix} An exception has occurred getting namespaces used in graph {graph_uri}. {type(e).__name__}: {str(e)}')
            raise self._get_raise_exception(e) from e
        log.info(f'{method_log_prefix} End method. Result = {result_namespaces}')
        return result_namespaces

    def get_customized_node(self, node_uri:str, predicates_to_exclude:List[URIRef] = [], node_classes_to_exclude:List[URIRef] = [], predicates_to_include_only_their_type:List[URIRef] = {}, normalize_node:bool=False)-> ConjunctiveGraph:
        '''
        Get complete node from graph_uri graph, except nodes of predicate in exclude_predicates

        :param node_uri: node uri to parse
        :type node_uri: str

        :param predicates_to_exclude: list of URIRef predicates that are filtered in query. 
                                   Example: if exclude_predicates contains http://www.w3.org/ns/dcat#dataset, the query will not get triples whith this predicate
        :type predicates_to_exclude: list[UriRef]

        :param types_of_nodes_to_exclude: list of child node types whose description should not be obtained, e.g. [DCAT.CatalogRecord, DCAT.Catalog]
        :type types_of_nodes_to_exclude: list[UriRef]
        
        :param predicates_to_include_only_their_type: list of predicates of node
                                    Example: If add_type_triple_from_predicates contains the pair 'http://www.w3.org/ns/dcat#servesDataset: http://www.w3.org/ns/dcat#dataset',
                                     a query will retrieve an object using the URI object associated with http://www.w3.org/ns/dcat#servesDataset as the subject and http://www.w3.org/1999/02/22-rdf-syntax-ns#type as the predicate. If the retrieved object matches http://www.w3.org/ns/dcat#dataset, a triple consisting of the subject, predicate and object will be added to result_graph
        :type predicates_to_include_only_their_type: dict[UriRef, URIRef]

        :return: The node graph
        :rtype: :class:`ConjunctiveGraph` instance

        :raise: RDFStoreException
        '''
        method_log_prefix = self._get_log_prefix(inspect.currentframe().f_code.co_name)
        graph_uri = self.get_graph_uri_to_query()
        try:
            node_graph = self.get_complete_node(node_uri, node_classes_to_exclude)
            if predicates_to_exclude:
                for predicate_to_exclude in predicates_to_exclude:
                    triples_to_remove = list(node_graph.triples((self._get_uriref_from_str_value(node_uri), self._get_uriref_from_str_value(predicate_to_exclude), None)))
                    for triple in triples_to_remove:
                        node_graph.remove(triple)
            if predicates_to_include_only_their_type:
                query_filter = "\n".join([f"{self._get_uriref_to_query(pred)}" for pred in predicates_to_include_only_their_type])
                query = f"""CONSTRUCT {{ ?subject {self._get_uriref_to_query(RDF_NAMESPACE.type)} ?object. }}
                            WHERE {{ GRAPH {graph_uri} {{ VALUES ?predicate {{ {query_filter} }}
                            {self._get_uriref_to_query(node_uri)} ?predicate ?subject .
                            ?subject {self._get_uriref_to_query(RDF_NAMESPACE.type)} ?object.
                        }} }}"""
                result_graph = self._set_execute_and_convert_sparql_query_to_virtuoso(query=query, method=GET, return_format=RDF_FORMAT)
                if result_graph:
                    for s, p, o in result_graph:
                        node_graph.add((s, p, o))
            if normalize_node:
                node_graph = self.normalize_geosparql_data_graph_respecting_origin(node_graph)
            
        except (RDFStoreInternalException) as e:
            log.error(f'{method_log_prefix} An exception has occurred getting data of {node_uri} from graph {graph_uri}. {type(e).__name__}: {str(e)}')
            raise self._get_raise_exception(e) from e
        except (ParserError, SyntaxError) as e:
            log.error(f'{method_log_prefix} An exception has occurred getting data of {node_uri} from graph {graph_uri}. {type(e).__name__}: {str(e)}')
            raise RDFStoreException(
                str(e),
                context={
                    "operation": inspect.currentframe().f_code.co_name,
                    "graph_uri": str(graph_uri),
                    "node_uri": node_uri,
                },
            ) from e
        return node_graph

    @log_debug
    def get_complete_node(self, node_uri:str, node_classes_to_exclude:list[URIRef], depth_level:int=4) -> ConjunctiveGraph:
        '''
        Get complete node from current graph_uri graph, except default subnodes of types:
        Catalog, Dataset, Distribution or Dataservice that are referenced in a catalog

        :param node_uri: node uri to parse
        :type node_uri: str

        :param types_of_nodes_to_exclude: list of child node types whose description should not be obtained.
        :type types_of_nodes_to_exclude: list[UriRef]
        
        :param depth_level: depth level. 4 by default
        :type types_of_nodes_to_exclude: integer
        
        :return: The node graph
        :rtype: :class:`ConjunctiveGraph` instance

        :raise: RDFStoreException
        '''
        method_log_prefix = self._get_log_prefix(inspect.currentframe().f_code.co_name)
        graph_uri = self.get_graph_uri_to_query()
        try:
            result_graph = ConjunctiveGraph()
            default_node_classes_to_exclude = [DCAT.Catalog, DCAT.CatalogRecord, DCAT.DataService, DCAT.Dataset, DCAT.Distribution]
            _node_classes_to_exclude = []
            if not node_classes_to_exclude:
               _node_classes_to_exclude = default_node_classes_to_exclude
            else: 
                for node_class in node_classes_to_exclude or []:
                    if isinstance(node_class, URIRef) and node_class not in _node_classes_to_exclude:
                        _node_classes_to_exclude.append(node_class)

            construct_clause = f'{self._get_uriref_to_query(node_uri)} ?p ?s . \n'
            where_clause = f'{self._get_uriref_to_query(node_uri)} ?p ?s . \n '
            prev_var = '?s'
            depth_level = depth_level or 4
            for level in range(depth_level):
                node_var = f'?o{level}'
                construct_clause = f'{construct_clause} {prev_var} ?p{level} {node_var} .\n'
                filter_clause = "".join([f"FILTER NOT EXISTS {{ {prev_var} {self._get_uriref_to_query(RDF_NAMESPACE.type)} {self._get_uriref_to_query(node_class)} }}\n " for node_class in _node_classes_to_exclude])
                where_clause = f'{where_clause} OPTIONAL {{ {prev_var} ?p{level} {node_var} .\n {filter_clause} '
                prev_var = node_var
            where_clause = f'{where_clause} {"}" * depth_level}'

            query = f'CONSTRUCT {{ {construct_clause} }} WHERE {{ GRAPH {graph_uri} {{ {where_clause} }} }}'
            result_graph = self._set_execute_and_convert_sparql_query_to_virtuoso(query=query, method=GET, return_format=RDF_FORMAT)
            result_graph = self._normalize_virtuoso_duration_literals(result_graph)
        except (RDFStoreInternalException) as e:
            log.error(f'{method_log_prefix} An exception has occurred getting data of {node_uri} from graph {graph_uri}. {type(e).__name__}: {str(e)}')
            raise self._get_raise_exception(e) from e
        except (ParserError, SyntaxError) as e:
            log.error(f'{method_log_prefix} An exception has occurredgetting data of {node_uri} from graph {graph_uri}. {type(e).__name__}: {str(e)}')
            raise RDFStoreException(
                str(e),
                context={
                    "operation": inspect.currentframe().f_code.co_name,
                    "graph_uri": str(graph_uri),
                    "node_uri": node_uri,
                    "depth_level": depth_level,
                },
            ) from e
        return result_graph

    @log_debug
    def get_uris_from_referenced_datasets_or_dataservices_in_catalogs_of_a_graph(self, dcat_class_name:DcatClassNameEnum) -> List[str]:
        '''
        Get dataset or dataservice URIs referenced by catalogs using keyset pagination.

        :param dcat_class_name: Name of dcat class name. Only DATASET or DATASERVICE are expected values.
        :type dcat_class_name: DcatClassNameEnum

        :return: The list of dataset or datasrvices uris if dcat_class_name is DATASET or DATASERVICE. ValueError in other case.
        :rtype: List[str]

        :raise: RDFStoreException
        '''
        return [
            entity_uri
            for entity_batch in self.iter_referenced_entities_uris_in_catalogs_of_a_graph(dcat_class_name)
            for entity_uri in entity_batch
        ]



    @log_debug
    def get_catalogs_where_a_dataset_or_dataservice_is_referenced(self, dataset_or_dataservice_uri:str) -> List[str]:
        '''
        Get catalogs where a dataset or dataservice is referenced (dcat:dataset or dcat:service)
        
        :param dataset_or_dataservice_uri: uri of the dataset or dataservice that has to be referenced in a catalog 
        :type dataset_or_dataservice_uri: str

        :return: The list of catalags uris where de dataset or dataservice is referenced
        :rtype: List[str]

        :raise: RDFStoreException
        '''
        method_log_prefix = self._get_log_prefix(inspect.currentframe().f_code.co_name)
        graph_uri = self.get_graph_uri_to_query()
        query = None
        try:
            query = f"""SELECT DISTINCT ?catalog FROM {graph_uri} WHERE {{
                ?catalog {self._get_uriref_to_query(RDF_NAMESPACE.type)} {self._get_uriref_to_query(DCAT.Catalog)};  ?p {self._get_uriref_to_query(dataset_or_dataservice_uri)} .
                FILTER (?p IN ({self._get_uriref_to_query(DCAT.dataset)}, {self._get_uriref_to_query(DCAT.service)}))
                }}"""
            result_uris = self.get_objects_by_query(query, 'catalog')
        except (RDFStoreInternalException) as e:
            log.error(f'{method_log_prefix} An exception has occurred finding the catalogs where the dataset or dataservice with uri {dataset_or_dataservice_uri} is referenced in graph_uri={graph_uri}.')
            raise self._get_raise_exception(e) from e
        return result_uris

    @log_debug
    def get_catalogs_uris_sorted_by_depth_level(self) -> List[str]:
        '''
        Get uri catalogs in a graph sorted by depth level
        
        :return: The list of catalog uris in the graph sorted by depth level 
        :rtype: List[str]

        :raise: RDFStoreException
        '''
        method_log_prefix = self._get_log_prefix(inspect.currentframe().f_code.co_name)
        catalog_uris = []
        try:
            tree = self._get_hierarchical_catalog_tree()
            queue = deque([tree.get_node(tree.root)])  # Init queue with the root node
            while queue:
                node = queue.popleft()  # Pop the node of the queue
                catalog_uris.append(node.tag)  # Save node name
                # Append node's children to the queue
                for child in tree.children(node.identifier):
                    queue.append(child)
        except (RDFStoreInternalException) as e:
            log.error(f'{method_log_prefix} An exception has occurred getting catalogs uris sorted by depth_level. {type(e).__name__}: {str(e)}')
            raise self._get_raise_exception(e) from e
        return catalog_uris

    @log_debug
    def get_subcatalogs_uris_of_a_catalog(self, catalog_uri:str) -> List[str]:
        '''
        Get subcatalogs_uris of a catalog from graph
        
        :param catalog_uri: uri of the catalog from which to obtain the subcatalogs
        :type  catalog_uri: str
        
        :return: The list of catalog uris that are subcatalogs of catalog_uri 
        :rtype: List[str]
        
        :raise RDFStoreException
        '''
        method_log_prefix = self._get_log_prefix(inspect.currentframe().f_code.co_name)
        subcatalogs = []
        try:
            tree = self._get_hierarchical_catalog_tree()
            if tree:
                subtree = tree.subtree(catalog_uri)
                subcatalogs = [node.identifier for node in subtree.all_nodes() if node.identifier != catalog_uri]
        except (RDFStoreInternalException) as e:
            log.error(f'{method_log_prefix} An exception has occurred getting subcatalog of a catalog. {type(e).__name__}: {str(e)}')
            raise self._get_raise_exception(e) from e
        return subcatalogs

    @log_debug
    def get_graphs_names_starting_with_a_prefix(self, prefix:str) -> List[str]:
        '''
        Get graphs names starting with a given prefix
        
        :param prefix: prefix
        :type prefix: str
        
        :return: The list of grpsh names starting with the given prefix
        :rtype: List[str]

        :raise: RDFStoreException
        '''
        method_log_prefix = self._get_log_prefix(inspect.currentframe().f_code.co_name)
        grahps_names = []
        try:
            if prefix:
                object_name = 'graph_name'
                query = f"""SELECT DISTINCT ?{object_name} WHERE {{ GRAPH ?{object_name} {{ ?s ?p ?o }}
                            FILTER STRSTARTS(STR(?{object_name}), '{prefix}') }}"""
                for graph_name_batch in self.get_objects_by_query_in_batches(query, object_name):
                    grahps_names.extend(graph_name_batch)
        except (RDFStoreInternalException) as e:
            log.error(f'{method_log_prefix} An exception has occurred getting catalogs uris sorted by depth_level. {type(e).__name__}: {str(e)}')
            raise self._get_raise_exception(e) from e
        return grahps_names

    @log_debug
    def get_catalogs_with_europan_theme_taxonomy(self) -> List[str]:
        '''
        Get catalog uris that have the european theme taxonomy

        :return: List of catalogs uri
        :rtype: List[str]

        :raise RDFStoreException
        '''
        method_log_prefix = self._get_log_prefix(inspect.currentframe().f_code.co_name)
        graph = self.get_graph_uri_to_query()
        result_uris = []
        try:
            object_value_query = f'{self._get_uriref_to_query(DCATAPESPrefixConstants.THEME_EU_PREFIX)}'
            predicate_value_query = f'{self._get_uriref_to_query(str(DCAT.themeTaxonomy))}'
            query = f"SELECT DISTINCT ?s FROM {graph} WHERE {{ ?s {predicate_value_query} {object_value_query} }}"
            results = self._set_execute_and_convert_sparql_query_to_virtuoso(query=query, method=GET, return_format=JSON)
            for result in results["results"]["bindings"]:
                result_uris.append(result['s']['value'])
        except (RDFStoreInternalException) as e:
            log.error(f'{method_log_prefix} An exception has occurred getting catalogs with european theme taxonomy in graph {graph}. {type(e).__name__}: {str(e)}')
            raise self._get_raise_exception(e) from e
        log.info(f'{method_log_prefix} End method. Result = {result_uris}')
        return result_uris

    @log_debug
    def get_entities_with_europan_themes(self) -> List[str]:
        '''
        Get entity (dataset and dataservices) uris that have european themes

        :return: List of catalogs uri
        :rtype: List[str]

        :raise RDFStoreException
        '''
        method_log_prefix = self._get_log_prefix(inspect.currentframe().f_code.co_name)
        graph = self.get_graph_uri_to_query()
        result_uris = []
        try:
            predicate_value_query = f'{self._get_uriref_to_query(str(DCAT.theme))}'
            query = f"SELECT DISTINCT ?s FROM {graph} WHERE {{ ?s {predicate_value_query} ?o . FILTER (STRSTARTS(STR(?o), '{DCATAPESPrefixConstants.THEME_EU_PREFIX_SLASH}')) }}"
            results = self._set_execute_and_convert_sparql_query_to_virtuoso(query=query, method=GET, return_format=JSON)
            for result in results["results"]["bindings"]:
                result_uris.append(result['s']['value'])
        except (RDFStoreInternalException) as e:
            log.error(f'{method_log_prefix} An exception has occurred getting catalogs with european theme taxonomy in graph {graph}. {type(e).__name__}: {str(e)}')
            raise self._get_raise_exception(e) from e
        log.info(f'{method_log_prefix} End method. Result = {result_uris}')
        return result_uris
