"""Validated original page images, written atomically within the data directory."""
from datetime import datetime
import hashlib
import os
from pathlib import Path
import tempfile
import uuid
if __package__:
    from .ocr_client import ServiceError
else:
    from ocr_client import ServiceError


def validate_image(raw, mime):
    valid = {'image/png': raw.startswith(b'\x89PNG\r\n\x1a\n'),
             'image/jpeg': raw.startswith(b'\xff\xd8\xff'),
             'image/webp': len(raw) >= 12 and raw[:4] == b'RIFF' and raw[8:12] == b'WEBP'}
    if mime not in valid or not valid[mime]:
        raise ServiceError('UNSUPPORTED_TYPE', '文件头与图片类型不符或类型不支持', 415)


EXTENDED = '\\\\?\\'


def _resolve(path):
    # Windows 下多线程同时建目录时，resolve() 偶尔返回带 \\?\ 扩展前缀的路径，去掉后再比较。
    text = str(Path(path).resolve())
    if text.startswith(EXTENDED) and not text.startswith(EXTENDED + 'UNC\\'):
        text = text[len(EXTENDED):]
    return Path(text)


class Storage:
    def __init__(self, data_dir):
        self.root = Path(data_dir).resolve()
        self.images = self.root / 'images'
        self.images.mkdir(parents=True, exist_ok=True)

    def _path(self, relative):
        path = _resolve(self.root / relative)
        try:
            path.relative_to(_resolve(self.images))
        except ValueError:
            raise ValueError('图片路径不在存储目录内')
        if path == _resolve(self.images):
            raise ValueError('图片路径无效')
        return path

    def save(self, raw, mime):
        temporary, relative, sha = self.stage(raw, mime)
        try:
            self.commit(temporary, relative)
        finally:
            self.discard(temporary)
        return relative, sha

    def stage(self, raw, mime):
        validate_image(raw, mime)
        extension = {'image/jpeg': 'jpg', 'image/png': 'png', 'image/webp': 'webp'}[mime]
        relative = 'images/{}/{}.{}'.format(datetime.now().strftime('%Y/%m'), uuid.uuid4().hex, extension)
        path = self._path(relative)
        path.parent.mkdir(parents=True, exist_ok=True)
        descriptor, temporary = tempfile.mkstemp(prefix='.upload-', dir=str(path.parent))
        try:
            with os.fdopen(descriptor, 'wb') as output:
                output.write(raw)
                output.flush()
                os.fsync(output.fileno())
        except BaseException:
            self.discard(temporary)
            raise
        return temporary, relative, hashlib.sha256(raw).hexdigest()

    def commit(self, temporary, relative):
        os.replace(temporary, str(self._path(relative)))

    @staticmethod
    def discard(temporary):
        try:
            os.unlink(temporary)
        except FileNotFoundError:
            pass

    def read(self, relative):
        return self._path(relative).read_bytes()

    def delete(self, relative):
        try:
            self._path(relative).unlink()
        except FileNotFoundError:
            pass
