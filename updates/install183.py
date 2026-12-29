#!/usr/bin/env python3
"""Hash-checked v1.8.2 -> v1.8.3 patch. Does not start the bot."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import socket
import sqlite3
import tempfile
from datetime import datetime, timezone
from contextlib import closing

BASE=Path(__file__).resolve().parent


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else None


def safe(root,name):
    p=root/name
    if p.is_symlink() or not p.resolve().is_relative_to(root):
        raise SystemExit("Небезопасный путь: "+name)
    return p


REPAIRED = "65734073d615c441cc8bce8fb632ba3f60d8ff55cf6f7f9f4248e63d4f5efa06"

def repair(root, manifest):
    verify(root,manifest)
    stop_check(root)
    path=safe(root,"app/demo110.py")
    data=path.read_bytes().replace(b'and net<=0:',b'and num(t["net"])<=0:')
    if hashlib.sha256(data).hexdigest()!=REPAIRED:
        raise SystemExit("Неизвестный исходник")
    if digest(path)!=REPAIRED:
        backup=root/".update-backups"/("repair182-"+datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S-%f"))
        backup.mkdir(mode=0o700,parents=True)
        atomic_copy(path,backup/"demo110.py")
        temp=backup/"fixed.py"
        temp.write_bytes(data)
        atomic_copy(temp,path)
    print("Исправлена сверка TP в 1.8.2. Запустите прежний сервер в режиме наблюдения.")

def verify(root, manifest):
    if not (root/"start.sh").is_file() or not (root/"app/main.py").is_file():
        raise SystemExit("Не найден проект")
    for name,h in manifest.items():
        p=safe(root,name); src=safe(BASE/"payload",name)
        if p.exists() and not p.is_file() or (digest(p)!=h["before"] and not (name=="app/demo110.py" and digest(p)==REPAIRED)):
            raise SystemExit("Файл отличается от v1.8.2: "+name+"; ничего не изменено")
        if digest(src)!=h["after"]:
            raise SystemExit("Повреждён payload: "+name)


def stop_check(root):
    with socket.socket() as sock:
        sock.settimeout(1)
        if sock.connect_ex(("127.0.0.1",8000))==0:
            raise SystemExit("Сервер работает. Остановите его и проверьте отсутствие других процессов.")
    # Users may have started uvicorn on another port. This is an extra check,
    # not a substitute for checking the process list.
    proc=Path("/proc")
    if proc.exists():
        for p in proc.iterdir():
            if not p.name.isdigit():continue
            try:
                args=(p/"cmdline").read_bytes().split(b"\0")
                if any(b"uvicorn" in a or a==b"app.operations" for a in args) and (p/"cwd").resolve()==root:
                    raise SystemExit("Процесс проекта ещё работает: "+p.name)
            except (OSError,PermissionError):
                pass


def database(root):
    p=Path(os.getenv("BQA_DB","data/forecasts.sqlite"))
    return (root/p).resolve() if not p.is_absolute() else p.resolve()


def check_flat(db):
    tables={r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    if "demo_trades" in tables:
        for (raw,) in db.execute("SELECT payload FROM demo_trades"):
            if json.loads(raw).get("state")!="done":
                raise SystemExit("Есть незавершённая запись старого Demo: сначала сверка в v1.0.0")
    if "autonomous50_runs" in tables:
        row=db.execute("SELECT payload FROM autonomous50_runs ORDER BY id DESC LIMIT 1").fetchone()
        if row and json.loads(row[0])["portfolio"]["position"] is not None:
            raise SystemExit("Есть незакрытая виртуальная автономная позиция")
    if "demo110_trades" in tables:
        for (raw,) in db.execute("SELECT payload FROM demo110_trades"):
            if json.loads(raw).get("state")!="done":
                raise SystemExit("Есть незавершённая запись v1.8.2; закройте и сверьте позиции в старом интерфейсе")
    if "demo110_state" in tables:
        row=db.execute("SELECT payload FROM demo110_state WHERE id=1").fetchone()
        if row and json.loads(row[0]).get("mode") not in ("paused","off"):
            raise SystemExit("Нажмите Пауза и остановите сервер. Сохранённый mode: "+str(json.loads(row[0]).get("mode")))


def atomic_copy(src,dest):
    dest.parent.mkdir(parents=True,exist_ok=True)
    fd,temp=tempfile.mkstemp(prefix=".bqa183-",dir=dest.parent)
    os.close(fd)
    try:
        shutil.copy2(src,temp)
        os.replace(temp,dest)
    finally:
        Path(temp).unlink(missing_ok=True)


def apply(root, manifest):
    verify(root,manifest)
    stop_check(root)
    db_path=database(root)
    if not db_path.is_file():raise SystemExit("База не найдена. Проверьте BQA_DB и путь проекта.")
    backup=root/".update-backups"/("v1.8.2-"+datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S-%f"))
    backup.mkdir(mode=0o700,parents=True,exist_ok=False)
    if db_path.exists():
        try:
            with closing(sqlite3.connect(db_path.as_uri()+"?mode=ro",uri=True)) as src:
                check_flat(src)
                with closing(sqlite3.connect(backup/"forecasts.sqlite")) as dest:
                    src.backup(dest)
                    if dest.execute("PRAGMA integrity_check").fetchall()!=[("ok",)]:
                        raise SystemExit("Ошибка резервной копии SQLite")
        except (sqlite3.Error,KeyError,ValueError,TypeError) as e:
            raise SystemExit("Не удалось проверить базу: "+type(e).__name__) from None
    for name,h in manifest.items():
        if h["before"] is not None:
            atomic_copy(safe(root,name),safe(backup,name))
    changed=[]
    try:
        for name,h in manifest.items():
            atomic_copy(safe(BASE/"payload",name),safe(root,name))
            changed.append(name)
        for name,h in manifest.items():
            if digest(safe(root,name))!=h["after"]:
                raise RuntimeError("Hash mismatch: "+name)
    except BaseException:
        for name in reversed(changed):
            if manifest[name]["before"] is None:
                safe(root,name).unlink(missing_ok=True)
            else:
                atomic_copy(safe(backup,name),safe(root,name))
        raise
    print("Исходники v1.8.3 установлены; база, модели и .venv не изменены.")
    print("Резервная копия:",backup)


def main():
    p=argparse.ArgumentParser()
    p.add_argument("--root",required=True,type=Path)
    g=p.add_mutually_exclusive_group(required=True)
    g.add_argument("--check",action="store_true")
    g.add_argument("--apply",action="store_true")
    g.add_argument("--repair182",action="store_true")
    args=p.parse_args()
    root=args.root.expanduser().resolve()
    manifest=json.loads((BASE/"manifest.json").read_text())
    if args.repair182:return repair(root,manifest)
    if args.check:
        verify(root,manifest)
        print("Проверка SHA-256 OK. Исходники v1.8.2. Ничего не изменено.")
    else:
        apply(root,manifest)


if __name__=="__main__":
    main()
