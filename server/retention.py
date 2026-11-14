"""Hourly original-image expiry; retained text and audit records are untouched."""
from datetime import datetime, timedelta
import threading
if __package__:
    from .db import now
    from . import audit
else:
    from db import now
    import audit


def purge(db, storage):
    deleted = 0
    current = datetime.now().astimezone()
    with db.transaction():
        setting = db.one('SELECT value FROM settings WHERE key=?', ('image_retention_days',))
        days = int(setting['value']) if setting else 90
        # A worker claims recognizing under the same database write lock before
        # reading the image. Defer active images so cleanup cannot win that race.
        rows = db.query('''SELECT p.id,p.image_path,d.created_at,d.deleted_at FROM pages p
                          JOIN documents d ON d.id=p.document_id WHERE p.image_path IS NOT NULL
                          AND p.status NOT IN ('queued','recognizing')''')
        for row in rows:
            expired = (datetime.fromisoformat(row['created_at']) < current - timedelta(days=days)
                       if row['created_at'] else False)
            removed = (datetime.fromisoformat(row['deleted_at']) < current - timedelta(days=7)
                       if row['deleted_at'] else False)
            if expired or removed:
                try:
                    storage.delete(row['image_path'])
                except OSError:
                    continue
                db.execute('UPDATE pages SET image_path=NULL,image_purged_at=? WHERE id=?',
                           (now(), row['id']))
                deleted += 1
        audit.write(db, 'image_purge', detail={'deleted_count': deleted})
    return deleted


class Retention:
    def __init__(self, db, storage):
        self.db, self.storage = db, storage
        self.event = threading.Event()
        self.thread = None

    def start(self):
        if self.thread is None:
            self.thread = threading.Thread(target=self._run, name='image-retention', daemon=True)
            self.thread.start()
        return self

    def _run(self):
        while not self.event.wait(3600):
            try:
                purge(self.db, self.storage)
            except Exception:
                # Request logging owns diagnostic metadata; never log row contents.
                pass

    def stop(self):
        self.event.set()
        if self.thread:
            self.thread.join(timeout=2)
