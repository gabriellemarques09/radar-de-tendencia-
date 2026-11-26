"""Coleta automatizada de noticias publicas. Nenhuma metrica social e inferida."""
import calendar
import difflib
import hashlib
import html
import json
import math
import re
import sqlite3
import time
import unicodedata
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from db import conn, POSTGRES

TZ = ZoneInfo('America/Sao_Paulo')
USER_AGENT = 'RadarTendencia/1.0 (+RSS news monitoring)'
FEEDS = [
    ('Google News - Brasil', 'https://news.google.com/rss?hl=pt-BR&gl=BR&ceid=BR:pt-419'),
    ('Google News - Entretenimento', 'https://news.google.com/rss/headlines/section/topic/ENTERTAINMENT?hl=pt-BR&gl=BR&ceid=BR:pt-419'),
    ('Google News - Esportes', 'https://news.google.com/rss/headlines/section/topic/SPORTS?hl=pt-BR&gl=BR&ceid=BR:pt-419'),
    ('Google News - Tecnologia', 'https://news.google.com/rss/headlines/section/topic/TECHNOLOGY?hl=pt-BR&gl=BR&ceid=BR:pt-419'),
]
STOP = set('a o as os um uma uns umas de da do das dos e em no na nos nas para por com sem sobre que como ao aos ate entre apos mais menos hoje ontem brasil brasileira brasileiro nova novo novas novos esta este esse essa seu sua seus suas foi sao ser tem tera ter ja nao ou se um uma'.split())
SENSITIVE = ('morte','morto','assassinato','violencia','guerra','ataque','acidente','tragédia','tragedia','politica','eleicao','presidente','crime','vitima','vitimas','ferido','feridos')

def clean(s):
    return re.sub(r'\s+', ' ', html.unescape(re.sub(r'<[^>]+>', ' ', s or ''))).strip()

def normalized(s):
    s=unicodedata.normalize('NFKD', s.casefold())
    return ''.join(ch for ch in s if not unicodedata.combining(ch))

def terms(s):
    return {x for x in re.findall(r'[a-z0-9]{3,}', normalized(s)) if x not in STOP}

def headline(s):
    s=clean(s)
    # RSS Google News frequentemente acrescenta o nome do veiculo apos um hifen.
    return re.sub(r'\s+-\s+[^-]{2,65}$', '', s).strip() or s

def parse_date(s):
    try:
        dt=parsedate_to_datetime(s)
        if dt.tzinfo is None:dt=dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(TZ)
    except (TypeError,ValueError,OverflowError):return None

def get_bytes(url, max_size=3_000_000):
    req=urllib.request.Request(url, headers={'User-Agent':USER_AGENT,'Accept':'application/rss+xml, application/xml, application/json'})
    with urllib.request.urlopen(req,timeout=18) as r:
        return r.read(max_size+1)[:max_size]

def fetch_rss(source,url):
    root=ET.fromstring(get_bytes(url))
    found=[]
    for item in root.findall('.//item'):
        title=headline(item.findtext('title'))
        link=(item.findtext('link') or '').strip()
        dt=parse_date(item.findtext('pubDate'))
        if not title or not link or not dt:continue
        found.append({'title':title,'url':link,'published':dt,'source':source,'description':clean(item.findtext('description'))[:900]})
    return found

def fetch_gdelt():
    # GDELT DOC 2.0: metadados de artigos, nao contagem de posts sociais.
    params={'query':'sourcelang:portuguese','mode':'artlist','format':'json','maxrecords':'100','timespan':'1d','sort':'datedesc'}
    url='https://api.gdeltproject.org/api/v2/doc/doc?'+urllib.parse.urlencode(params)
    payload=json.loads(get_bytes(url))
    found=[]
    for a in payload.get('articles',[]):
        try:dt=datetime.strptime(a['seendate'][:14],'%Y%m%dT%H%M%S').replace(tzinfo=timezone.utc).astimezone(TZ)
        except (ValueError,KeyError):continue
        title=headline(a.get('title',''))
        link=a.get('url','')
        if title and link:found.append({'title':title,'url':link,'published':dt,'source':'GDELT','description':''})
    return found

def key_url(url):
    p=urllib.parse.urlparse(url)
    # Preserva o identificador do artigo, ignora parametros de rastreamento.
    q=urllib.parse.parse_qsl(p.query,keep_blank_values=True)
    q=[(k,v) for k,v in q if not (k.startswith('utm_') or k in ('fbclid','gclid'))]
    return urllib.parse.urlunparse((p.scheme,p.netloc.lower(),p.path,'',urllib.parse.urlencode(q),''))

def cluster_articles(articles):
    groups=[]
    for a in sorted(articles,key=lambda x:x['published']):
        tok=terms(a['title'])
        if len(tok)<2:continue
        match=None
        for g in groups:
            common=len(tok & g['tokens'])
            union=len(tok | g['tokens'])
            jacc=common/union if union else 0
            similarity=difflib.SequenceMatcher(None,normalized(a['title']),normalized(g['title'])).ratio()
            if (common>=3 and jacc>=0.42) or similarity>=0.76:
                match=g;break
        if match is None:
            groups.append({'title':a['title'],'tokens':tok,'articles':[a]})
        else:match['articles'].append(a)
    return groups

def setup():
    if POSTGRES: return
    with conn() as c:
        c.executescript('''
        CREATE TABLE IF NOT EXISTS news_articles(
          id INTEGER PRIMARY KEY, url_key TEXT UNIQUE NOT NULL, url TEXT NOT NULL,
          title TEXT NOT NULL, description TEXT NOT NULL DEFAULT '', source TEXT NOT NULL,
          published_at TEXT NOT NULL, collected_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE IF NOT EXISTS collection_runs(
          id INTEGER PRIMARY KEY, started_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
          finished_at TEXT, articles_new INTEGER NOT NULL DEFAULT 0,
          sources_ok INTEGER NOT NULL DEFAULT 0, sources_failed INTEGER NOT NULL DEFAULT 0,
          errors TEXT NOT NULL DEFAULT ''
        );
        CREATE INDEX IF NOT EXISTS idx_news_published ON news_articles(published_at);
        ''')

