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
"""Regression tests for scoped EDP exports."""

from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest
from click.testing import CliRunner
from ckan.plugins import toolkit

from ckanext.dge_harvest import cli, logic
from ckanext.dge_harvest.constants import ExportCatalogConstants
from ckanext.dge_harvest.export.export_utils import get_filepath, get_filename_rdf
from ckanext.dge_harvest.export.rdf_generation_result import (
    RDFGenerationResult,
    RDFGenerationResultConstants,
)
from ckanext.dge_harvest.services.export import notification_rdf
from ckanext.dge_harvest.services.export.backup_rdf import BackupRdf
from ckanext.dge_harvest.services.export.notification_rdf import (
    NotificacionExportRdf,
)
from ckanext.dge_harvest.services.export.rdf_export_service import RDFExportService


class _ConfigReaderStub:
    """Provide export configuration values to the helpers under test."""

    def __init__(self, properties):
        self.properties = properties

    def get_property(self, _section, name, default=None):
        return self.properties.get(name, default)


def test_edp_export_uses_full_destination():
    """EDP exports use the full catalog path and filename, not the open one."""
    config_reader = _ConfigReaderStub({
        'rdf.export.edp.filepath': '/exports/open.rdf',
        'rdf.export.edp.full.filepath': '/exports/full.rdf',
        'rdf.export.edp.file_name': 'open.rdf',
        'rdf.export.edp.full.file_name': 'full.rdf',
    })

    assert get_filepath('rdf', None, True, config_reader) == '/exports/full.rdf'
    assert get_filename_rdf(True, config_reader) == 'full.rdf'


@pytest.mark.parametrize('export_scope, filepath, filename', [
    (ExportCatalogConstants.EXPORT_SCOPE_OPEN, '/exports/open.rdf', 'open.rdf'),
    (ExportCatalogConstants.EXPORT_SCOPE_PROTECTED, '/exports/protected.rdf', 'protected.rdf'),
])
def test_edp_export_uses_scope_destination(export_scope, filepath, filename):
    """Each scoped EDP export uses its own configured destination."""
    config_reader = _ConfigReaderStub({
        'rdf.export.edp.open.filepath': '/exports/open.rdf',
        'rdf.export.edp.protected.filepath': '/exports/protected.rdf',
        'rdf.export.edp.open.file_name': 'open.rdf',
        'rdf.export.edp.protected.file_name': 'protected.rdf',
    })

    assert get_filepath('rdf', None, True, config_reader, export_scope) == filepath
    assert get_filename_rdf(True, config_reader, export_scope) == filename


@pytest.mark.parametrize(
    'filename', ['../catalog.rdf', '/tmp/catalog.rdf', r'C:\\tmp\\catalog.rdf'])
def test_custom_filename_must_not_include_a_path(filename):
    """Custom names cannot change the configured export directory."""
    config_reader = _ConfigReaderStub({
        'rdf.export.filepath': '/exports/catalog.rdf',
    })

    with pytest.raises(ValueError, match='must not include a path'):
        get_filepath('rdf', filename, False, config_reader)


@pytest.mark.parametrize('action, export_scope', [
    (logic.dge_harvest_catalog_show_edp_open, ExportCatalogConstants.EXPORT_SCOPE_OPEN),
    (logic.dge_harvest_catalog_show_edp_protected, ExportCatalogConstants.EXPORT_SCOPE_PROTECTED),
])
def test_edp_scope_actions_set_their_scope(monkeypatch, action, export_scope):
    """The public EDP actions cannot be called with another export scope."""
    captured_data_dict = {}

    def export_action(_context, data_dict, is_edp):
        captured_data_dict.update(data_dict)
        return is_edp

    monkeypatch.setattr(logic, 'dge_harvest_catalog_show_action', export_action)

    assert action({}, {'export_scope': 'full'}) is True
    assert captured_data_dict['export_scope'] == export_scope


