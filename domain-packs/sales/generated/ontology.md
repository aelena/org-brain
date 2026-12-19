```mermaid
erDiagram
Competidor {
    string id  
    string nombre  
}
Contrato {
    date fecha_fin  
    string id  
    string nombre  
}
Cuenta {
    string id  
    string nombre  
}
Decision {
    string id  
    string nombre  
}
Documento {
    string id  
    string nombre  
}
Entidad {
    string id  
    string nombre  
}
Etapa {
    string id  
    string nombre  
}
Evento {
    date fecha  
    string id  
    string nombre  
}
Oferta {
    decimal importe  
    Moneda moneda  
    string id  
    string nombre  
}
Oportunidad {
    string id  
    string nombre  
}
Organizacion {
    string id  
    string nombre  
}
Persona {
    string id  
    string nombre  
}
Producto {
    string id  
    string nombre  
}
Reunion {
    string id  
    date fecha  
    string nombre  
}
Sector {
    string id  
    string nombre  
}

Contrato ||--|o Cuenta : "firmado_con"
Contrato ||--}o Persona : "autor"
Contrato ||--}o Producto : "cubre"
Cuenta ||--|o Sector : "en_sector"
Decision ||--|o Decision : "sustituye_a"
Decision ||--|o Evento : "decidida_en"
Decision ||--}o Entidad : "afecta_a"
Decision ||--}o Persona : "decidida_por"
Documento ||--}o Persona : "autor"
Oferta ||--|o Oportunidad : "para_oportunidad"
Oferta ||--}o Persona : "autor"
Oportunidad ||--|o Cuenta : "de_cuenta"
Oportunidad ||--|o Etapa : "en_etapa"
Oportunidad ||--|o Persona : "propiedad_de"
Oportunidad ||--}o Competidor : "compite_con"
Oportunidad ||--}o Persona : "compromiso, tiene_contacto"
Oportunidad ||--}o Producto : "interesada_en"
Persona ||--|o Organizacion : "pertenece_a"
Persona ||--}o Evento : "participa_en"
Reunion ||--}o Oportunidad : "trata_sobre"

```

