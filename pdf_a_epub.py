#!/usr/bin/env python3
# -*- coding: utf-8 -*-

import os
import uuid
import base64
from pathlib import Path

import fitz  # PyMuPDF
from bs4 import BeautifulSoup
from ebooklib import epub


def limpiar_html(html_xhtml: str) -> str:
    """
    PyMuPDF puede generar XHTML con estilos de posicionamiento absoluto.
    Para un EPUB más fluido, simplificamos etiquetas y quitamos CSS inline pesado.
    """
    soup = BeautifulSoup(html_xhtml, "lxml")

    # Quitar estilos inline excesivos
    for tag in soup.find_all(True):
        for attr in ["style", "width", "height", "top", "left"]:
            if attr in tag.attrs:
                del tag.attrs[attr]

    # Normalizar salto de línea
    text = soup.get_text("\n")
    # Reconvertir a HTML simple con párrafos
    lines = [l.strip() for l in text.splitlines()]
    lines = [l for l in lines if l]  # quitar vacías
    paragraphs = "".join(f"<p>{l}</p>" for l in lines)
    return paragraphs or "<p></p>"


def imagenes_de_pagina(page, doc, outdir: Path):
    """
    Extrae imágenes de una página y devuelve una lista de dicts con:
    - 'id': id único para EPUB
    - 'filename': ruta en disco
    - 'mime': mime type
    """
    imgs = []
    for (xref, _, _, _, _, _, _, _) in page.get_images(full=True):
        try:
            img = doc.extract_image(xref)
            ext = img["ext"]  # e.g. 'png', 'jpeg'
            mime = f"image/{'jpeg' if ext.lower() in ['jpg', 'jpeg'] else ext.lower()}"
            img_bytes = img["image"]
            name = f"img_{uuid.uuid4().hex[:8]}.{ext}"
            img_path = outdir / name
            img_path.write_bytes(img_bytes)
            imgs.append({
                "id": f"img_{uuid.uuid4().hex}",
                "filename": str(img_path),
                "mime": mime,
                "name": name
            })
        except Exception:
            # Si una imagen falla, continúo con las demás
            continue
    return imgs


def crear_capitulo_html(page_num: int, html_body: str, image_names):
    """
    Genera el contenido HTML de un capítulo (una página del PDF),
    colocando el texto y, si hay, un bloque con las imágenes extraídas.
    """
    img_block = ""
    if image_names:
        imgs_html = "".join(
            f'<figure><img alt="img p{page_num}" src="{name}" /></figure>'
            for name in image_names
        )
        img_block = f"<section><h3>Imágenes de la página</h3>{imgs_html}</section>"

    html = f"""<?xml version="1.0" encoding="utf-8"?>
<html xmlns="http://www.w3.org/1999/xhtml" lang="es">
<head>
  <meta charset="utf-8"/>
  <title>Página {page_num}</title>
</head>
<body>
  <h2>Página {page_num}</h2>
  <section>{html_body}</section>
  {img_block}
</body>
</html>
"""
    return html


def pdf_a_epub(pdf_path: str, salida_epub: str = None, titulo: str = None, autor: str = "Conversión Python"):
    pdf_path = Path(pdf_path).resolve()
    if not pdf_path.exists():
        raise FileNotFoundError(f"No existe el archivo: {pdf_path}")

    if salida_epub is None:
        salida_epub = pdf_path.with_suffix(".epub")
    else:
        salida_epub = Path(salida_epub).resolve()

    if titulo is None:
        titulo = pdf_path.stem

    trabajo_dir = salida_epub.parent / f".tmp_epub_{uuid.uuid4().hex[:8]}"
    trabajo_dir.mkdir(parents=True, exist_ok=True)
    img_dir = trabajo_dir / "images"
    img_dir.mkdir(exist_ok=True)

    # Abrir PDF
    doc = fitz.open(pdf_path.as_posix())

    # Crear libro EPUB
    book = epub.EpubBook()
    book.set_identifier(str(uuid.uuid4()))
    book.set_title(titulo)
    book.set_language("es")
    book.add_author(autor)

    # Hojas de estilo simples para legibilidad
    css = epub.EpubItem(
        uid="style_nav",
        file_name="style/style.css",
        media_type="text/css",
        content=b"""
        body { font-family: sans-serif; line-height: 1.5; }
        h1, h2, h3 { margin: 0.6em 0 0.3em; }
        p { margin: 0.4em 0; }
        figure { margin: 0.5em 0; text-align: center; }
        img { max-width: 100%; height: auto; }
        """
    )
    book.add_item(css)

    spine = ['nav']  # índice de lectura
    toc = []

    # Procesar páginas -> capítulos
    chapters = []
    for i, page in enumerate(doc, start=1):
        # 1) Texto como XHTML y limpieza a HTML simple
        xhtml = page.get_text("xhtml")  # más estructurado que "text"
        html_body = limpiar_html(xhtml)

        # 2) Extraer imágenes y agregarlas al EPUB (como recursos)
        imgs = imagenes_de_pagina(page, doc, img_dir)
        image_names = []
        for im in imgs:
            # Adjuntar cada imagen como recurso del EPUB
            img_item = epub.EpubItem(
                uid=im['id'],
                file_name=f"images/{im['name']}",
                media_type=im['mime'],
                content=Path(im['filename']).read_bytes()
            )
            book.add_item(img_item)
            image_names.append(f"images/{im['name']}")

        # 3) Crear capítulo (XHTML válido)
        chapter_html = crear_capitulo_html(i, html_body, image_names)
        cfile = f"chap_{i:04d}.xhtml"
        chapter = epub.EpubItem(
            uid=f"chap_{i:04d}",
            file_name=cfile,
            media_type="application/xhtml+xml",
            content=chapter_html.encode("utf-8")
        )
        book.add_item(chapter)
        chapters.append(chapter)

        # TOC y spine
        toc.append(epub.Link(cfile, f"Página {i}", f"chap_{i:04d}"))
        spine.append(chapter)

    # Tabla de contenidos y navegación
    book.toc = tuple(toc)
    book.spine = spine
    book.add_item(epub.EpubNcx())
    book.add_item(epub.EpubNav())

    # Agregar CSS al libro
    book.add_item(css)

    # Guardar
    epub.write_epub(salida_epub.as_posix(), book, {})

    # Limpieza mínima de temporales
    try:
        for f in img_dir.glob("*"):
            f.unlink()
        img_dir.rmdir()
        trabajo_dir.rmdir()
    except Exception:
        pass

    print(f"EPUB generado: {salida_epub}")


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser(description="Convierte un PDF a EPUB (texto + imágenes) usando PyMuPDF y EbookLib.")
    ap.add_argument("pdf", help="Ruta al PDF de entrada")
    ap.add_argument("-o", "--output", help="Ruta del EPUB de salida (opcional)")
    ap.add_argument("-t", "--title", help="Título del libro (opcional)")
    ap.add_argument("-a", "--author", help="Autor (opcional)", default="Conversión Python")
    args = ap.parse_args()

    pdf_a_epub(args.pdf, args.output, args.title, args.author)