def test_edp_combined_command_runs_both_exports_when_first_fails(monkeypatch):
    """The combined command attempts protected export after an open failure."""
    action_names = []

    def export_action(_ctx, action_name, *_args):
        action_names.append(action_name)
        return False

    monkeypatch.setattr(cli, '_run_rdf_export', export_action)

    result = CliRunner().invoke(cli.dge_harvester, ['catalog_rdf_EDP_open_protected'])

    assert result.exit_code != 0
    assert action_names == [
        'dge_harvest_catalog_show_edp_open',
        'dge_harvest_catalog_show_edp_protected',
    ]


def test_internal_edp_combined_command_attempts_all_exports(monkeypatch):
    """The combined command continues after an internal export failure."""
    action_names = []

    def export_action(_ctx, action_name, *_args):
        action_names.append(action_name)
        return False

    monkeypatch.setattr(cli, '_run_rdf_export', export_action)

    result = CliRunner().invoke(
        cli.dge_harvester,
        ['catalog_rdf_internal_EDP_open_protected'],
    )

    assert result.exit_code != 0
    assert action_names == [
        'dge_harvest_catalog_show',
        'dge_harvest_catalog_show_edp_open',
        'dge_harvest_catalog_show_edp_protected',
    ]


@pytest.mark.parametrize('command', [
    'catalog_rdf',
    'catalog_rdf_EDP',
    'catalog_rdf_EDP_open',
    'catalog_rdf_EDP_protected',
    'catalog_rdf_EDP_open_protected',
    'catalog_rdf_internal_EDP_open_protected',
])
@pytest.mark.parametrize('legacy_option', ['--generate', '--compress'])
def test_rdf_commands_reject_legacy_options(command, legacy_option):
    """RDF commands reject options now controlled by profile configuration."""
    result = CliRunner().invoke(cli.dge_harvester, [command, legacy_option])

    assert result.exit_code == 2
    assert 'no such option: {0}'.format(legacy_option) in result.output


def test_rdf_generator_has_no_compression_step():
    """Compression remains the RDF export service responsibility."""
    generator_path = Path(__file__).parents[1] / 'export' / 'rdf_export_generator.py'

    assert 'compress_file_in_gzip' not in generator_path.read_text(encoding='utf-8')


@pytest.mark.parametrize('is_edp, export_scope, export_profile', [
    (False, None, ExportCatalogConstants.EXPORT_PROFILE_INTERNAL),
    (True, None, ExportCatalogConstants.EXPORT_PROFILE_EDP_FULL),
    (True, ExportCatalogConstants.EXPORT_SCOPE_OPEN,
     ExportCatalogConstants.EXPORT_PROFILE_EDP_OPEN),
    (True, ExportCatalogConstants.EXPORT_SCOPE_PROTECTED,
     ExportCatalogConstants.EXPORT_PROFILE_EDP_PROTECTED),
])
def test_export_profile_matches_the_export_scope(
        is_edp, export_scope, export_profile):
    """Every supported export scope maps to one configuration profile."""
    assert RDFExportService._get_export_profile(
        is_edp, export_scope) == export_profile


def test_generation_result_keeps_profile_and_duration():
    """Operational reporting can read the profile and elapsed seconds."""
    result = RDFGenerationResult(
        'process', ExportCatalogConstants.EXPORT_PROFILE_INTERNAL)
    result.set_start_time(datetime(2026, 8, 13, 6, 0, tzinfo=timezone.utc))
    result.set_end_time(datetime(2026, 8, 13, 6, 0, 2, tzinfo=timezone.utc))

    assert result.get_export_profile() == (
        ExportCatalogConstants.EXPORT_PROFILE_INTERNAL)
    assert result.get_duration_seconds() == 2


