"""Isolated PDF-to-JPEG splitter, run in a child process by server/pdf_jobs.py.

PDFium parses untrusted files, so a crash or hang here must not take the service down.
Usage:
  pdf_split.py count PDF                       -> prints {"ok":true,"page_count":N}
  pdf_split.py split PDF OUTDIR LONG MAXBYTES START
Each page is written as OUTDIR/<page_no>.jpg via a temporary name, so the parent only
ever sees complete files.  The final outcome is OUTDIR/result.json.
"""
import io
import json
import os
from pathlib import Path
import sys

if __package__:
    from . import pdf_render
else:  # pragma: no cover - started through pdf_jobs.launch_args
    from server import pdf_render

MIN_QUALITY = 50


def encode(image, max_bytes):
    """JPEG-encode an RGB image within max_bytes: lower quality first, then shrink."""
    Image = pdf_render.image_module()
    quality = 85
    while True:
        buffer = io.BytesIO()
        image.save(buffer, format='JPEG', quality=quality, optimize=True)
        data = buffer.getvalue()
        if len(data) <= max_bytes:
            return data
        if quality > MIN_QUALITY:
            quality = max(MIN_QUALITY, quality - 10)
            continue
        width, height = image.size
        if max(width, height) <= 200:
            raise ValueError('单页图片无法压缩到大小上限以内')
        image = image.resize((max(1, int(width * .8)), max(1, int(height * .8))),
                             getattr(Image, 'LANCZOS', 1))
        quality = 85


def write_atomic(path, data):
    temporary = path.with_name('.' + path.name + '.tmp')
    temporary.write_bytes(data)
    os.replace(str(temporary), str(path))


def split(pdf_path, output_dir, long_edge, max_bytes, start_page=1):
    output = Path(output_dir)
    output.mkdir(parents=True, exist_ok=True)
    done = start_page - 1
    try:
        document = pdf_render.open_document(pdf_path)
        try:
            count = len(document)
            for number in range(max(1, start_page), count + 1):
                image = pdf_render.render(document, number, long_edge)
                write_atomic(output / '{}.jpg'.format(number), encode(image, max_bytes))
                done = number
        finally:
            document.close()
        payload = dict(ok=True, page_count=count)
    except Exception as exc:  # reported to the parent, which marks the material failed
        code, message = pdf_render.classify_error(exc)
        payload = dict(ok=False, error_code=code, error_message=message, failed_page=done + 1)
    write_atomic(output / 'result.json', json.dumps(payload, ensure_ascii=False).encode('utf-8'))
    return payload


def count(pdf_path):
    try:
        document = pdf_render.open_document(pdf_path)
        try:
            return dict(ok=True, page_count=len(document))
        finally:
            document.close()
    except Exception as exc:
        code, message = pdf_render.classify_error(exc)
        return dict(ok=False, error_code=code, error_message=message)


def main(argv=None):
    args = list(sys.argv[1:] if argv is None else argv)
    if args[:1] == ['count'] and len(args) == 2:
        payload = count(args[1])
        sys.stdout.write(json.dumps(payload))  # ASCII only: the console code page varies
        return 0 if payload['ok'] else 1
    if args[:1] == ['split'] and len(args) == 6:
        payload = split(args[1], args[2], int(args[3]), int(args[4]), int(args[5]))
        return 0 if payload['ok'] else 1
    sys.stderr.write(__doc__)
    return 2


if __name__ == '__main__':
    sys.exit(main())
