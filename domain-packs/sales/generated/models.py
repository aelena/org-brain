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
version = "0.3.0"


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


linkml_meta = LinkMLMeta({'default_prefix': 'cbsales',
     'default_range': 'string',
     'description': 'Extensión de core para equipos comerciales: cuentas, '
                    'oportunidades y su embudo, ofertas, contratos, productos y '
                    'competencia.',
     'id': 'https://example.org/brain/sales',
     'imports': ['linkml:types', '../core/ontology'],
     'license': 'Propietaria',
     'name': 'sales',
     'prefixes': {'cbcore': {'prefix_prefix': 'cbcore',
                             'prefix_reference': 'https://example.org/brain/core/'},
                  'cbsales': {'prefix_prefix': 'cbsales',
                              'prefix_reference': 'https://example.org/brain/sales/'},
                  'linkml': {'prefix_prefix': 'linkml',
                             'prefix_reference': 'https://w3id.org/linkml/'},
                  'ventax': {'prefix_prefix': 'ventax',
                             'prefix_reference': 'https://example.org/brain/sales/tax#'}},
     'source_file': 'domain-packs/sales/ontology.yaml',
     'title': 'Ontología de ventas'} )

class Moneda(str, Enum):
    """
    Moneda de un importe, por su código ISO 4217.
    """
    EUR = "EUR"
    """
    Euro
    """
    USD = "USD"
    """
    Dólar estadounidense
    """
    GBP = "GBP"
    """
    Libra esterlina
    """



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


class Cuenta(Organizacion):
    """
    Empresa cliente o posible cliente. Nómbrala por su nombre comercial, sin forma jurídica (p. ej. \"ACME\", no \"ACME Industrial S.A.\").
    """
    linkml_meta: ClassVar[LinkMLMeta] = LinkMLMeta({'from_schema': 'https://example.org/brain/sales'})

    en_sector: Optional[str] = Field(default=None, description="""Sector de actividad principal de la cuenta.""", json_schema_extra = { "linkml_meta": {'annotations': {'cardinality': {'tag': 'cardinality', 'value': 'single'}},
         'domain': 'Cuenta',
         'domain_of': ['Cuenta']} })
    id: str = Field(default=..., description="""Identificador interno de la entidad.""", json_schema_extra = { "linkml_meta": {'domain_of': ['Entidad']} })
    nombre: str = Field(default=..., description="""Nombre oficial de la entidad, tal como debe aparecer en las respuestas.""", json_schema_extra = { "linkml_meta": {'domain_of': ['Entidad']} })


class Competidor(Organizacion):
    """
    Empresa que compite por la misma venta.
    """
    linkml_meta: ClassVar[LinkMLMeta] = LinkMLMeta({'from_schema': 'https://example.org/brain/sales'})

    id: str = Field(default=..., description="""Identificador interno de la entidad.""", json_schema_extra = { "linkml_meta": {'domain_of': ['Entidad']} })
    nombre: str = Field(default=..., description="""Nombre oficial de la entidad, tal como debe aparecer en las respuestas.""", json_schema_extra = { "linkml_meta": {'domain_of': ['Entidad']} })


