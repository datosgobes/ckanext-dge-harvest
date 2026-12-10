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
"""Tests for editorial classification of federated entities."""

from ckanext.dge_harvest.utils import (
    check_hvd_entity,
    get_entity_classifier,
    is_marked_as_hvd,
    is_marked_as_protected,
)
from ckanext.dge_scheming.constants import DataEntityClassifier


PROTECTED = 'http://publications.europa.eu/resource/authority/access-right/NON_PUBLIC'
HVD_LEGISLATION = 'http://data.europa.eu/eli/reg_impl/2023/138/oj'


def test_entity_classifier_priority_and_fallbacks():
    assert is_marked_as_protected(PROTECTED)
    assert is_marked_as_hvd([HVD_LEGISLATION])
    assert get_entity_classifier('dataset', 'nti', None, None) == DataEntityClassifier.NTI
    assert get_entity_classifier('dataset', 'dcatapes_100', PROTECTED, [HVD_LEGISLATION]) == DataEntityClassifier.PROTECTED
    assert get_entity_classifier('dataset', 'dcatapes_100', None, [HVD_LEGISLATION]) == DataEntityClassifier.HVD
    assert get_entity_classifier('dataset', 'unknown', None, None) == DataEntityClassifier.UNKNOWN
    assert check_hvd_entity(DataEntityClassifier.HVD)
    assert not check_hvd_entity(DataEntityClassifier.DCAT_AP_ES)
