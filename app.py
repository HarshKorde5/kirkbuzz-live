"""Run one Uvicorn process. Synchronous SQLite mutations never span an await."""
import asyncio
import hashlib
import hmac
import json
import os
import secrets
import sqlite3
import time
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import urlsplit

from fastapi import FastAPI, Request, WebSocket, HTTPException
from fastapi.responses import StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

import ai
from game import fresh, play, draw, points, BUCKETS, target

def database():
    db = sqlite3.connect(os.getenv('DB_PATH','krikbuzz.db'))
    db.row_factory = sqlite3.Row
    db.executescript("""
    PRAGMA journal_mode=WAL;
    PRAGMA foreign_keys=ON;
    CREATE TABLE IF NOT EXISTS users(
     id INTEGER PRIMARY KEY, email TEXT UNIQUE, name TEXT, salt BLOB, digest BLOB, role TEXT DEFAULT 'fan');
    CREATE TABLE IF NOT EXISTS sessions(token TEXT PRIMARY KEY, uid INTEGER REFERENCES users, expires REAL);
    CREATE TABLE IF NOT EXISTS match_state(id INTEGER PRIMARY KEY, data TEXT);
    CREATE TABLE IF NOT EXISTS balls(seq INTEGER PRIMARY KEY, cycle INTEGER, batter TEXT, bat INTEGER,
     data TEXT, line TEXT, source TEXT, retry REAL DEFAULT 0);
    CREATE INDEX IF NOT EXISTS batstats ON balls(cycle,batter);
    CREATE INDEX IF NOT EXISTS waiting ON balls(source,retry);
    CREATE TABLE IF NOT EXISTS picks(uid INTEGER REFERENCES users, cycle INTEGER, innings INTEGER,
     over_no INTEGER, bucket TEXT, points INTEGER, PRIMARY KEY(uid,cycle,innings,over_no));
    CREATE TABLE IF NOT EXISTS chat(id INTEGER PRIMARY KEY, uid INTEGER REFERENCES users, text TEXT, ts INTEGER);
    """)
    return db


clients = set()
windows = {}
hash_slots = asyncio.Semaphore(2)
model_slots = asyncio.Semaphore(3)


def one(sql, *args):
    return db.execute(sql,args).fetchone()


def state():
    row = one('SELECT data FROM match_state WHERE id=1')
    return json.loads(row[0]) if row else fresh()


def event(row):
    return dict(json.loads(row['data']), commentary=row['line'], source=row['source'])


def board():
    return [dict(r) for r in db.execute("""SELECT uid AS userId, name, SUM(points) AS points,
        SUM(points=10) AS correct FROM picks JOIN users ON users.id=picks.uid
        WHERE points>=0 GROUP BY uid ORDER BY points DESC,correct DESC,uid LIMIT 100""")]


def publish(obj):
    msg = json.dumps(obj, separators=(',',':'))
    for queue in tuple(clients):
        if queue.full():
            clients.remove(queue)
            while not queue.empty():
                queue.get_nowait()
            queue.put_nowait(None)
        else:
            queue.put_nowait(msg)


def deliver(code=None):
    with db:
        new, b = play(state(), code or draw())
        b['recordedAtMs'] = int(time.time()*1000)
        line = ai.lines(b)[0]
        db.execute('INSERT INTO balls(seq,cycle,batter,bat,data,line,source) VALUES(?,?,?,?,?,?,?)',
                   (b['seq'],b['cycle'],b['batter'],b['batRuns'],json.dumps(b),line,'rules'))
        db.execute('INSERT OR REPLACE INTO match_state VALUES(1,?)',(json.dumps(new),))
        if b['overEnded']:
            key = b['cycle'], b['innings'], b['over']
            for pick in BUCKETS:
                db.execute('''UPDATE picks SET points=? WHERE cycle=? AND innings=? AND over_no=?
                           AND bucket=? AND points IS NULL''',(points(pick,b['overRuns']),*key,pick))
            if b['inningsEnded']:
                db.execute('UPDATE picks SET points=-1 WHERE cycle=? AND innings=? AND points IS NULL',key[:2])
    b.update(commentary=line,source='rules')
    publish(b)
    if b['overEnded']:
        publish(dict(type='leaderboard',leaderboard=board(),throughSeq=b['seq']))
    return b