class Oportunidad(Entidad):
    """
    Posible venta a una cuenta. Nómbrala por cuenta y producto (p. ej. \"ACME - Mantenimiento 2027\").
    """
    linkml_meta: ClassVar[LinkMLMeta] = LinkMLMeta({'from_schema': 'https://example.org/brain/sales'})

    de_cuenta: Optional[str] = Field(default=None, description="""Cuenta a la que se quiere vender.""", json_schema_extra = { "linkml_meta": {'annotations': {'cardinality': {'tag': 'cardinality', 'value': 'single'}},
         'domain': 'Oportunidad',
         'domain_of': ['Oportunidad']} })
    en_etapa: Optional[str] = Field(default=None, description="""Etapa en la que está ahora la oportunidad.""", json_schema_extra = { "linkml_meta": {'annotations': {'cardinality': {'tag': 'cardinality', 'value': 'single'}},
         'domain': 'Oportunidad',
         'domain_of': ['Oportunidad']} })
    propiedad_de: Optional[str] = Field(default=None, description="""Comercial responsable de la oportunidad.""", json_schema_extra = { "linkml_meta": {'annotations': {'cardinality': {'tag': 'cardinality', 'value': 'single'}},
         'domain': 'Oportunidad',
         'domain_of': ['Oportunidad']} })
    tiene_contacto: Optional[list[str]] = Field(default=None, description="""Persona de la cuenta que interviene en la oportunidad.""", json_schema_extra = { "linkml_meta": {'annotations': {'cardinality': {'tag': 'cardinality', 'value': 'multi'}},
         'domain': 'Oportunidad',
         'domain_of': ['Oportunidad']} })
    interesada_en: Optional[list[str]] = Field(default=None, description="""Producto o servicio que se ofrece en la oportunidad.""", json_schema_extra = { "linkml_meta": {'annotations': {'cardinality': {'tag': 'cardinality', 'value': 'multi'}},
         'domain': 'Oportunidad',
         'domain_of': ['Oportunidad']} })
    compite_con: Optional[list[str]] = Field(default=None, description="""Competidor que también opta a esta venta.""", json_schema_extra = { "linkml_meta": {'annotations': {'cardinality': {'tag': 'cardinality', 'value': 'multi'}},
         'domain': 'Oportunidad',
         'domain_of': ['Oportunidad']} })
    compromiso: Optional[list[str]] = Field(default=None, description="""Una persona asume un compromiso sobre la oportunidad; el texto del hecho dice cuál y para cuándo (enviar la oferta, llamar el lunes...).""", json_schema_extra = { "linkml_meta": {'annotations': {'cardinality': {'tag': 'cardinality', 'value': 'append'}},
         'domain': 'Oportunidad',
         'domain_of': ['Oportunidad']} })
    id: str = Field(default=..., description="""Identificador interno de la entidad.""", json_schema_extra = { "linkml_meta": {'domain_of': ['Entidad']} })
    nombre: str = Field(default=..., description="""Nombre oficial de la entidad, tal como debe aparecer en las respuestas.""", json_schema_extra = { "linkml_meta": {'domain_of': ['Entidad']} })


class Etapa(Entidad):
    """
    Etapa del embudo comercial. Usa solo las etapas de la taxonomía \"Etapas del embudo\", por su nombre oficial.
    """
    linkml_meta: ClassVar[LinkMLMeta] = LinkMLMeta({'annotations': {'skos_scheme': {'tag': 'skos_scheme',
                                         'value': 'ventax:etapas'}},
         'from_schema': 'https://example.org/brain/sales'})

    id: str = Field(default=..., description="""Identificador interno de la entidad.""", json_schema_extra = { "linkml_meta": {'domain_of': ['Entidad']} })
    nombre: str = Field(default=..., description="""Nombre oficial de la entidad, tal como debe aparecer en las respuestas.""", json_schema_extra = { "linkml_meta": {'domain_of': ['Entidad']} })


class Producto(Entidad):
    """
    Producto o servicio que se vende. Usa el nombre oficial de la taxonomía de productos.
    """
    linkml_meta: ClassVar[LinkMLMeta] = LinkMLMeta({'annotations': {'skos_scheme': {'tag': 'skos_scheme',
                                         'value': 'ventax:productos'}},
         'from_schema': 'https://example.org/brain/sales'})

    id: str = Field(default=..., description="""Identificador interno de la entidad.""", json_schema_extra = { "linkml_meta": {'domain_of': ['Entidad']} })
    nombre: str = Field(default=..., description="""Nombre oficial de la entidad, tal como debe aparecer en las respuestas.""", json_schema_extra = { "linkml_meta": {'domain_of': ['Entidad']} })


class Sector(Entidad):
    """
    Sector de actividad de una cuenta, según la taxonomía de sectores.
    """
    linkml_meta: ClassVar[LinkMLMeta] = LinkMLMeta({'annotations': {'skos_scheme': {'tag': 'skos_scheme',
                                         'value': 'ventax:sectores'}},
         'from_schema': 'https://example.org/brain/sales'})

    id: str = Field(default=..., description="""Identificador interno de la entidad.""", json_schema_extra = { "linkml_meta": {'domain_of': ['Entidad']} })
    nombre: str = Field(default=..., description="""Nombre oficial de la entidad, tal como debe aparecer en las respuestas.""", json_schema_extra = { "linkml_meta": {'domain_of': ['Entidad']} })