def classify(title):
    t=normalized(title)
    if any(w in t for w in ('jogo','futebol','campeonato','libertadores','gol ','time ','tecnico')):return 'Esportes'
    if any(w in t for w in ('cantor','cantora','show ','musica','filme','serie','ator','atriz')):return 'Entretenimento'
    if any(w in t for w in ('tecnologia','inteligencia artificial','aplicativo','celular')):return 'Tecnologia'
    if any(w in t for w in ('eleicao','governo','congresso','presidente')):return 'Política'
    return 'Notícias e cotidiano'

def rebuild_day(c,day):
    if c.execute('SELECT 1 FROM daily_rankings WHERE day=? AND finalized=1 LIMIT 1',(day,)).fetchone():return 0
    rows=c.execute('SELECT title,url,description,source,published_at FROM news_articles WHERE substr(published_at,1,10)=?',(day,)).fetchall()
    articles=[{'title':r['title'],'url':r['url'],'description':r['description'],'source':r['source'],'published':datetime.fromisoformat(r['published_at'])} for r in rows]
    groups=cluster_articles(articles)
    # Um assunto deve aparecer em pelo menos duas noticias distintas.
    groups=[g for g in groups if len(g['articles'])>=2]
    if not groups:return 0
    previous={r['name']:r['mentions'] for r in c.execute('SELECT t.name,r.mentions FROM daily_rankings r JOIN themes t ON t.id=r.theme_id WHERE r.day=?',((datetime.fromisoformat(day)-timedelta(days=1)).date().isoformat(),))}
    for g in groups:
        n=len(g['articles'])
        old=previous.get(g['title'],0)
        g['growth']=round((n-old)*100/old,1) if old else None
        g['sensitive']=int(any(x in normalized(g['title']) for x in SENSITIVE))
    maximum=max(len(g['articles']) for g in groups)
    # Sem engajamento social: score baseado SOMENTE no volume jornalistico.
    for g in groups:g['score']=round(100*math.log1p(len(g['articles']))/math.log1p(maximum),1)
    groups.sort(key=lambda g:(g['score'],len(g['articles'])),reverse=True)
    selected=groups[:10]
    # A atualizacao e transacional. Referencias manuais permanecem vinculadas ao tema.
    c.execute('DELETE FROM daily_rankings WHERE day=?',(day,))
    for position,g in enumerate(selected,1):
        title=g['title'][:250]
        existing=c.execute('SELECT id FROM themes WHERE name=?',(title,)).fetchone()
        if existing:theme_id=existing['id']
        else:
            cur=c.execute('INSERT INTO themes(name,category,description,sensitive) VALUES(?,?,?,?)',(title,classify(title),'Acontecimento identificado em notícias públicas.',g['sensitive']))
            theme_id=cur.lastrowid
        c.execute('INSERT INTO daily_rankings(day,theme_id,position,mentions,growth,score,finalized) VALUES(?,?,?,?,?,?,0)',(day,theme_id,position,len(g['articles']),g['growth'],g['score']))
        c.execute("DELETE FROM posts WHERE theme_id=? AND day=? AND source='Coleta automática de notícias'",(theme_id,day))
        for a in g['articles'][:30]:
            c.execute('INSERT INTO posts(theme_id,day,platform,author,description,url,engagement,source) VALUES(?,?,?,?,?,?,?,?)',(theme_id,day,'Notícias',a['source'],a['title'],a['url'],None,'Coleta automática de notícias'))
    return len(selected)

def run():
    setup()
    with conn() as c:run_id=c.execute('INSERT INTO collection_runs DEFAULT VALUES').lastrowid
    articles=[];errors=[];success=0
    for name,url in FEEDS:
        try:articles.extend(fetch_rss(name,url));success+=1
        except Exception as e:errors.append(f'{name}: {type(e).__name__}: {str(e)[:120]}')
    try:articles.extend(fetch_gdelt());success+=1
    except Exception as e:errors.append(f'GDELT: {type(e).__name__}: {str(e)[:120]}')
    now=datetime.now(TZ)
    inserted=0
    with conn() as c:
        for a in articles:
            if not (now-timedelta(days=2)<=a['published']<=now+timedelta(minutes=10)):continue
            if not a['url'].startswith('https://'):continue
            key=key_url(a['url'])
            cur=c.execute('INSERT OR IGNORE INTO news_articles(url_key,url,title,description,source,published_at) VALUES(?,?,?,?,?,?)',(key,a['url'],a['title'][:250],a['description'],a['source'],a['published'].isoformat()))
            inserted+=cur.rowcount
        day=now.date().isoformat()
        ranked=rebuild_day(c,day) if success else 0
        # Fechamento dos rankings de dias anteriores. Nao reescreve rankings finalizados.
        c.execute('UPDATE daily_rankings SET finalized=1 WHERE day<?',(day,))
        c.execute('UPDATE collection_runs SET finished_at=CURRENT_TIMESTAMP,articles_new=?,sources_ok=?,sources_failed=?,errors=? WHERE id=?',(inserted,success,len(errors),json.dumps(errors,ensure_ascii=False),run_id))
    result={'sources_ok':success,'sources_failed':len(errors),'articles_new':inserted,'ranking_topics':ranked,'errors':errors}
    print(json.dumps(result,ensure_ascii=False))
    return result

if __name__=='__main__':run()
