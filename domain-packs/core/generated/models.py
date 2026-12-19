from __future__ import annotations

import re
import sys
from datetime import (
    date,
    datetime,
    time
)
from decimal import Decimal
from enum import Enum
from typing import (
    Any,
    ClassVar,
    Literal,
    Optional,
    Union
)

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    RootModel,
    SerializationInfo,
    SerializerFunctionWrapHandler,
    field_validator,
    model_serializer
)


metamodel_version = "1.12.0"
version = "1.0.0"


class ConfiguredBaseModel(BaseModel):
    model_config = ConfigDict(
        serialize_by_alias = True,
        validate_by_name = True,
        validate_assignment = True,
        validate_default = True,
        extra = "forbid",
        arbitrary_types_allowed = True,
        use_enum_values = True,
        strict = False,
    )





class LinkMLMeta(RootModel):
    root: dict[str, Any] = {}
    model_config = ConfigDict(frozen=True)

    def __getattr__(self, key:str):
        return getattr(self.root, key)

    def __getitem__(self, key:str):
        return self.root[key]

    def __setitem__(self, key:str, value):
        self.root[key] = value

    def __contains__(self, key:str) -> bool:
        return key in self.root


linkml_meta = LinkMLMeta({'default_prefix': 'cbcore',
     'default_range': 'string',
     'description': 'Tipos y relaciones comunes a todas las verticales. Cada '
                    'vertical la importa y la extiende. Las descripciones son lo '
                    'que lee el modelo de extracción: deben decir qué es cada cosa '
                    'y cómo se nombra.',
     'id': 'https://example.org/brain/core',
     'imports': ['linkml:types'],
     'license': 'Propietaria',
     'name': 'core',
     'prefixes': {'cbcore': {'prefix_prefix': 'cbcore',
                             'prefix_reference': 'https://example.org/brain/core/'},
                  'linkml': {'prefix_prefix': 'linkml',
                             'prefix_reference': 'https://w3id.org/linkml/'}},
     'source_file': 'domain-packs/core/ontology.yaml',
     'title': 'Ontología núcleo del Company Brain'} )


class Entidad(ConfiguredBaseModel):
    """
    Cualquier cosa con nombre propio sobre la que hay hechos.
    """
    linkml_meta: ClassVar[LinkMLMeta] = LinkMLMeta({'abstract': True, 'from_schema': 'https://example.org/brain/core'})

    id: str = Field(default=..., description="""Identificador interno de la entidad.""", json_schema_extra = { "linkml_meta": {'domain_of': ['Entidad']} })
    nombre: str = Field(default=..., description="""Nombre oficial de la entidad, tal como debe aparecer en las respuestas.""", json_schema_extra = { "linkml_meta": {'domain_of': ['Entidad']} })


class Persona(Entidad):
    """
    Una persona concreta, interna o externa. Nómbrala con nombre y apellidos cuando aparezcan; no uses cargos (\"el director\") como nombre.
    """
    linkml_meta: ClassVar[LinkMLMeta] = LinkMLMeta({'from_schema': 'https://example.org/brain/core'})

    pertenece_a: Optional[str] = Field(default=None, description="""La persona trabaja en o para la organización.""", json_schema_extra = { "linkml_meta": {'annotations': {'cardinality': {'tag': 'cardinality', 'value': 'single'}},
         'domain': 'Persona',
         'domain_of': ['Persona']} })
    participa_en: Optional[list[str]] = Field(default=None, description="""La persona asiste o interviene en el evento.""", json_schema_extra = { "linkml_meta": {'annotations': {'cardinality': {'tag': 'cardinality', 'value': 'append'}},
         'domain': 'Persona',
         'domain_of': ['Persona']} })
    id: str = Field(default=..., description="""Identificador interno de la entidad.""", json_schema_extra = { "linkml_meta": {'domain_of': ['Entidad']} })
    nombre: str = Field(default=..., description="""Nombre oficial de la entidad, tal como debe aparecer en las respuestas.""", json_schema_extra = { "linkml_meta": {'domain_of': ['Entidad']} })


class Organizacion(Entidad):
    """
    Empresa, cliente, proveedor, administración o equipo de personas. Un producto o una plataforma no es una organización.
    """
    linkml_meta: ClassVar[LinkMLMeta] = LinkMLMeta({'from_schema': 'https://example.org/brain/core'})

    id: str = Field(default=..., description="""Identificador interno de la entidad.""", json_schema_extra = { "linkml_meta": {'domain_of': ['Entidad']} })
    nombre: str = Field(default=..., description="""Nombre oficial de la entidad, tal como debe aparecer en las respuestas.""", json_schema_extra = { "linkml_meta": {'domain_of': ['Entidad']} })


