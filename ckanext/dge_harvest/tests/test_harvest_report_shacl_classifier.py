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

"""Unit tests for SHACL functional classification."""

from ckanext.dge_harvest.services.report.harvest_report_shacl_classifier import (
    SHACL_MAX_COUNT_CONSTRAINT,
    SHACL_NODE_KIND_CONSTRAINT,
    SHACL_OR_CONSTRAINT,
    SHACL_UNIQUE_LANG_CONSTRAINT,
    get_shacl_message_code,
)
from ckanext.dge_harvest.services.report.harvest_report_dimensions import (
    REPORT_PHASE_VALIDATION,
)


def test_get_shacl_validation_message_code_uses_or_constraint_case():
    code = get_shacl_message_code(
        level="error",
        phase=REPORT_PHASE_VALIDATION,
        reason=SHACL_OR_CONSTRAINT,
    )

    assert code == "E4216"


def test_get_shacl_validation_message_code_uses_node_kind_case():
    code = get_shacl_message_code(
        level="error",
        phase=REPORT_PHASE_VALIDATION,
        reason=SHACL_NODE_KIND_CONSTRAINT,
    )

    assert code == "E4206"


def test_get_shacl_validation_message_code_uses_unique_lang_case():
    code = get_shacl_message_code(
        level="error",
        phase=REPORT_PHASE_VALIDATION,
        reason=SHACL_UNIQUE_LANG_CONSTRAINT,
    )

    assert code == "E4211"


def test_get_shacl_validation_message_code_uses_max_count_warning_case():
    code = get_shacl_message_code(
        level="warning",
        phase=REPORT_PHASE_VALIDATION,
        reason=SHACL_MAX_COUNT_CONSTRAINT,
    )

    assert code == "W4203"
