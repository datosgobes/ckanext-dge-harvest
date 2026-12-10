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

# coding=utf-8
import logging
import re
from email.mime.text import MIMEText

from ckan.plugins.toolkit import config
import ckan.lib.mailer as mailer
from jinja2 import Environment, FileSystemLoader

from ...export.rdf_generation_result import RDFGenerationResult, RDFGenerationResultConstants
from ...harvester_config_reader import HarvesterConfigReader
from ...constants import DCATAPESConfigConstants as ConfigConstants

log = logging.getLogger(__name__)

class NotificationExportRdfException(Exception):
    pass

class NotificacionExportRdf:
    '''  Implementar o adaptar la notificación por correo ante errores de exportación '''
    config_reader = None
    generation_result = None
    data_dict = None
    template = 'export_rdf_notification.html'

    def __init__(self, config_reader:HarvesterConfigReader, generation_result:RDFGenerationResult, data_dict):
        self.config_reader = config_reader
        self.generation_result = generation_result
        self.data_dict = data_dict

    def notificate(self):
        return self.compose_send_email()

    def compose_send_email(self):
        mail_from = config.get('smtp.mail_from', None)
        mail_reply_to = config.get('smtp.mail_reply_to', None)
        mail_to = self.config_reader.get_property(ConfigConstants.SECTION_RDF_EXPORT, 'rdf.export.mail_notification_to')
        recipients = [email.strip() for email in (mail_to or '').split(',') if email.strip()]

        if not recipients:
            raise NotificationExportRdfException('No notification recipients configured.')

        for email in recipients:
            if not self.validate_email(email):
                raise NotificationExportRdfException(f"Email address not valid: {email}.")

        status = self.generation_result.get_final_status()
        subject_status = 'Error' if status == RDFGenerationResultConstants.ERROR else 'Finalizada'
        subject = (
            f"{subject_status} exportacion RDF [{self.generation_result.get_export_profile()}] "
            f"en: {config.get('ckan.site_title', 'datos.gob.es')}")
        catalog = ((self.data_dict or {}).get('catalog')
                   or (self.data_dict or {}).get('catalog_id')
                   or (self.data_dict or {}).get('id')
                   or (self.data_dict or {}).get('name')
                   or config.get('ckan.site_title', 'datos.gob.es'))

        path = config.get('ckanext.dge_harvest.template.path_emails')
        url = config.get('ckanext.comments.url.images.drupal')
        env = Environment(loader=FileSystemLoader(path), autoescape=True)
        try:
            export_template = env.get_template(self.template)
        except Exception as e:
            raise NotificationExportRdfException(f"Template not found: {str(e)} ")
        
        body = export_template.render(
            url=url,
            report=self.generation_result.get_report(catalog)
        )
        msg = MIMEText(body, 'html')
        
        if mail_from:
            msg['From'] = mail_from
        if mail_reply_to:
            msg['Reply-To'] = mail_reply_to       
        msg['To'] = ', '.join(recipients)
        msg['Subject'] = subject
        try:
            from ...logic import _dge_harvest_send_email
            _dge_harvest_send_email(msg['From'], recipients, msg)
            log.info('RDF export notification sent. Subject: %s', subject)
        except mailer.MailerException as e:
            log.exception('RDF export notification failed. Subject: %s', subject)
            raise NotificationExportRdfException(str(e)) from e
        
        return f"Notification email sended to: {', '.join(recipients)}"
    
    def validate_email(self, email):
        ''' return true or false'''
        regex = r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,7}"
        return True if re.fullmatch(regex, email) else False

    def __str__(self) -> str:
        return f"{self.__class__.__name__}()"
