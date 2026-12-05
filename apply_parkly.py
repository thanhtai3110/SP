from datetime import datetime
from hashlib import sha256
import json
from pathlib import Path
import shutil
import sys

package = Path(__file__).resolve().parent
target = Path(sys.argv[1]) if len(sys.argv) == 2 else Path(r'D:\1')
manifest = json.loads((package / 'versions.json').read_text(encoding='utf-8'))
def digest(file):
    return sha256(file.read_bytes()).hexdigest() if file.is_file() else None

def install():
    changes = []
    for name, hashes in manifest.items():
        current = digest(target / name)
        if digest(package / 'files' / name) != hashes['new']:
            raise ValueError('Goi cap nhat khong day du: ' + name)
        if current == hashes['new']:
            continue
        if current != hashes['old']:
            raise ValueError('Tep goc da thay doi, chua cai dat: ' + name)
        changes.append(name)
    if not changes:
        print('Da cap nhat.')
        return
    backup = target / ('parkly-backup-' + datetime.now().strftime('%Y%m%d-%H%M%S-%f'))
    for name in changes:
        saved = backup / name
        saved.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(target / name, saved)
    touched = []
    try:
        for name in changes:
            if digest(target / name) != manifest[name]['old']:
                raise ValueError('Tep vua duoc sua: ' + name)
            touched.append(name)
            shutil.copy2(package / 'files' / name, target / name)
            if digest(target / name) != manifest[name]['new']:
                raise IOError(name)
    except Exception:
        for name in reversed(touched):
            shutil.copy2(backup / name, target / name)
        raise
    print('Da cap nhat Parkly. Ban sao luu:', backup)
if __name__ == '__main__':
    install()

