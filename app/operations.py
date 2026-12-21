"""Local Ubuntu launcher. Only the supervisor owns the lock and restart policy."""
import argparse
from contextlib import closing, suppress
from datetime import datetime, timezone
import http.client
import json
import os
from pathlib import Path
import signal
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time


def database():
    return Path(os.getenv('BQA_DB', 'data/forecasts.sqlite')).resolve()


def copies():
    return database().parent / 'backups' / database().name


def copy_checked(source, destination):
    with closing(sqlite3.connect(source.as_uri()+'?mode=ro', uri=True)) as src, \
            closing(sqlite3.connect(destination)) as dest:
        src.backup(dest, pages=256)
        if dest.execute('PRAGMA integrity_check').fetchall()!=[('ok',)]:
            raise ValueError('Повреждённая копия')
        if not dest.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name IN ('forecasts','paper_state','candles')").fetchone():
            raise ValueError('Неизвестная база')


def backup(auto=False):
    folder=copies()
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    stamp=datetime.now(timezone.utc).strftime('%Y%m%d-%H%M%S-%f')
    prefix='daily-' if auto else 'manual-'
    if auto and list(folder.glob(prefix+stamp[:8]+'-*.sqlite')):
        return
    target=folder/(prefix+stamp+'.sqlite')
    with tempfile.TemporaryDirectory(dir=folder) as temp:
        part=Path(temp)/'snapshot'
        copy_checked(database(),part)
        part.replace(target)
    if auto:
        for old in sorted(folder.glob('daily-????????-??????-??????.sqlite'))[:-7]:
            old.unlink()
    print('Сохранено',target,flush=True)
    return target


def restore(source,folder):
    from .paper import Paper, now_ms
    folder.mkdir(mode=0o700,parents=True,exist_ok=False)
    with tempfile.TemporaryDirectory(dir=folder) as tmp:
        part=Path(tmp)/'db'
        copy_checked(source.resolve(),part)
        with closing(sqlite3.connect(part)) as db,db:
            tables={r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            if 'demo_lock' in tables:
                db.execute('UPDATE demo_lock SET enabled=0')
            if 'paper_state' in tables:
                row=db.execute('SELECT payload FROM paper_state WHERE id=1').fetchone()
                if row:
                    account=Paper.decode(row[0])
                    account.control('analysis',now_ms())
                    account.analysis_status='idle'
                    db.execute('UPDATE paper_state SET rev=rev+1,payload=? WHERE id=1',(account.encode(),))
        part.replace(folder/'forecasts.sqlite')
    print('Восстановлено',folder/'forecasts.sqlite')


def healthy(pid):
    with closing(http.client.HTTPConnection('127.0.0.1',8000,timeout=4)) as conn:
        conn.request('GET','/health')
        response=conn.getresponse()
        data=json.loads(response.read(8192))
        return response.status==200 and data['pid']==pid and data['status']=='ok'


def finish(proc):
    with suppress(ProcessLookupError):
        os.killpg(proc.pid, signal.SIGTERM)
    try:
        proc.wait(timeout=10)
    except subprocess.TimeoutExpired:
        pass
    with suppress(ProcessLookupError):
        os.killpg(proc.pid,signal.SIGKILL)
    proc.wait()


def supervise():
    stop=threading.Event()
    for sig in (signal.SIGTERM,signal.SIGINT):
        signal.signal(sig,lambda *_:stop.set())
    failures=[]
    next_copy=0
    while not stop.is_set():
        proc=subprocess.Popen([sys.executable,'-m','uvicorn','app.main:app','--host','127.0.0.1',
                               '--port','8000','--no-access-log'],start_new_session=True)
        try:
            missed=0
            while not stop.wait(3 if missed==0 else 5):
                if proc.poll() is not None:
                    break
                try:
                    ok=healthy(proc.pid)
                except (OSError, http.client.HTTPException,ValueError,KeyError,TypeError):
                    ok=False
                missed=0 if ok else missed+1
                if missed>=5:
                    print('Нет ответа сервиса',flush=True)
                    break
                if ok and time.monotonic()>=next_copy:
                    try:
                        backup(auto=True)
                        next_copy=time.monotonic()+3600
                    except (OSError,sqlite3.Error,ValueError) as exc:
                        print('Ошибка копирования',exc,flush=True)
                        next_copy=time.monotonic()+300
        finally:
            finish(proc)
        if stop.is_set():
            return
        now=time.monotonic()
        failures=[x for x in failures if now-x<300]+[now]
        if len(failures)>3:
            raise SystemExit('Повторные сбои. Проверьте ошибки выше и свободен ли порт 8000.')
        print('Перезапуск сервера',len(failures),flush=True)
        stop.wait(3)


def main():
    import fcntl
    parser=argparse.ArgumentParser()
    commands=parser.add_subparsers(dest='action')
    commands.add_parser('backup')
    restore_cmd=commands.add_parser('restore')
    restore_cmd.add_argument('source',type=Path)
    restore_cmd.add_argument('folder',type=Path)
    args=parser.parse_args()
    if args.action=='backup':
        return backup()
    if args.action=='restore':
        return restore(args.source,args.folder)
    database().parent.mkdir(parents=True,exist_ok=True)
    with database().with_suffix('.lock').open('a') as lock:
        try:
            fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:
            raise SystemExit('Этот экземпляр уже запущен')
        supervise()


if __name__=='__main__':
    main()
