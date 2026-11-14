"""Append-only audit records. Callers supply metadata, never recognition text."""
import json
if __package__:
    from .db import now
else:
    from db import now


def write(db, action, user=None, ip='', batch_id=None, document_id=None, page_no=None, detail=None):
    user = user or {}
    with db.transaction():
        db.execute('''INSERT INTO audit_log(time,user_id,username,ip,action,batch_id,
                   document_id,page_no,detail_json) VALUES (?,?,?,?,?,?,?,?,?)''',
                   (now(), user.get('id'), user.get('username'), ip, action, batch_id,
                    document_id, page_no, json.dumps(detail or {}, ensure_ascii=False)))
