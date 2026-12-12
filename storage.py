"""Local persistent data and conservative API spending ledger."""
import sqlite3, json, os, time, math
from pathlib import Path
from datetime import date, datetime
from contextlib import contextmanager
DATA=Path(os.getenv('SSABI_DATA_DIR') or (Path(os.getenv('LOCALAPPDATA',str(Path.home()))) / 'SSABI_SAMCHON'))
PRICES={'gpt-6-luna':(.10,.50,.01),'gpt-6.1-terra':(1,5,.05),'gpt-6.2-sol':(2,10,.10),'gpt-4o-mini':(.15,.60,.075),'gpt-4.1-mini':(.4,1.6,.1),'gpt-4.1-nano':(.1,.4,.025),'gpt-4.1':(2,8,.5),'gpt-4o':(2.5,10,1.25)}
KEYS={'jb_db','jb_fixes','jb_conf','jb_gptStats','jb_history','jb_region','jb_autoPanel','jb_gptModel_v2','jb_gptOn','jb_chatTpl','jb_chatAuto','jb_nav_rois','jb_spent','jb_budget','jb_daycap','jb_model_migrated_v3'}
@contextmanager
def connect():
    DATA.mkdir(parents=True,exist_ok=True)
    c=sqlite3.connect(DATA/'ssabi.sqlite3',timeout=10);c.execute('PRAGMA journal_mode=WAL');c.execute('CREATE TABLE IF NOT EXISTS kv(k TEXT PRIMARY KEY,v TEXT NOT NULL)');c.execute('CREATE TABLE IF NOT EXISTS usage(id INTEGER PRIMARY KEY,day TEXT,model TEXT,usd REAL,status TEXT,ms INTEGER DEFAULT 0)');c.commit()
    try:
        with c:yield c
    finally:c.close()

def snapshot():
    with connect() as c:return {k:json.loads(v) for k,v in c.execute('SELECT k,v FROM kv') if k in KEYS}

def put(k,v):
    if k not in KEYS:raise ValueError('저장 항목 오류')
    if k in ('jb_db','jb_history') and not isinstance(v,list):raise ValueError('저장 데이터 형식 오류')
    if k in ('jb_fixes','jb_conf','jb_gptStats','jb_spent','jb_nav_rois') and not isinstance(v,dict):raise ValueError('저장 데이터 형식 오류')
    if k=='jb_daycap':
        v=float(v or 0)
        if not math.isfinite(v) or v<0:raise ValueError('예산 오류')
    raw=json.dumps(v,ensure_ascii=False,allow_nan=False)
    if len(raw.encode())>12_000_000:raise ValueError('저장 크기 초과')
    with connect() as c:c.execute('INSERT INTO kv VALUES(?,?) ON CONFLICT(k) DO UPDATE SET v=excluded.v',(k,raw))

def backup():
    dest=DATA/'backups';dest.mkdir(parents=True,exist_ok=True)
    p=dest/(datetime.now().strftime('%Y%m%d-%H%M%S-%f')+'.sqlite3')
    with connect() as src:
        out=sqlite3.connect(p)
        try:src.backup(out)
        finally:out.close()
    for x in sorted(dest.glob('*.sqlite3'),reverse=True)[14:]:x.unlink()
    return p

def price(model):
    for k in sorted(PRICES,key=len,reverse=True):
        if model==k or model.startswith(k+'-'):return PRICES[k]
    raise ValueError('단가 미등록 모델: 지원 모델을 선택하세요.')

def reserve(model,text,maxout):
    a,b,_=price(model);estimate=((len(text.encode('utf-8'))+1024)*a+maxout*b)/1e6
    with connect() as c:
        c.execute('BEGIN IMMEDIATE');row=c.execute("SELECT v FROM kv WHERE k='jb_daycap'").fetchone();cap=float(json.loads(row[0])) if row else 0
        used=c.execute('SELECT COALESCE(SUM(usd),0) FROM usage WHERE day=?',(date.today().isoformat(),)).fetchone()[0]
        if cap and used+estimate>cap:raise ValueError('일일 추정 API 예산 초과: 호출 차단')
        return c.execute('INSERT INTO usage(day,model,usd,status) VALUES(?,?,?,?)',(date.today().isoformat(),model,estimate,'reserved')).lastrowid

def finish(i,model,usage,ms,status='ok'):
    with connect() as c:
        if usage:
            a,b,cachedprice=price(model);n=int(usage.get('prompt_tokens',0));cache=min(n,int((usage.get('prompt_tokens_details') or {}).get('cached_tokens',0)));out=int(usage.get('completion_tokens',0));usd=((n-cache)*a+cache*cachedprice+out*b)/1e6
            c.execute('UPDATE usage SET usd=?,status=?,ms=? WHERE id=?',(usd,status,ms,i))
        else:c.execute('UPDATE usage SET status=?,ms=? WHERE id=?',(status,ms,i))

def stats():
    with connect() as c:
        row=c.execute('SELECT COALESCE(SUM(usd),0),COUNT(*),COALESCE(AVG(CASE WHEN status=\'ok\' THEN ms END),0) FROM usage WHERE day=?',(date.today().isoformat(),)).fetchone()
        return dict(usd=row[0],calls=row[1],ms=round(row[2]))
