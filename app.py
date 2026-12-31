from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from datetime import date, timedelta
from urllib.parse import urlparse, parse_qs
import csv, io, json, os, re, sqlite3

ROOT = Path(__file__).parent
CONFIG = json.loads((ROOT / 'project.json').read_text(encoding='utf-8'))
DB = ROOT / 'app.sqlite'
FIELDS = {field[0]: field for field in CONFIG['fields']}

def connect():
    db = sqlite3.connect(DB)
    db.row_factory = sqlite3.Row
    db.execute('CREATE TABLE IF NOT EXISTS records (id INTEGER PRIMARY KEY, data TEXT NOT NULL, created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)')
    return db

def validate(data):
    if not isinstance(data, dict):
        raise ValueError('Expected an object')
    result = {}
    for key, label, kind, required in CONFIG['fields']:
        value = data.get(key, '')
        if value is None:
            value = ''
        if kind == 'number':
            if value == '' and not required:
                result[key] = ''
                continue
            try:
                value = float(value)
            except (ValueError, TypeError):
                raise ValueError(label + ' must be a number')
            if not 0 <= value <= 1000000000:
                raise ValueError(label + ' must be between 0 and 1 billion')
            if key == 'focus' and not 1 <= value <= 5:
                raise ValueError('Focus must be 1–5')
            if key in ('servings', 'interval', 'quantity') and value < 1:
                raise ValueError(label + ' must be at least 1')
        else:
            value = str(value).strip()
            if required and not value:
                raise ValueError(label + ' is required')
            if len(value) > 200:
                raise ValueError(label + ' is too long')
            if kind == 'date' and value:
                try:
                    date.fromisoformat(value)
                except ValueError:
                    raise ValueError(label + ' must be a valid date')
            if kind.startswith('select:') and value not in kind[7:].split('|'):
                raise ValueError(label + ' has an invalid choice')
        result[key] = value
    return result

def all_records():
    with connect() as db:
        return [dict(id=row['id'], created_at=row['created_at'], **json.loads(row['data'])) for row in db.execute('SELECT * FROM records ORDER BY id DESC')]

def metric(kind, spec, rows):
    args = spec.split(':')
    today = date.today()
    nums = lambda key: [float(row[key]) for row in rows if row.get(key) not in ('', None)]
    if kind == 'count': return len(rows)
    if kind == 'sum': return round(sum(nums(args[0])), 2)
    if kind == 'hours': return round(sum(nums(args[0])) / 60, 1)
    if kind == 'average':
        values = nums(args[0])
        return round(sum(values) / len(values), 1) if values else 0
    if kind == 'equals': return sum(row.get(args[0]) == args[1] for row in rows)
    if kind == 'below': return sum(row.get(args[0]) not in ('', None) and float(row[args[0]]) < float(args[1]) for row in rows)
    if kind == 'unique': return len({row.get(args[0]) for row in rows if row.get(args[0])})
    if kind == 'soon': return sum(bool(row.get(args[0])) and today <= date.fromisoformat(row[args[0]]) <= today + timedelta(days=7) for row in rows)
    if kind == 'due': return sum(bool(row.get(args[0])) and date.fromisoformat(row[args[0]]) <= today for row in rows)
    if kind == 'overdue': return sum(bool(row.get(args[0])) and date.fromisoformat(row[args[0]]) < today and row.get(args[1]) != args[2] for row in rows)
    if kind == 'water': return sum(bool(row.get(args[0])) and date.fromisoformat(row[args[0]]) + timedelta(days=float(row[args[1]])) <= today for row in rows)
    if kind == 'monthly': return round(sum(float(row[args[0]]) / (12 if row[args[1]] == 'Yearly' else 1) for row in rows), 2)
    if kind == 'per_serving':
        values = [float(row[args[0]]) / float(row[args[1]]) for row in rows]
        return round(sum(values) / len(values), 2) if values else 0
    return 0

class Handler(BaseHTTPRequestHandler):
    def send_data(self, status, data, content_type='application/json'):
        body = json.dumps(data).encode() if content_type == 'application/json' else data
        self.send_response(status)
        self.send_header('Content-Type', content_type)
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def read_json(self):
        size = int(self.headers.get('Content-Length', '0'))
        if not 0 < size <= 20000:
            raise ValueError('Invalid request size')
        return json.loads(self.rfile.read(size))

    def do_GET(self):
        route = urlparse(self.path).path
        if route == '/':
            return self.send_data(200, (ROOT / 'index.html').read_bytes(), 'text/html; charset=utf-8')
        if route == '/api/config':
            return self.send_data(200, CONFIG)
        if route == '/api/records':
            return self.send_data(200, all_records())
        if route == '/api/summary':
            rows = all_records()
            return self.send_data(200, [{'label': label, 'value': metric(kind, spec, rows)} for label, kind, spec in CONFIG['metrics']])
        if route == '/api/export':
            output = io.StringIO()
            writer = csv.DictWriter(output, fieldnames=['id'] + list(FIELDS))
            writer.writeheader()
            for row in all_records():
                writer.writerow({key: row.get(key, '') for key in writer.fieldnames})
            body = output.getvalue().encode('utf-8-sig')
            self.send_response(200)
            self.send_header('Content-Type', 'text/csv; charset=utf-8')
            self.send_header('Content-Disposition', 'attachment; filename="records.csv"')
            self.send_header('Content-Length', str(len(body)))
            self.end_headers()
            return self.wfile.write(body)
        return self.send_data(404, {'error': 'Not found'})

    def do_POST(self):
        if self.path != '/api/records':
            return self.send_data(404, {'error': 'Not found'})
        try:
            data = validate(self.read_json())
            with connect() as db:
                cursor = db.execute('INSERT INTO records(data) VALUES(?)', (json.dumps(data),))
            return self.send_data(201, {'id': cursor.lastrowid, **data})
        except (ValueError, TypeError):
            return self.send_data(400, {'error': 'Please check all fields'})

    def do_PUT(self):
        match = re.fullmatch(r'/api/records/(\d+)', self.path)
        if not match:
            return self.send_data(404, {'error': 'Not found'})
        try:
            data = validate(self.read_json())
            with connect() as db:
                result = db.execute('UPDATE records SET data=? WHERE id=?', (json.dumps(data), int(match[1])))
            return self.send_data(200 if result.rowcount else 404, {'id': int(match[1]), **data} if result.rowcount else {'error': 'Not found'})
        except (ValueError, TypeError):
            return self.send_data(400, {'error': 'Please check all fields'})

    def do_DELETE(self):
        match = re.fullmatch(r'/api/records/(\d+)', self.path)
        if not match:
            return self.send_data(404, {'error': 'Not found'})
        with connect() as db:
            result = db.execute('DELETE FROM records WHERE id=?', (int(match[1]),))
        return self.send_data(200 if result.rowcount else 404, {'ok': True} if result.rowcount else {'error': 'Not found'})

if __name__ == '__main__':
    port = int(os.environ.get('PORT', '8000'))
    print('http://localhost:' + str(port))
    ThreadingHTTPServer((os.environ.get('HOST', '127.0.0.1'), port), Handler).serve_forever()
