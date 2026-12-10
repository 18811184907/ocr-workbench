"""Hourly original-image expiry; retained text and audit records are untouched."""
from datetime import datetime, timedelta
import threading
if __package__:
    from .db import now
    from . import audit
    from .maintenance import maintenance_lock
else:
    from db import now
    import audit
    from maintenance import maintenance_lock


def purge(db, storage, config=None):
    with maintenance_lock(db.data_dir) as acquired:
        if not acquired:
            return 0
        return _purge(db, storage, config)


def _purge(db, storage, config=None):
    deleted = 0
    current = datetime.now().astimezone()
    with db.lock:
        if config is None:
            if __package__:
                from .config import load_config
                from .runtime_settings import RuntimeSettings
            else:
                from config import load_config
                from runtime_settings import RuntimeSettings
            config = RuntimeSettings(db, load_config(environ={}))
        days = config.image_retention_days
        # Active images are deferred; filesystem deletion runs after releasing the DB lock.
        rows = db.query('''SELECT p.id,p.image_path,d.created_at,d.deleted_at FROM pages p
                          JOIN documents d ON d.id=p.document_id WHERE p.image_path IS NOT NULL
                          AND p.status NOT IN ('queued','recognizing')''')
    completed = []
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
            completed.append(row)
    if completed:
        with db.transaction():
            for row in completed:
                deleted += db.execute('UPDATE pages SET image_path=NULL,image_purged_at=? WHERE id=? AND image_path=?',
                                      (now(), row['id'], row['image_path'])).rowcount
            if deleted:
                audit.write(db, 'image_purge', detail={'deleted_count': deleted})
    return deleted


class Retention:
    def __init__(self, db, storage, config=None):
        self.db, self.storage = db, storage
        self.config = config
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
                purge(self.db, self.storage, self.config)
            except Exception:
                # Request logging owns diagnostic metadata; never log row contents.
                pass

    def stop(self):
        self.event.set()
        if self.thread:
            self.thread.join(timeout=2)
