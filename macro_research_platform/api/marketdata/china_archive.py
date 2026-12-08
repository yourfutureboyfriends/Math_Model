"""Content-addressed source attachments; integrity does not certify source accuracy."""
import hashlib
import re
from pathlib import Path


def save(raw):
    from api.marketdata.core import PERSIST_DIR
    digest=hashlib.sha256(raw).hexdigest();folder=PERSIST_DIR/'china-attachments';target=folder/(digest+'.bin')
    try:
        folder.mkdir(parents=True,exist_ok=True)
        if not target.exists() and sum(p.stat().st_size for p in folder.glob('*.bin'))+len(raw)<=250_000_000:
            # Exclusive creation prevents concurrent partial overwrites; readers verify the hash.
            try:
                with target.open('xb') as handle:handle.write(raw)
            except FileExistsError:pass
    except OSError:pass
    return digest


def read(digest):
    if not re.fullmatch('[a-f0-9]{64}',str(digest)):raise ValueError('Invalid attachment hash')
    from api.marketdata.core import PERSIST_DIR
    candidates=[PERSIST_DIR/'china-attachments'/(digest+'.bin'),Path(__file__).resolve().parents[2]/'data/reference/china_attachments'/(digest+'.bin')]
    for path in candidates:
        try:raw=path.read_bytes()
        except OSError:continue
        if len(raw)<=10*1024*1024 and hashlib.sha256(raw).hexdigest()==digest:return raw
    raise ValueError('Pinned attachment is unavailable or its checksum does not match')
