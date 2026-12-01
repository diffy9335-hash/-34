"""Shared MNFL data layer. All money is virtual EUR, stored as integers."""
import os, sqlite3, uuid
from datetime import date
from contextlib import contextmanager
DB_PATH=os.environ.get('MNFL_DB_PATH','mnfl_core.sqlite3')
START_RATING=60
START_BUDGET=20_000_000
@contextmanager
def db():
    c=sqlite3.connect(DB_PATH,timeout=15)
    c.row_factory=sqlite3.Row
    c.execute('PRAGMA foreign_keys=ON')
    try:
        with c: yield c
    finally: c.close()
def init():
    with db() as c:
        c.execute('PRAGMA journal_mode=WAL')
        c.executescript('''
        CREATE TABLE IF NOT EXISTS clubs(id INTEGER PRIMARY KEY,name TEXT NOT NULL,name_key TEXT UNIQUE NOT NULL,owner_id INTEGER UNIQUE NOT NULL,capacity INTEGER NOT NULL CHECK(capacity>0),balance INTEGER NOT NULL CHECK(balance>=0));
        CREATE TABLE IF NOT EXISTS players(id TEXT PRIMARY KEY,club_id INTEGER REFERENCES clubs(id),name TEXT NOT NULL,position TEXT NOT NULL,rating INTEGER NOT NULL CHECK(rating BETWEEN 50 AND 100),contract_end TEXT NOT NULL,photo_file_id TEXT,injury INTEGER DEFAULT 0 CHECK(injury>=0),suspension INTEGER DEFAULT 0 CHECK(suspension>=0),goals INTEGER DEFAULT 0,assists INTEGER DEFAULT 0,saves INTEGER DEFAULT 0,tackles INTEGER DEFAULT 0,minutes INTEGER DEFAULT 0);
        CREATE TABLE IF NOT EXISTS ledger(id INTEGER PRIMARY KEY,club_id INTEGER NOT NULL REFERENCES clubs(id),amount INTEGER NOT NULL,reason TEXT NOT NULL,created_at TEXT DEFAULT CURRENT_TIMESTAMP);
        CREATE TABLE IF NOT EXISTS audit(id INTEGER PRIMARY KEY,actor INTEGER NOT NULL,action TEXT NOT NULL,detail TEXT NOT NULL,created_at TEXT DEFAULT CURRENT_TIMESTAMP);
        ''')
def audit(c,actor,action,detail): c.execute('INSERT INTO audit(actor,action,detail) VALUES(?,?,?)',(actor,action,detail))
def create_club(actor,name,owner,capacity):
    name=name.strip(); owner=int(owner); capacity=int(capacity)
    if not 1<=len(name)<=80 or owner<=0 or not 1<=capacity<=200000: raise ValueError('Некорректное название, ID или вместимость (1–200000).')
    with db() as c:
        c.execute('BEGIN IMMEDIATE')
        if c.execute('SELECT COUNT(*) FROM clubs').fetchone()[0]>=12: raise ValueError('Все 12 мест заняты.')
        try: cid=c.execute('INSERT INTO clubs(name,name_key,owner_id,capacity,balance) VALUES(?,?,?,?,?)',(name,name.casefold(),owner,capacity,START_BUDGET)).lastrowid
        except sqlite3.IntegrityError: raise ValueError('Название клуба или ID владельца уже используется.')
        c.execute('INSERT INTO ledger(club_id,amount,reason) VALUES(?,?,?)',(cid,START_BUDGET,'Стартовый бюджет'))
        audit(c,actor,'club.create',str(cid)); return cid
def clubs():
    with db() as c:return [dict(r) for r in c.execute('SELECT * FROM clubs ORDER BY id')]
def own_club(uid):
    with db() as c:
        r=c.execute('SELECT * FROM clubs WHERE owner_id=?',(uid,)).fetchone();return dict(r) if r else None