def test_generation_result_reports_bounded_ckan_recoveries():
    """Recovery warnings identify fallback catalog and entity samples."""
    result = RDFGenerationResult('process')
    result.add_recovery_summary({
        'source_id': 'source-id',
        'graph_uri': 'urn:source:source-id',
        'recovery_catalog_uri': 'source-name',
        'catalog_recovered': True,
        'entities': {'Dataset': {'expected': 2, 'virtuoso': 1,
                                 'recovered': 1, 'exported': 2,
                                 'missing': 0, 'duplicates': 0}},
        'samples': [{'source_id': 'source-id',
                     'graph_uri': 'urn:source:source-id',
                     'recovery_catalog_uri': 'source-name',
                     'package_id': 'package-id', 'name': 'dataset-name',
                     'type': 'Dataset', 'entity_uri': 'https://example/dataset',
                     'reason': 'missing_or_empty_entity_in_virtuoso',
                     'action': 'serialize_entity_from_ckan'}],
    })

    report = result.get_report('catalog')

    assert result.has_recoveries()
    assert 'source_id=source-id' in report
    assert 'expected=2, virtuoso=1, recovered=1' in report
    assert 'package_id=package-id' in report
    assert report.index('Logs:') < report.index('Notas:')
    assert report.index('Notas:') < report.index('Recuperaciones desde CKAN:')


def test_generation_report_and_sidecar_use_the_same_content(tmp_path):
    """The RDF sidecar contains the operational report sent by email."""
    final_rdf = tmp_path / 'catalog.rdf'
    final_rdf.write_text('rdf', encoding='utf-8')
    result = RDFGenerationResult(
        'process', ExportCatalogConstants.EXPORT_PROFILE_EDP_OPEN)
    result.set_export_scope(ExportCatalogConstants.EXPORT_SCOPE_OPEN)
    result.set_start_time(datetime(2026, 8, 13, 6, 0, tzinfo=timezone.utc))
    result.set_end_time(datetime(2026, 8, 13, 6, 0, 2, tzinfo=timezone.utc))
    result.set_final_status(RDFGenerationResultConstants.OK)
    result.set_final_rdf(final_rdf)

    service = object.__new__(RDFExportService)
    service.data_dict = {'catalog': 'Catálogo de prueba'}
    service.generation_result = result
    service._write_generation_report()

    report = result.get_report('Catálogo de prueba')
    assert 'Perfil: edp_open' in report
    assert 'Ámbito: open' in report
    assert 'Duración (segundos): 2.0' in report
    assert final_rdf.with_suffix('.rdf.txt').read_text(encoding='utf-8') == report


def test_generation_report_is_written_in_temp_on_export_error(tmp_path):
    """A failed export keeps the email report in its temporary directory."""
    temp_rdf = tmp_path / 'process' / 'catalog.rdf'
    temp_rdf.parent.mkdir()
    result = RDFGenerationResult(
        'process', ExportCatalogConstants.EXPORT_PROFILE_EDP_OPEN)
    result.set_export_scope(ExportCatalogConstants.EXPORT_SCOPE_OPEN)
    result.set_final_status(RDFGenerationResultConstants.ERROR)

    service = object.__new__(RDFExportService)
    service.data_dict = {'catalog': 'Catálogo de prueba'}
    service.generation_result = result
    service.export_paths = SimpleNamespace(filepath_final_rdf=temp_rdf)

    service._write_generation_report()

    assert temp_rdf.with_suffix('.rdf.txt').read_text(encoding='utf-8') == (
        result.get_report('Catálogo de prueba'))


def test_generation_report_write_error_preserves_export_result(monkeypatch, tmp_path):
    """A sidecar write failure does not invalidate a promoted RDF."""
    final_rdf = tmp_path / 'catalog.rdf'
    result = RDFGenerationResult(
        'process', ExportCatalogConstants.EXPORT_PROFILE_INTERNAL)
    result.set_final_rdf(final_rdf)
    result.set_final_status(RDFGenerationResultConstants.OK)
    service = object.__new__(RDFExportService)
    service.data_dict = {}
    service.generation_result = result

    def fail_write(*_args, **_kwargs):
        raise OSError()

    monkeypatch.setattr(Path, 'write_text', fail_write)

    service._write_generation_report()

    assert result.get_final_status() == RDFGenerationResultConstants.OK


