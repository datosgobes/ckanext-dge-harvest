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
from pathlib import Path
import xml.etree.ElementTree as ET

log = logging.getLogger(__name__)

class ValidatorLocalRdfException(Exception):
  pass

class ValidatorLocalRdf:
    ''' Implement prior local validations on the temporary RDF before invoking external tools '''

    def __init__(self):
        pass

    def validate(self, filepath: str):
        ''' Validate funcion
            filepath: Filepath for current file validation
        '''
        self.validate_exists(filepath)
        self.validate_size(filepath)
        self.validate_datasets_dataservices(filepath)
            
    def validate_exists(self, filepath:str):
        ''' Validate the physical existence of the generated temporary RDF '''
        p = Path(filepath)
        if not p.is_file():
            raise ValidatorLocalRdfException(f"Error: Validation Local Rdf -> File not exists: {str(filepath)}")

    def validate_size(self, filepath:str):
        ''' VValidate that the file is not empty and has a size greater than zero '''
        p = Path(filepath)
        if p.stat().st_size == 0:
            raise ValidatorLocalRdfException(f"Error: Validation Local Rdf -> File is empty: {str(filepath)}")

    def validate_datasets_dataservices(self, filepath:str):
        ''' Count the number of datasets, distributions, and dataservices in the file and check that there is at least 1 dataset and 1 distribution or 1 dataservice '''
        datasets = set()
        distributions = set()
        dataservices = set()
        try: 
            context = ET.iterparse(filepath, events=("end",))

            for event, elem in context:
                about = elem.attrib.get("{http://www.w3.org/1999/02/22-rdf-syntax-ns#}about")

                if elem.tag == "{http://www.w3.org/ns/dcat#}Dataset":
                    datasets.add(about)

                elif elem.tag == "{http://www.w3.org/ns/dcat#}Distribution":
                    distributions.add(about)

                elif elem.tag == "{http://www.w3.org/ns/dcat#}DataService":
                    dataservices.add(about)

                elif elem.tag == "{http://www.w3.org/1999/02/22-rdf-syntax-ns#}Description":
                    for child in elem:
                        if child.tag == "{http://www.w3.org/1999/02/22-rdf-syntax-ns#}type":
                            resource = child.attrib.get("{http://www.w3.org/1999/02/22-rdf-syntax-ns#}resource")
                            if resource == "http://www.w3.org/ns/dcat#Dataset":
                                datasets.add(about)
                            elif resource == "http://www.w3.org/ns/dcat#Distribution":
                                distributions.add(about)
                            elif resource == "http://www.w3.org/ns/dcat#DataService":
                                dataservices.add(about)
                elem.clear() # free memory for large files
        except ET.ParseError as e:
            raise ValidatorLocalRdfException(f"Error Parser:->: {str(e)} {filepath} ")
        
        num_datasets = len(datasets)
        num_distributions = len(distributions)
        num_dataservices = len(dataservices)
        nums = f"-> Number of Datasets = {num_datasets} / Number of Distributions = {num_distributions} / Number of Dataservices = {num_dataservices} found."

        has_content = (num_datasets >= 1 and num_distributions >= 1) or (num_dataservices >= 1)
        if not has_content:
            raise ValidatorLocalRdfException(f"Error: Validation Datasets and Dataservices: At least 1 Dataset and 1 Distribution or 1 Dataservice ->: {str(filepath)} "+nums)

    def __str__(self) -> str:
        return f"{self.__class__.__name__}()"