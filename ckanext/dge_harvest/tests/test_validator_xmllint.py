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
"""Tests for Xmllint validation command execution."""

import subprocess
from unittest.mock import Mock, patch

from ckanext.dge_harvest.export.rdf_generation_result import (
    RDFGenerationResultConstants,
)
from ckanext.dge_harvest.services.export.validator_xmllint import (
    ValidatorXmllint,
    ValidatorXmllintException,
)


def test_check_xmllint_library_uses_shutil_which():
    validator = ValidatorXmllint.__new__(ValidatorXmllint)
    validator.xmllint = "/opt/libxml2/bin/xmllint"

    with patch(
        "ckanext.dge_harvest.services.export.validator_xmllint.shutil.which",
        return_value=validator.xmllint,
    ) as which:
        assert validator._check_xmllint_library() is True

    which.assert_called_once_with(validator.xmllint)


def test_run_xmllint_validation_wraps_timeout_error():
    validator = ValidatorXmllint.__new__(ValidatorXmllint)
    validator.xmllint = "/opt/libxml2/bin/xmllint"
    validator.timeout = 50
    validator.command_history = []

    with patch(
        "ckanext.dge_harvest.services.export.validator_xmllint.subprocess.run",
        side_effect=subprocess.TimeoutExpired("xmllint", 50),
    ):
        try:
            validator.run_xmllint_validation("/tmp/catalog.rdf")
        except ValidatorXmllintException:
            pass
        else:
            assert False, "Expected ValidatorXmllintException"

    history = validator.command_history[0]
    assert history["status"] == RDFGenerationResultConstants.ERROR
    assert RDFGenerationResultConstants.CO_ERROR in history


def test_run_xmllint_validation_records_command_error():
    validator = ValidatorXmllint.__new__(ValidatorXmllint)
    validator.xmllint = "/opt/libxml2/bin/xmllint"
    validator.timeout = 50
    validator.command_history = []

    with patch(
        "ckanext.dge_harvest.services.export.validator_xmllint.subprocess.run",
        return_value=Mock(returncode=1, stderr="invalid XML"),
    ):
        try:
            validator.run_xmllint_validation("/tmp/catalog.rdf")
        except ValidatorXmllintException:
            pass
        else:
            assert False, "Expected ValidatorXmllintException"

    history = validator.command_history[0]
    assert history[RDFGenerationResultConstants.CO_ERROR] == "invalid XML"