async def ticker():
    while True:
        await asyncio.sleep(2.5)
        try:
            deliver()
        except sqlite3.Error as e:
            print('Database error',type(e).__name__,flush=True)


async def writer():
    # Durable jobs are the rows with no accepted AI line yet.
    while True:
        row = one("SELECT * FROM balls WHERE source='rules' AND retry<=? ORDER BY seq LIMIT 1",time.time())
        if row is None:
            await asyncio.sleep(.3)
            continue
        try:
            text = await ai.commentary(event(row))
        except Exception as e:
            print('Commentary retry:',type(e).__name__,flush=True)
            with db:
                db.execute('UPDATE balls SET retry=? WHERE seq=?',(time.time()+30,row['seq']))
            await asyncio.sleep(2)
            continue
        with db:
            db.execute("UPDATE balls SET line=?,source='ai' WHERE seq=?",(text,row['seq']))
        publish(dict(type='commentary',ballSeq=row['seq'],text=text))


@asynccontextmanager
async def lifespan(app):
    global db
    db = database()
    deliver()
    tasks = [asyncio.create_task(ticker())]
    if ai.MODEL:
        tasks.append(asyncio.create_task(writer()))
    try:
        yield
    finally:
        for job in tasks:
            job.cancel()
        await asyncio.gather(*tasks,return_exceptions=True)
        db.close()


app = FastAPI(lifespan=lifespan,docs_url=None,redoc_url=None,openapi_url=None)


class Login(BaseModel):
    email: str = Field(min_length=3,max_length=200,pattern=r'^[^@\s]+@[^@\s]+\.[^@\s]+$')
    password: str = Field(min_length=8,max_length=128)


class Signup(Login):
    name: str = Field(min_length=1,max_length=36,pattern=r'\S')


class Pick(BaseModel):
    innings: int
    over: int
    bucket: str


class Chat(BaseModel):
    text: str = Field(min_length=1,max_length=300,pattern=r'\S')


class Ask(BaseModel):
    question: str = Field(min_length=1,max_length=180,pattern=r'\S')


def check(mid):
    if mid != 'demo':
        raise HTTPException(404,'Unknown match')


def throttle(key,count=5,seconds=10):
    now = time.monotonic()
    recent = [ts for ts in windows.get(key,[]) if ts>now-seconds]
    if len(recent)>=count:
        raise HTTPException(429,'Slow down and try again shortly.', headers={'Retry-After':str(int(recent[0]+seconds-now)+1)})
    windows[key] = recent+[now]


def sha(token):
    return hashlib.sha256(token.encode()).hexdigest()


def user(req):
    auth = req.headers.get('authorization','')
    row = one('''SELECT users.id,name,role FROM users JOIN sessions ON users.id=sessions.uid
                 WHERE token=? AND expires>?''',sha(auth[7:]),time.time()) if auth.lower().startswith('bearer ') else None
    if not row:
        raise HTTPException(401,'Please sign in.')
    return dict(row)


async def derive(password,salt):
    async with hash_slots:
        return await asyncio.to_thread(hashlib.scrypt,password.encode(),salt=salt,n=32768,r=8,p=3,maxmem=67108864)


def session(uid):
    token = secrets.token_urlsafe(32)
    with db:
        db.execute('DELETE FROM sessions WHERE expires<?',(time.time(),))
        db.execute('INSERT INTO sessions VALUES(?,?,?)',(sha(token),uid,time.time()+86400))
    return dict(token=token,user=dict(one('SELECT id,name,role FROM users WHERE id=?',uid)))


@app.get('/api/health')
async def health():
    return {'status':'ok'}


@app.get('/api/time')
async def clock():
    return {'ms':int(time.time()*1000)}


