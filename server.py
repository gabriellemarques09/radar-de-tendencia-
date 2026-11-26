import os, json, sqlite3, secrets, hmac, time, re, ipaddress
from http.server import ThreadingHTTPServer, SimpleHTTPRequestHandler
from urllib.parse import urlparse, parse_qs
from pathlib import Path
from datetime import date
from http.cookies import SimpleCookie
from threading import Lock, Thread, Event

ROOT=Path(__file__).resolve().parent
DB=Path(os.getenv('RADAR_DB', str(ROOT/'radar.sqlite3')))
SESSIONS={}
ATTEMPTS={}
LOCK=Lock()

def conn():
    c=sqlite3.connect(DB, timeout=10)
    c.row_factory=sqlite3.Row
    c.execute('PRAGMA foreign_keys=ON')
    return c

with conn() as c:
    c.executescript('''
    CREATE TABLE IF NOT EXISTS themes(id INTEGER PRIMARY KEY, name TEXT NOT NULL, category TEXT NOT NULL DEFAULT '', description TEXT NOT NULL DEFAULT '', sensitive INTEGER NOT NULL DEFAULT 0);
    CREATE TABLE IF NOT EXISTS daily_rankings(day TEXT NOT NULL, theme_id INTEGER NOT NULL REFERENCES themes(id), position INTEGER NOT NULL CHECK(position BETWEEN 1 AND 10), mentions INTEGER NOT NULL DEFAULT 0 CHECK(mentions>=0), growth REAL, score REAL, finalized INTEGER NOT NULL DEFAULT 0, updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, PRIMARY KEY(day,theme_id), UNIQUE(day,position));
    CREATE TABLE IF NOT EXISTS references_manual(id INTEGER PRIMARY KEY, theme_id INTEGER NOT NULL REFERENCES themes(id), day TEXT NOT NULL, brand TEXT NOT NULL, platform TEXT NOT NULL, description TEXT NOT NULL, url TEXT NOT NULL, created_by TEXT NOT NULL, created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP);
    CREATE TABLE IF NOT EXISTS posts(id INTEGER PRIMARY KEY, theme_id INTEGER NOT NULL REFERENCES themes(id), day TEXT NOT NULL, platform TEXT NOT NULL, author TEXT, description TEXT, url TEXT, engagement INTEGER, source TEXT);
    CREATE TABLE IF NOT EXISTS audit_log(id INTEGER PRIMARY KEY, action TEXT NOT NULL, reference_id INTEGER, actor_name TEXT NOT NULL, actor_email TEXT NOT NULL, details TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP);
    ''')
    cols={r['name'] for r in c.execute('PRAGMA table_info(references_manual)')}
    if 'created_by_email' not in cols:
        c.execute('ALTER TABLE references_manual ADD COLUMN created_by_email TEXT')

def valid_day(s):
    try:return date.fromisoformat(s).isoformat()==s
    except (ValueError,TypeError):return False

def valid_url(s):
    try:
        p=urlparse(s)
        return p.scheme=='https' and bool(p.hostname) and not p.username and not p.password and len(s)<=2000 and not any(ord(ch)<32 for ch in s) and p.hostname.lower() not in ('localhost',)
    except ValueError:return False