class Oferta(Documento):
    """
    Propuesta económica enviada a una cuenta para una oportunidad. Nómbrala por su referencia si la tiene (p. ej. \"Oferta OF-2026-118\").
    """
    linkml_meta: ClassVar[LinkMLMeta] = LinkMLMeta({'from_schema': 'https://example.org/brain/sales'})

    para_oportunidad: Optional[str] = Field(default=None, description="""Oportunidad a la que responde la oferta.""", json_schema_extra = { "linkml_meta": {'annotations': {'cardinality': {'tag': 'cardinality', 'value': 'single'}},
         'domain': 'Oferta',
         'domain_of': ['Oferta']} })
    importe: Optional[Decimal] = Field(default=None, description="""Importe total de la oferta, sin impuestos.""", json_schema_extra = { "linkml_meta": {'annotations': {'read_by': {'tag': 'read_by',
                                     'value': 'agente (preguntas de importes y '
                                              'previsión)'}},
         'domain_of': ['Oferta']} })
    moneda: Optional[Moneda] = Field(default=None, description="""Moneda del importe.""", json_schema_extra = { "linkml_meta": {'annotations': {'read_by': {'tag': 'read_by', 'value': 'agente'}},
         'domain_of': ['Oferta']} })
    autor: Optional[list[str]] = Field(default=None, description="""Persona que escribe o firma el documento.""", json_schema_extra = { "linkml_meta": {'annotations': {'cardinality': {'tag': 'cardinality', 'value': 'multi'}},
         'domain': 'Documento',
         'domain_of': ['Documento']} })
    id: str = Field(default=..., description="""Identificador interno de la entidad.""", json_schema_extra = { "linkml_meta": {'domain_of': ['Entidad']} })
    nombre: str = Field(default=..., description="""Nombre oficial de la entidad, tal como debe aparecer en las respuestas.""", json_schema_extra = { "linkml_meta": {'domain_of': ['Entidad']} })


class Contrato(Documento):
    """
    Contrato firmado con una cuenta. Nómbralo por su referencia si la tiene.
    """
    linkml_meta: ClassVar[LinkMLMeta] = LinkMLMeta({'from_schema': 'https://example.org/brain/sales'})

    firmado_con: Optional[str] = Field(default=None, description="""Cuenta que firma el contrato.""", json_schema_extra = { "linkml_meta": {'annotations': {'cardinality': {'tag': 'cardinality', 'value': 'single'}},
         'domain': 'Contrato',
         'domain_of': ['Contrato']} })
    cubre: Optional[list[str]] = Field(default=None, description="""Producto o servicio incluido en el contrato.""", json_schema_extra = { "linkml_meta": {'annotations': {'cardinality': {'tag': 'cardinality', 'value': 'multi'}},
         'domain': 'Contrato',
         'domain_of': ['Contrato']} })
    fecha_fin: Optional[date] = Field(default=None, description="""Fecha en que vence el contrato.""", json_schema_extra = { "linkml_meta": {'annotations': {'read_by': {'tag': 'read_by',
                                     'value': 'agente (renovaciones)'}},
         'domain_of': ['Contrato']} })
    autor: Optional[list[str]] = Field(default=None, description="""Persona que escribe o firma el documento.""", json_schema_extra = { "linkml_meta": {'annotations': {'cardinality': {'tag': 'cardinality', 'value': 'multi'}},
         'domain': 'Documento',
         'domain_of': ['Documento']} })
    id: str = Field(default=..., description="""Identificador interno de la entidad.""", json_schema_extra = { "linkml_meta": {'domain_of': ['Entidad']} })
    nombre: str = Field(default=..., description="""Nombre oficial de la entidad, tal como debe aparecer en las respuestas.""", json_schema_extra = { "linkml_meta": {'domain_of': ['Entidad']} })


class Reunion(Evento):
    """
    Reunión, llamada o visita comercial. Nómbrala por cuenta y fecha (p. ej. \"Reunión ACME 2026-11-12\").
    """
    linkml_meta: ClassVar[LinkMLMeta] = LinkMLMeta({'from_schema': 'https://example.org/brain/sales'})

    trata_sobre: Optional[list[str]] = Field(default=None, description="""Oportunidad de la que se habla en la reunión.""", json_schema_extra = { "linkml_meta": {'annotations': {'cardinality': {'tag': 'cardinality', 'value': 'multi'}},
         'domain': 'Reunion',
         'domain_of': ['Reunion']} })
    fecha: Optional[date] = Field(default=None, description="""Fecha en que ocurre el evento.""", json_schema_extra = { "linkml_meta": {'annotations': {'read_by': {'tag': 'read_by',
                                     'value': 'timeline, what_changed'}},
         'domain_of': ['Evento']} })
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
Cuenta.model_rebuild()
Competidor.model_rebuild()
Oportunidad.model_rebuild()
Etapa.model_rebuild()
Producto.model_rebuild()
Sector.model_rebuild()
Oferta.model_rebuild()
Contrato.model_rebuild()
Reunion.model_rebuild()