@app.post('/api/auth/signup')
async def signup(data:Signup,request:Request):
    throttle(('register',request.client.host),20,60)
    salt = secrets.token_bytes(16)
    digest = await derive(data.password,salt)
    try:
        with db:
            uid = db.execute('INSERT INTO users(email,name,salt,digest) VALUES(?,?,?,?)',
                (data.email.lower(),data.name.strip(),salt,digest)).lastrowid
    except sqlite3.IntegrityError:
        raise HTTPException(409,'Email already registered.')
    return session(uid)


@app.post('/api/auth/login')
async def login(data:Login,request:Request):
    throttle(('login',request.client.host),30,60)
    row = one('SELECT * FROM users WHERE email=?',data.email.lower())
    digest = await derive(data.password,row['salt'] if row else bytes(16))
    if not row or not hmac.compare_digest(digest,row['digest']):
        raise HTTPException(401,'Invalid credentials.')
    return session(row['id'])


@app.post('/api/auth/logout')
async def logout(request:Request):
    with db:
        db.execute('DELETE FROM sessions WHERE token=?',(sha(request.headers.get('authorization','')[7:]),))
    return {'ok':True}


@app.get('/api/matches')
async def matches():
    recent = [event(r) for r in db.execute('SELECT * FROM balls ORDER BY seq DESC LIMIT 32')]
    b = recent[0]
    return {'matches':[dict(id='demo',name='Mumbai vs Bengaluru',lastSeq=b['seq'],
                            score=b,innings=b['innings'],over=b['over'],nextPrediction=b['nextPrediction'],
                            recent=recent,ai=ai.MODEL or 'rules')]}


def page(cursor,high):
    return db.execute('SELECT * FROM balls WHERE seq>? AND seq<=? ORDER BY seq LIMIT 128',
                      (cursor,high)).fetchall()


@app.get('/api/matches/{mid}/balls')
async def history(mid:str,since:int=0):
    check(mid)
    if not 0 <= since < 2**63:
        raise HTTPException(400,'Invalid cursor')
    high = state()['seq']

    async def chunks():
        yield '{"balls":['
        cursor = since
        while cursor < high:
            batch = page(cursor,high)
            yield (',' if cursor>since else '') + ','.join(json.dumps(event(r)) for r in batch)
            cursor = batch[-1]['seq']
            await asyncio.sleep(0)
        yield ']}'
    return StreamingResponse(chunks(),media_type='application/json')


@app.websocket('/ws')
async def socket(ws:WebSocket,matchId:str,since:int=0):
    origin = ws.headers.get('origin')
    if matchId!='demo' or since<0 or since>state()['seq'] or (origin and urlsplit(origin).netloc!=ws.headers.get('host')):
        await ws.close(code=1008)
        return
    await ws.accept()
    queue = asyncio.Queue(maxsize=512)
    clients.add(queue)
    high = state()['seq']  # no await between registration and capturing the history boundary

    async def send():
        cursor = since
        while cursor < high:
            for row in page(cursor, high):
                await ws.send_json(event(row))
                cursor = row['seq']
            await asyncio.sleep(0)
        while True:
            msg = await queue.get()
            if msg is None:
                await ws.close(code=1013)
                return
            await asyncio.wait_for(ws.send_text(msg),5)

    async def watch():
        while True:
            item = await ws.receive()
            if item['type']=='websocket.disconnect':
                return
            await ws.close(code=1008)
            return

    tasks = [asyncio.create_task(send()),asyncio.create_task(watch())]
    try:
        await asyncio.wait(tasks,return_when=asyncio.FIRST_COMPLETED)
    finally:
        clients.discard(queue)
        for job in tasks:
            job.cancel()
        await asyncio.gather(*tasks,return_exceptions=True)


@app.post('/api/matches/{mid}/simulate')
async def simulate(mid:str,request:Request):
    check(mid)
    if user(request)['role']!='admin':
        raise HTTPException(403,'Admins only.')
    return deliver()


