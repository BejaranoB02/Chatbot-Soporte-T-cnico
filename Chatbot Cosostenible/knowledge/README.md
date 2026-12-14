# Documentos para Luna

Coloca **manuales aprobados, fichas y procedimientos** dentro de `documentos/`.
Formatos: PDF con texto seleccionable, TXT UTF-8 o Markdown. No se incluyen
manuales tecnicos ficticios. Los archivos se recargan cuando cambian.

Nombra cada archivo con marca, referencia y version, por ejemplo
`MARCA_REFERENCIA_manual_v1.pdf`. El contenido tambien debe indicar el modelo.
Usa documentos en espanol: la busqueda inicial es por palabras y referencias.
Un escaneo necesita OCR previo. Para comprobar la lectura:

```bash
python -m app.knowledge
```

Colocar un documento aqui equivale a aprobarlo para respuestas a clientes.
No pongas claves ni datos privados. Los documentos estan excluidos de Git;
las respuestas citan el archivo y la pagina cuando es un PDF.
