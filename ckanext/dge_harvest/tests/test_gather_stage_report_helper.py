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
"""Tests for blocking gather-stage report completion."""

from ckanext.dge_harvest.harvesters.utils.report.gather_stage_report_helper import (
    GatherStageReportHelperMixin,
)


class _GatherReportHelper(GatherStageReportHelperMixin):
    """Minimal helper implementation used to isolate report completion."""


def test_unsuccessful_gather_saves_error_and_returns_empty_result(monkeypatch):
    saved = {}
    helper = _GatherReportHelper()

    def save_error(exception, **kwargs):
        saved["exception"] = exception
        saved.update(kwargs)

    monkeypatch.setattr(helper, "_save_structured_gather_report_error", save_error)
    original_error = ValueError("download failed")

    result = helper._finish_unsuccessful_structured_gather_stage(
        original_error,
        raw_message="download failed",
        display_message="No se pudo descargar el catálogo.",
        kind="catalog_access_error",
    )

    assert result == []
    assert saved["exception"] is original_error
    assert saved["kind"] == "catalog_access_error"
