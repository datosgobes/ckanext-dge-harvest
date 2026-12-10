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

"""Unit tests for gather-stage validation report helpers."""

from ckanext.dge_harvest.harvesters.utils.report.gather_stage_validation_report_helper import (
    DcatGatherStageValidationMessageHelperMixin,
)


class _ValidationHelperStub(DcatGatherStageValidationMessageHelperMixin):
    pass


def test_save_shacl_report_message_preserves_display_message(monkeypatch):
    captured = {}

    def _fake_save(harvest_job, adapted_message):
        captured["adapted_message"] = adapted_message

    monkeypatch.setattr(
        "ckanext.dge_harvest.harvesters.utils.report.gather_stage_validation_report_helper.save_adapted_gather_report_message",
        _fake_save,
    )

    _ValidationHelperStub()._save_shacl_report_message(
        shacl_messages=[
            {
                "severity": "Violation",
                "message": "Linea 1\n\tLinea 2",
            }
        ],
        entity_type="dataset",
        entity_uri="https://example.test/dataset/1",
        harvest_job=object(),
        default_payload={},
    )

    assert captured["adapted_message"].message.display_message == "Linea 1\n\tLinea 2"