def change_owner(actor,cid,uid):
    if int(uid)<=0:raise ValueError('ID должен быть положительным.')
    with db() as c:
        try: n=c.execute('UPDATE clubs SET owner_id=? WHERE id=?',(uid,cid)).rowcount
        except sqlite3.IntegrityError:raise ValueError('Этот владелец уже закреплён за клубом.')
        if not n:raise ValueError('Клуб не найден.')
        audit(c,actor,'club.owner',f'{cid}: {uid}')
def valid_end(s):
    try: d=date.fromisoformat(s)
    except ValueError:raise ValueError('Дата в формате ГГГГ-ММ-ДД.')
    if d<date.today():raise ValueError('Дата не может быть в прошлом.')
    return d.isoformat()
def register(uid,name,position,end,photo=None):
    name=name.strip();end=valid_end(end)
    if not 1<=len(name)<=100 or position not in ('ВР','ЗАЩ','ПЗ','НАП'):raise ValueError('Некорректное имя или позиция.')
    with db() as c:
        c.execute('BEGIN IMMEDIATE')
        club=c.execute('SELECT id FROM clubs WHERE owner_id=?',(uid,)).fetchone()
        if not club:raise ValueError('Нет доступа к клубу.')
        cid=club[0]
        if c.execute('SELECT COUNT(*) FROM players WHERE club_id=?',(cid,)).fetchone()[0]>=25:raise ValueError('Лимит: 25 игроков.')
        pid=uuid.uuid4().hex[:12]
        c.execute('INSERT INTO players(id,club_id,name,position,rating,contract_end,photo_file_id) VALUES(?,?,?,?,?,?,?)',(pid,cid,name,position,START_RATING,end,photo))
        audit(c,uid,'player.register',pid);return pid
def roster(cid):
    with db() as c:return [dict(r) for r in c.execute('SELECT * FROM players WHERE club_id=? ORDER BY position,name,id',(cid,))]
def renew(uid,pid,end):
    end=valid_end(end)
    with db() as c:
        r=c.execute('SELECT p.contract_end FROM players p JOIN clubs c ON c.id=p.club_id WHERE p.id=? AND c.owner_id=?',(pid,uid)).fetchone()
        if not r:raise ValueError('Игрок не найден в вашем клубе.')
        if end<=r[0]:raise ValueError('Новая дата должна быть позже прежней.')
        c.execute('UPDATE players SET contract_end=? WHERE id=?',(end,pid));audit(c,uid,'contract.renew',f'{pid}: {end}')
def set_rating(actor,pid,rating):
    rating=int(rating)
    if not 50<=rating<=100:raise ValueError('Рейтинг от 50 до 100.')
    with db() as c:
        if not c.execute('UPDATE players SET rating=? WHERE id=?',(rating,pid)).rowcount:raise ValueError('Игрок не найден.')
        audit(c,actor,'rating.set',f'{pid}: {rating}')
def set_health(actor,pid,injury,suspension):
    injury=int(injury);suspension=int(suspension)
    if not 0<=injury<=100 or not 0<=suspension<=100:raise ValueError('Допустимо 0–100 матчей.')
    with db() as c:
        if not c.execute('UPDATE players SET injury=?,suspension=? WHERE id=?',(injury,suspension,pid)).rowcount:raise ValueError('Игрок не найден.')
        audit(c,actor,'availability.set',f'{pid}: {injury}/{suspension}')
def finance(cid):
    with db() as c:return [dict(r) for r in c.execute('SELECT * FROM ledger WHERE club_id=? ORDER BY id DESC LIMIT 20',(cid,))]
def adjust(actor,cid,amount,reason):
    amount=int(amount);reason=reason.strip()
    if not amount or not reason:raise ValueError('Укажите сумму и основание.')
    with db() as c:
        c.execute('BEGIN IMMEDIATE')
        r=c.execute('SELECT balance FROM clubs WHERE id=?',(cid,)).fetchone()
        if not r or r[0]+amount<0:raise ValueError('Клуб не найден или недостаточно средств.')
        c.execute('UPDATE clubs SET balance=balance+? WHERE id=?',(amount,cid));c.execute('INSERT INTO ledger(club_id,amount,reason) VALUES(?,?,?)',(cid,amount,reason));audit(c,actor,'finance.adjust',f'{cid}: {amount} {reason}')