class Handler(SimpleHTTPRequestHandler):
    def __init__(self,*a,**kw):super().__init__(*a,directory=str(ROOT),**kw)
    def end_headers(self):
        self.send_header('X-Content-Type-Options','nosniff')
        self.send_header('Referrer-Policy','no-referrer')
        self.send_header('X-Frame-Options','DENY')
        self.send_header('Content-Security-Policy',"default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; connect-src 'self'; base-uri 'none'; object-src 'none'; frame-ancestors 'none'; form-action 'self'")
        super().end_headers()
    def respond(self,status,data,headers=None):
        raw=json.dumps(data,ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header('Content-Type','application/json; charset=utf-8')
        self.send_header('Cache-Control','no-store')
        self.send_header('Content-Length',str(len(raw)))
        for k,v in (headers or {}).items():self.send_header(k,v)
        self.end_headers();self.wfile.write(raw)
    def body(self):
        size=int(self.headers.get('Content-Length','0'))
        if size<1 or size>12000:raise ValueError('Tamanho inválido')
        if self.headers.get('Content-Type','').split(';')[0].strip()!='application/json':raise ValueError('Formato inválido')
        value=json.loads(self.rfile.read(size))
        if not isinstance(value,dict):raise ValueError('JSON inválido')
        return value
    def identity(self):
        jar=SimpleCookie()
        try:jar.load(self.headers.get('Cookie',''))
        except Exception:return None
        token=jar.get('radar_session')
        if not token:return None
        with LOCK:
            record=SESSIONS.get(token.value)
            if record and record[2]>time.time():return record
        return None
    def same_origin(self):
        origin=self.headers.get('Origin')
        if not origin:return False
        p=urlparse(origin)
        return p.scheme in ('http','https') and p.netloc==self.headers.get('Host')
    def do_GET(self):
        parsed=urlparse(self.path)
        if parsed.path=='/api/me':
            person=self.identity()
            return self.respond(200,{'identified':bool(person),'name':person[0] if person else None,'email':person[1] if person else None})
        if parsed.path=='/api/collection-status':
            try:
                with conn() as c:
                    run=c.execute('SELECT finished_at,articles_new,sources_ok,sources_failed,errors FROM collection_runs ORDER BY id DESC LIMIT 1').fetchone()
                return self.respond(200,{'last_run':dict(run) if run else None})
            except sqlite3.OperationalError:return self.respond(200,{'last_run':None})
        if parsed.path=='/api/ranking':
            day=parse_qs(parsed.query).get('day',[''])[0]
            if not valid_day(day):return self.respond(400,{'error':'Data inválida'})
            with conn() as c:
                rows=c.execute('SELECT t.id,t.name,t.category,t.description AS "desc",t.sensitive,r.position,r.mentions,r.growth,r.score,r.finalized,r.updated_at FROM daily_rankings r JOIN themes t ON t.id=r.theme_id WHERE r.day=? ORDER BY r.position',(day,)).fetchall()
            return self.respond(200,{'day':day,'topics':[dict(r) for r in rows]})
        if parsed.path=='/api/detail':
            q=parse_qs(parsed.query)
            try:theme_id=int(q.get('theme_id',[''])[0]);day=q.get('day',[''])[0]
            except ValueError:return self.respond(400,{'error':'Parâmetros inválidos'})
            if theme_id<=0 or not valid_day(day):return self.respond(400,{'error':'Parâmetros inválidos'})
            with conn() as c:
                posts=[dict(x) for x in c.execute('SELECT platform,author,description,url,engagement,source FROM posts WHERE theme_id=? AND day=? ORDER BY engagement DESC',(theme_id,day))]
                refs=[dict(x) for x in c.execute('SELECT brand,platform,description,url,created_at,created_by,created_by_email FROM references_manual WHERE theme_id=? AND day=? ORDER BY created_at DESC',(theme_id,day))]
            return self.respond(200,{'posts':posts,'brands':refs})
        if parsed.path.startswith('/api/'):return self.respond(404,{'error':'Rota não encontrada'})
        if parsed.path not in ('/','/index.html'):return self.send_error(404)
        self.path='/index.html';return super().do_GET()
    def do_POST(self):
        path=urlparse(self.path).path
        if not self.same_origin():return self.respond(403,{'error':'Origem não autorizada'})
        ip=self.client_address[0]
        with LOCK:
            now=time.time();recent=[t for t in ATTEMPTS.get(ip,[]) if now-t<60]
            if len(recent)>=30:return self.respond(429,{'error':'Muitas solicitações. Tente novamente em um minuto.'})
            recent.append(now);ATTEMPTS[ip]=recent
        try:data=self.body()
        except (ValueError,json.JSONDecodeError):return self.respond(400,{'error':'JSON inválido'})
        if path=='/api/identify':
            name=str(data.get('name','')).strip();email=str(data.get('email','')).strip().lower()
            if not 2<=len(name)<=100 or not re.fullmatch(r'[^\s@]+@[^\s@]+\.[^\s@]+',email) or len(email)>254:
                return self.respond(400,{'error':'Informe nome e e-mail válidos'})
            token=secrets.token_urlsafe(32)
            with LOCK:SESSIONS[token]=(name,email,time.time()+12*3600)
            cookie=f'radar_session={token}; HttpOnly; SameSite=Strict; Path=/; Max-Age=43200'
            if self.headers.get('X-Forwarded-Proto')=='https' or os.getenv('RADAR_HTTPS')=='1':cookie+='; Secure'
            return self.respond(200,{'ok':True,'name':name}, {'Set-Cookie':cookie})
        if path=='/api/ranking':return self.respond(403,{'error':'Rankings são somente leitura para visitantes'})
        if path=='/api/reference':
            person=self.identity()
            if not person:return self.respond(401,{'error':'Informe nome e e-mail antes de adicionar referências'})
            try:
                theme_id=int(data['theme_id']);day=str(data['day']);brand=str(data['brand']).strip();platform=str(data['platform']).strip();description=str(data['description']).strip();url=str(data['url']).strip()
                if theme_id<=0 or not valid_day(day) or not 1<=len(brand)<=150 or not 1<=len(platform)<=80 or not 1<=len(description)<=1500 or not valid_url(url):raise ValueError()
                with conn() as c:
                    exists=c.execute('SELECT 1 FROM daily_rankings WHERE day=? AND theme_id=?',(day,theme_id)).fetchone()
                    if not exists:return self.respond(400,{'error':'Tema não encontrado no ranking desta data'})
                    cur=c.execute('INSERT INTO references_manual(theme_id,day,brand,platform,description,url,created_by,created_by_email) VALUES(?,?,?,?,?,?,?,?)',(theme_id,day,brand,platform,description,url,person[0],person[1]))
                    c.execute('INSERT INTO audit_log(action,reference_id,actor_name,actor_email,details) VALUES(?,?,?,?,?)',('reference_created',cur.lastrowid,person[0],person[1],json.dumps({'theme_id':theme_id,'day':day,'brand':brand,'url':url},ensure_ascii=False)))
                return self.respond(200,{'ok':True})
            except (ValueError,KeyError,TypeError,sqlite3.Error):return self.respond(400,{'error':'Referência inválida'})
        return self.respond(404,{'error':'Rota não encontrada'})

def collection_worker(stop):
    import collector
    while not stop.is_set():
        try:collector.run()
        except Exception as exc:print('Erro na coleta:',type(exc).__name__,str(exc)[:250],flush=True)
        stop.wait(3*3600)

if __name__=='__main__':
    if os.getenv('RADAR_AUTO_COLLECT','1')=='1':
        Thread(target=collection_worker,args=(Event(),),daemon=True,name='radar-news-collector').start()
    port=int(os.getenv('PORT','8000'))
    print(f'Radar: http://localhost:{port}')
    ThreadingHTTPServer((os.getenv('RADAR_BIND','127.0.0.1'),port),Handler).serve_forever()