@app.post('/api/matches/{mid}/predictions')
async def predict(mid:str,data:Pick,request:Request):
    check(mid)
    uid = user(request)['id']
    if data.bucket not in BUCKETS:
        raise HTTPException(400,'Invalid runs bucket.')
    # Single process, no await between reading target and committing pick.
    t = target(state())
    if (data.innings,data.over)!=(t['innings'],t['over']) or request.headers.get('x-cycle',str(t['cycle']))!=str(t['cycle']):
        raise HTTPException(409,'That over is locked. Check the next over.')
    try:
        with db:
            db.execute('INSERT INTO picks VALUES(?,?,?,?,?,NULL)',(uid,t['cycle'],data.innings,data.over,data.bucket))
    except sqlite3.IntegrityError:
        raise HTTPException(409,'Your pick is already locked in.')
    return dict(t,bucket=data.bucket)


@app.get('/api/matches/{mid}/mine')
async def mine(mid:str,request:Request):
    check(mid)
    return {'picks':[dict(r) for r in db.execute('''SELECT cycle,innings,over_no AS "over",bucket,points
        FROM picks WHERE uid=? ORDER BY rowid DESC LIMIT 8''',(user(request)['id'],))]}


@app.get('/api/matches/{mid}/leaderboard')
async def leaders(mid:str):
    check(mid)
    return {'leaderboard':board()}


@app.get('/api/matches/{mid}/chat')
async def chat_history(mid:str):
    check(mid)
    return {'messages':[dict(r) for r in db.execute('''SELECT chat.id,name,text,ts FROM chat
            JOIN users ON users.id=chat.uid ORDER BY chat.id DESC LIMIT 50''')][::-1]}


@app.post('/api/matches/{mid}/chat')
async def chat(mid:str,data:Chat,request:Request):
    check(mid)
    fan = user(request)
    throttle(('chat',fan['id']))
    text = data.text.strip()
    reject = ai.blocked(text)
    if ai.MODEL and not reject:
        try:
            async with model_slots:
                reject = await ai.moderate(text)!='allow'
        except Exception:
            raise HTTPException(503,'Moderator unavailable. Message was not sent.')
    if reject:
        raise HTTPException(422,'Message blocked. Keep it respectful.')
    ts = int(time.time()*1000)
    with db:
        cid = db.execute('INSERT INTO chat(uid,text,ts) VALUES(?,?,?)',(fan['id'],text,ts)).lastrowid
    msg = dict(type='chat',id=cid,name=fan['name'],text=text,ts=ts)
    publish(msg)
    return msg


@app.post('/api/matches/{mid}/ask')
async def ask(mid:str,data:Ask,request:Request):
    check(mid)
    throttle(('ask',user(request)['id']),12,60)
    async with model_slots:
        key = await ai.intent(data.question)
    b = event(one('SELECT * FROM balls ORDER BY seq DESC LIMIT 1'))
    answer = 'I can only answer questions supported by this game’s recorded deliveries.'
    if key == 'top':
        rows = db.execute('SELECT batter,SUM(bat) AS r FROM balls WHERE cycle=? GROUP BY batter ORDER BY r DESC,batter',
                          (b['cycle'],)).fetchall()
        names = ', '.join(r['batter'] for r in rows if r['r']==rows[0]['r'])
        unit = "run" if rows[0]["r"] == 1 else "runs"
        answer = f"Top scorer in game {b['cycle']}: {names} — {rows[0]['r']} {unit}."
    elif key == 'score':
        answer = f"{b['team']} are {b['totalRuns']}/{b['wickets']} after {b['overs']} overs."
    elif key == 'rate':
        answer = f"Current run rate: {b['runRate']:.2f} per over."
    elif key == 'wickets':
        answer = f"{b['team']} have lost {b['wickets']} wickets."
    elif key == 'last':
        answer = ai.lines(b)[0]
    elif key == 'target' and b['first'] is not None:
        answer = f"Bengaluru's target is {b['first']+1}."
    elif key == 'over':
        for row in db.execute('SELECT data FROM balls WHERE cycle=? ORDER BY seq DESC',(b['cycle'],)):
            prev = json.loads(row[0])
            if prev['overEnded']:
                answer = f"Over {prev['over']} of innings {prev['innings']} produced {prev['overRuns']} runs."
                break
    return {'answer':answer}


app.mount('/',StaticFiles(directory=Path(__file__).parent/'static',html=True),name='site')