class Documento(Entidad):
    """
    Documento, informe, presentación, contrato o especificación citado por su nombre o título.
    """
    linkml_meta: ClassVar[LinkMLMeta] = LinkMLMeta({'from_schema': 'https://example.org/brain/core'})

    autor: Optional[list[str]] = Field(default=None, description="""Persona que escribe o firma el documento.""", json_schema_extra = { "linkml_meta": {'annotations': {'cardinality': {'tag': 'cardinality', 'value': 'multi'}},
         'domain': 'Documento',
         'domain_of': ['Documento']} })
    id: str = Field(default=..., description="""Identificador interno de la entidad.""", json_schema_extra = { "linkml_meta": {'domain_of': ['Entidad']} })
    nombre: str = Field(default=..., description="""Nombre oficial de la entidad, tal como debe aparecer en las respuestas.""", json_schema_extra = { "linkml_meta": {'domain_of': ['Entidad']} })


class Evento(Entidad):
    """
    Reunión, llamada, visita o hito con fecha. Nómbralo por su asunto y fecha (p. ej. \"Reunión de seguimiento ACME 2026-11-12\").
    """
    linkml_meta: ClassVar[LinkMLMeta] = LinkMLMeta({'from_schema': 'https://example.org/brain/core'})

    fecha: Optional[date] = Field(default=None, description="""Fecha en que ocurre el evento.""", json_schema_extra = { "linkml_meta": {'annotations': {'read_by': {'tag': 'read_by',
                                     'value': 'timeline, what_changed'}},
         'domain_of': ['Evento']} })
    id: str = Field(default=..., description="""Identificador interno de la entidad.""", json_schema_extra = { "linkml_meta": {'domain_of': ['Entidad']} })
    nombre: str = Field(default=..., description="""Nombre oficial de la entidad, tal como debe aparecer en las respuestas.""", json_schema_extra = { "linkml_meta": {'domain_of': ['Entidad']} })


class Decision(Entidad):
    """
    Una decisión tomada por alguien, con lo que decide. Nómbrala por lo que decide (p. ej. \"Ampliar el piloto a tres plantas\").
    """
    linkml_meta: ClassVar[LinkMLMeta] = LinkMLMeta({'from_schema': 'https://example.org/brain/core'})

    decidida_por: Optional[list[str]] = Field(default=None, description="""Persona que toma o aprueba la decisión.""", json_schema_extra = { "linkml_meta": {'annotations': {'cardinality': {'tag': 'cardinality', 'value': 'multi'}},
         'domain': 'Decision',
         'domain_of': ['Decision']} })
    decidida_en: Optional[str] = Field(default=None, description="""Evento en el que se tomó la decisión.""", json_schema_extra = { "linkml_meta": {'annotations': {'cardinality': {'tag': 'cardinality', 'value': 'single'}},
         'domain': 'Decision',
         'domain_of': ['Decision']} })
    afecta_a: Optional[list[str]] = Field(default=None, description="""Entidad a la que afecta la decisión.""", json_schema_extra = { "linkml_meta": {'annotations': {'cardinality': {'tag': 'cardinality', 'value': 'multi'}},
         'domain': 'Decision',
         'domain_of': ['Decision']} })
    sustituye_a: Optional[str] = Field(default=None, description="""La decisión reemplaza explícitamente a otra anterior.""", json_schema_extra = { "linkml_meta": {'annotations': {'cardinality': {'tag': 'cardinality', 'value': 'single'}},
         'domain': 'Decision',
         'domain_of': ['Decision']} })
    id: str = Field(default=..., description="""Identificador interno de la entidad.""", json_schema_extra = { "linkml_meta": {'domain_of': ['Entidad']} })
    nombre: str = Field(default=..., description="""Nombre oficial de la entidad, tal como debe aparecer en las respuestas.""", json_schema_extra = { "linkml_meta": {'domain_of': ['Entidad']} })


# Model rebuild
# see https://pydantic-docs.helpmanual.io/usage/models/#rebuilding-a-model
Entidad.model_rebuild()
Persona.model_rebuild()
Organizacion.model_rebuild()
Documento.model_rebuild()
Evento.model_rebuild()
Decision.model_rebuild()