def test_notification_includes_profile_and_shared_report(monkeypatch, tmp_path):
    """Each export email identifies its profile and reuses the sidecar report."""
    template_dir = tmp_path / 'emails'
    template_dir.mkdir()
    (template_dir / 'export_rdf_notification.html').write_text(
        '{{ report }}', encoding='utf-8')
    monkeypatch.setattr(notification_rdf, 'config', {
        'smtp.mail_from': 'noreply@example.org',
        'ckan.site_title': 'datos.gob.es',
        'ckanext.dge_harvest.template.path_emails': str(template_dir),
    })
    sent_messages = []
    monkeypatch.setattr(
        logic,
        '_dge_harvest_send_email',
        lambda _sender, _recipients, message: sent_messages.append(message),
    )
    result = RDFGenerationResult(
        'process', ExportCatalogConstants.EXPORT_PROFILE_EDP_OPEN)
    result.set_export_scope(ExportCatalogConstants.EXPORT_SCOPE_OPEN)
    result.set_final_status(RDFGenerationResultConstants.OK)

    NotificacionExportRdf(
        _ConfigReaderStub({'rdf.export.mail_notification_to': 'ops@example.org'}),
        result,
        {'catalog': 'Catálogo de prueba'},
    ).notificate()

    assert len(sent_messages) == 1
    assert '[edp_open]' in sent_messages[0]['Subject']
    assert sent_messages[0].get_payload(decode=True).decode('utf-8') == (
        result.get_report('Catálogo de prueba'))


def test_backup_keeps_rdf_report_sidecar(tmp_path):
    """The RDF operational report is backed up with its RDF artifact."""
    final_dir = tmp_path / 'final'
    backup_dir = tmp_path / 'backup'
    final_dir.mkdir()
    backup_dir.mkdir()
    final_rdf = final_dir / 'catalog.rdf'
    final_rdf.write_text('rdf', encoding='utf-8')
    final_rdf.with_suffix('.rdf.txt').write_text('report', encoding='utf-8')
    export_paths = SimpleNamespace(
        backup_working_dir=backup_dir,
        final_working_dir=final_dir,
        filepath_final_rdf=final_rdf,
    )

    BackupRdf('backup-1', _ConfigReaderStub({}), export_paths).backup()

    assert (backup_dir / 'backup-1' / 'catalog.rdf').is_file()
    assert (backup_dir / 'backup-1' / 'catalog.rdf.txt').is_file()


def test_export_profile_property_overrides_legacy_property():
    """A profile setting has priority over the transitional global setting."""
    service = object.__new__(RDFExportService)
    service.export_profile = ExportCatalogConstants.EXPORT_PROFILE_EDP_OPEN
    service.config_reader = _ConfigReaderStub({
        'rdf.export.compresion_default': 'True',
        'rdf.export.edp_open.compression': 'False',
    })

    assert service._get_export_config_property(
        'compression', 'rdf.export.compresion_default') == 'False'


def test_export_profile_property_falls_back_to_legacy_property():
    """Existing configuration remains valid until a profile setting is added."""
    service = object.__new__(RDFExportService)
    service.export_profile = ExportCatalogConstants.EXPORT_PROFILE_EDP_OPEN
    service.config_reader = _ConfigReaderStub({
        'rdf.export.compresion_default': 'True',
    })

    assert service._get_export_config_property(
        'compression', 'rdf.export.compresion_default') == 'True'


@pytest.mark.parametrize('legacy_option', ['generate', 'compress'])
def test_catalog_show_rejects_legacy_options(legacy_option):
    """Actions reject options now controlled by profile configuration."""
    with pytest.raises(toolkit.ValidationError):
        logic.dge_harvest_catalog_show_action({}, {legacy_option: True})
