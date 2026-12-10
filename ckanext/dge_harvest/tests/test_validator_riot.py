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
"""Tests for Riot validation command execution."""

import subprocess
from unittest.mock import Mock, patch

from ckanext.dge_harvest.export.rdf_generation_result import (
    RDFGenerationResultConstants,
)
from ckanext.dge_harvest.services.export.validator_riot import (
    ValidatorRiot,
    ValidatorRiotException,
)


def test_run_riot_validation_uses_configured_java():
    validator = ValidatorRiot.__new__(ValidatorRiot)
    validator.riot = "/opt/apache-jena/bin/riot"
    validator.java = "/opt/java-17/bin/java"
    validator.java_home = "/opt/java-17"
    validator.riot_check = False
    validator.timeout = 50
    validator.command_history = []

    with patch(
        "ckanext.dge_harvest.services.export.validator_riot.subprocess.run",
        return_value=Mock(returncode=0),
    ) as run:
        validator.run_riot_validation("/tmp/catalog.rdf")

    assert run.call_args.kwargs["env"]["JAVA"] == validator.java
    assert run.call_args.kwargs["env"]["JAVA_HOME"] == validator.java_home


def test_check_riot_library_uses_configured_java():
    validator = ValidatorRiot.__new__(ValidatorRiot)
    validator.riot = "/opt/apache-jena/bin/riot"
    validator.java = "/opt/java-17/bin/java"
    validator.java_home = "/opt/java-17"
    validator.timeout = 50
    validator.command_history = []

    with patch(
        "ckanext.dge_harvest.services.export.validator_riot.subprocess.run",
        return_value=Mock(returncode=0),
    ) as run:
        assert validator._check_riot_library() is True

    assert run.call_args.args[0] == [validator.riot, "--version"]
    assert run.call_args.kwargs["env"]["JAVA"] == validator.java
    assert run.call_args.kwargs["env"]["JAVA_HOME"] == validator.java_home


def test_check_riot_library_records_java_compatibility_error():
    validator = ValidatorRiot.__new__(ValidatorRiot)
    validator.riot = "/opt/apache-jena/bin/riot"
    validator.java = "/opt/java-11/bin/java"
    validator.java_home = "/opt/java-11"
    validator.timeout = 50
    validator.command_history = []

    with patch(
        "ckanext.dge_harvest.services.export.validator_riot.subprocess.run",
        return_value=Mock(returncode=1, stderr="Java 17 or later is required"),
    ):
        assert validator._check_riot_library() is False

    history = validator.command_history[0]
    assert history[RDFGenerationResultConstants.CO_ERROR] == "Java 17 or later is required"


def test_java_environment_removes_inherited_java_home():
    validator = ValidatorRiot.__new__(ValidatorRiot)
    validator.java = "/opt/java-17/bin/java"
    validator.java_home = ""

    with patch.dict(
        "ckanext.dge_harvest.services.export.validator_riot.os.environ",
        {"JAVA_HOME": "/opt/java-11"},
        clear=True,
    ):
        environment = validator._get_java_environment()

    assert environment["JAVA"] == validator.java
    assert "JAVA_HOME" not in environment


def test_validate_stops_when_riot_cannot_start_with_java():
    validator = ValidatorRiot.__new__(ValidatorRiot)
    validator.riot = "/opt/apache-jena/bin/riot"
    validator.java = "/opt/java-11/bin/java"
    validator.java_home = "/opt/java-11"
    validator.riot_check = False
    validator.timeout = 50
    validator.command_history = []

    with patch(
        "ckanext.dge_harvest.services.export.validator_riot.subprocess.run",
        return_value=Mock(returncode=1, stderr="Java 17 or later is required"),
    ) as run:
        try:
            validator.validate("/tmp/catalog.rdf")
        except ValidatorRiotException:
            pass
        else:
            assert False, "Expected ValidatorRiotException"

    assert run.call_count == 1
    assert run.call_args.args[0] == [validator.riot, "--version"]


def test_run_riot_validation_wraps_timeout_error():
    validator = ValidatorRiot.__new__(ValidatorRiot)
    validator.riot = "/opt/apache-jena/bin/riot"
    validator.java = "/opt/java-17/bin/java"
    validator.java_home = "/opt/java-17"
    validator.riot_check = False
    validator.timeout = 50
    validator.command_history = []

    with patch(
        "ckanext.dge_harvest.services.export.validator_riot.subprocess.run",
        side_effect=subprocess.TimeoutExpired("riot", 50),
    ):
        try:
            validator.run_riot_validation("/tmp/catalog.rdf")
        except ValidatorRiotException:
            pass
        else:
            assert False, "Expected ValidatorRiotException"

    assert validator.command_history[0]["status"] == RDFGenerationResultConstants.ERROR
    assert RDFGenerationResultConstants.CO_ERROR in validator.command_history[0]
