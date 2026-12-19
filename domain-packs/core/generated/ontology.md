```mermaid
erDiagram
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
Evento {
    date fecha  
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

Decision ||--|o Decision : "sustituye_a"
Decision ||--|o Evento : "decidida_en"
Decision ||--}o Entidad : "afecta_a"
Decision ||--}o Persona : "decidida_por"
Documento ||--}o Persona : "autor"
Persona ||--|o Organizacion : "pertenece_a"
Persona ||--}o Evento : "participa_en"

```

