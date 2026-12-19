# Instrucciones de extracción: core

Se añaden a las descripciones de la ontología en cada llamada al extractor.
Las verticales añaden las suyas detrás.

- Extrae solo lo que el texto afirma. No deduzcas relaciones que no estén
  escritas, aunque parezcan probables.
- Usa el nombre oficial que se te da para cada concepto conocido; si el texto
  usa un sinónimo, escribe el nombre oficial.
- Una persona se nombra con nombre y apellidos si aparecen en el texto o en el
  contexto. Nunca uses un cargo ("la directora", "el cliente") como nombre.
- Las organizaciones, sin forma jurídica ("ACME", no "ACME S.A.").
- Escribe cada hecho como una frase completa en español, aunque el texto esté
  en otro idioma.
- Fechas: si el texto da la fecha en que algo empieza o deja de ser cierto,
  úsala. Si no, no la inventes: deja que se use la fecha del documento.
- Si una relación que necesitas no está en la ontología, no la fuerces en otra
  parecida: omítela.
