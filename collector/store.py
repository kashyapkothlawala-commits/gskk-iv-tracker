"""Sync docs/data/ with the private Supabase Storage bucket 'data'.

  python collector/store.py pull   -> download (skipped when the local cache is up to date)
  python collector/store.py push   -> upload files changed since the last pull/push
  python collector/store.py put news.json   -> upload only these files (paths inside docs/data)
  python collector/store.py get result_live.json   -> download only these files (missing ones are skipped)
  python collector/store.py rm uploads/old_aio.xlsx   -> delete these files
Env: SUPABASE_URL, SUPABASE_SECRET_KEY (GitHub Secrets). Without them nothing happens,
so the site keeps working from the public docs/data folder.
"""
import glob, hashlib, json, os, sys, time
from concurrent.futures import ThreadPoolExecutor

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LOCAL = os.path.join(ROOT, 'docs', 'data')
MARK = os.path.join(ROOT, '.store_mark.json')   # {stamp, time} of the last sync (kept in the Actions cache)
BUCKET = 'data'
TYPES = {'.xlsx': 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet', '.csv': 'text/csv'}


def ctype(rel):
    return TYPES.get(os.path.splitext(rel)[1].lower(), 'application/json')


def client():
    url, key = os.environ.get('SUPABASE_URL'), os.environ.get('SUPABASE_SECRET_KEY')
    if not url or not key:
        return None
    from supabase import create_client
    return create_client(url, key).storage.from_(BUCKET)


def list_all(b, prefix=''):
    out, off = [], 0
    while True:
        items = b.list(prefix, {'limit': 1000, 'offset': off})
        for it in items:
            path = (prefix + '/' if prefix else '') + it['name']
            if it.get('id') is None:          # folder
                out += list_all(b, path)
            else:
                out.append(path)
        if len(items) < 1000:
            return out
        off += 1000


def retry(fn, *a, tries=6):
    for i in range(tries):
        try:
            return fn(*a)
        except Exception as e:
            if i == tries - 1:
                raise
            print('store: retry', a[0] if a else '', type(e).__name__)
            time.sleep(2 * (i + 1))


def remote_stamp(b):
    try:
        return json.loads(b.download('stamp.json'))['stamp']
    except Exception:
        return None


def pull():
    b = client()
    if not b:
        print('store: no Supabase secrets, using repo files'); return
    stamp = remote_stamp(b)
    if stamp and os.path.exists(MARK) and json.load(open(MARK)).get('stamp') == stamp:
        print('store: cache up to date (%s)' % stamp)
    else:
        # Excel sheets are only for download: build_sheets.py rebuilds a missing one, so they are not pulled.
        # uploads/ is the admin's own (an old Excel, the capital of Company Desk): never in the cache
        files = [p for p in retry(list_all, b) if p != 'stamp.json' and not p.endswith('.xlsx') and not p.startswith('uploads/')]
        def get(p):
            dst = os.path.join(LOCAL, p)
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            with open(dst, 'wb') as f:
                f.write(retry(b.download, p))
        with ThreadPoolExecutor(4) as ex:
            list(ex.map(get, files))
        print('store: downloaded %d files' % len(files))
    json.dump({'stamp': stamp, 'time': time.time()}, open(MARK, 'w'))


def push():
    b = client()
    if not b:
        return
    since = json.load(open(MARK))['time'] if os.path.exists(MARK) else 0
    if remote_stamp(b) is None:      # first upload: send everything
        since = 0
    files = []
    for d, _, fs in os.walk(LOCAL):
        for name in fs:
            p = os.path.join(d, name)
            if os.path.getmtime(p) > since:
                files.append(os.path.relpath(p, LOCAL).replace(os.sep, '/'))
    # files that failed last time are sent again
    pending = json.load(open(MARK)).get('pending', []) if os.path.exists(MARK) else []
    files += [p for p in pending if p not in files and os.path.exists(os.path.join(LOCAL, p))]
    # data files first and must succeed; Excel sheets (rebuilt every run) last, a failure there is retried next run
    files.sort(key=lambda p: p.endswith('.xlsx'))
    data = [p for p in files if not p.endswith('.xlsx')]
    sheets = [p for p in files if p.endswith('.xlsx')]
    with ThreadPoolExecutor(6) as ex:   # many small files: more uploads at once
        list(ex.map(upload_file, data))
    failed = []
    for rel in sheets:
        try:
            upload_file(rel)
        except Exception as e:
            print('store: could not upload', rel, type(e).__name__, '(sent again next run)')
            failed.append(rel)
    stamp = '%d' % (time.time() * 1000)
    body = {'stamp': stamp, 'f': file_versions()}
    retry(client().upload, 'stamp.json', json.dumps(body, separators=(',', ':')).encode(), {'content-type': 'application/json', 'upsert': 'true', 'cache-control': '0'})
    json.dump({'stamp': stamp, 'time': time.time(), 'pending': failed}, open(MARK, 'w'))
    print('store: uploaded %d files%s' % (len(files) - len(failed), ', %d sheets pending' % len(failed) if failed else ''))


def file_versions():
    """short content hash of the main page files and sheet files: the website keeps its saved copy of
    a file until this hash changes, so a file that did not change is not downloaded again every hour"""
    out = {}
    for p in sorted(glob.glob(os.path.join(LOCAL, '*.json')) + glob.glob(os.path.join(LOCAL, 'grid', '*.json'))):
        rel = os.path.relpath(p, LOCAL).replace(os.sep, '/')
        if rel == 'stamp.json':
            continue
        with open(p, 'rb') as f:
            out[rel] = hashlib.md5(f.read()).hexdigest()[:10]
    return out


def upload_file(rel, tries=8):
    """upload one file; a dropped connection gets a fresh client and a longer wait"""
    with open(os.path.join(LOCAL, rel), 'rb') as f:
        data = f.read()
    b = client()
    for i in range(tries):
        try:
            return b.upload(rel, data, {'content-type': ctype(rel), 'upsert': 'true', 'cache-control': '60'})
        except Exception as e:
            if i == tries - 1:
                raise
            print('store: retry', rel, type(e).__name__)
            time.sleep(min(60, 3 * (i + 1) ** 2))
            b = client()


def put(names):
    """upload single files without touching stamp.json, so the big data cache stays valid"""
    b = client()
    if not b:
        print('store: no Supabase secrets'); return False
    for rel in names:
        upload_file(rel)
    print('store: put', ', '.join(names))
    return True


def get_files(names):
    b = client()
    if not b:
        print('store: no Supabase secrets'); return
    for rel in names:
        try:
            data = retry(b.download, rel, tries=2)
        except Exception:
            print('store: not found', rel); continue
        dst = os.path.join(LOCAL, rel)
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        with open(dst, 'wb') as f:
            f.write(data)
        print('store: got', rel)


def rm(names):
    b = client()
    if b:
        retry(b.remove, list(names))
        print('store: removed', ', '.join(names))


if __name__ == '__main__':
    if sys.argv[1] == 'rm':
        rm(sys.argv[2:])
    elif sys.argv[1] == 'put':
        put(sys.argv[2:])
    elif sys.argv[1] == 'get':
        get_files(sys.argv[2:])
    else:
        {'pull': pull, 'push': push}[sys.argv[1]]()
