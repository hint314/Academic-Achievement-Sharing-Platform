"""从 backend 执行 python tests/run_review_e2e.py。只允许本地 MySQL。"""
import json
import os
import subprocess
import sys
import time
from pathlib import Path
from tempfile import TemporaryDirectory
from contextlib import ExitStack

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))
from conftest import temporary_mysql_database
from app import db
from review_e2e_seed import seed, advance_pending, verify


def stop(proc):
    if proc.poll() is None:
        proc.terminate()
        proc.wait(timeout=10)


def main():
    url = db.database_url()
    if url.host not in ('localhost', '127.0.0.1', '::1'):
        raise SystemExit('仅允许本机测试库')
    output = Path(os.getenv('AASP_QA_OUTPUT', BACKEND.parent / 'frontend/test-results/review-live')).resolve()
    output.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory() as tmp, temporary_mysql_database(), ExitStack() as stack:
        folder = Path(tmp)
        data = seed(folder)
        frontend = BACKEND.parent / 'frontend'
        env = dict(os.environ, AASP_ALLOWED_ORIGINS='http://127.0.0.1:5198', AASP_COOKIE_SECURE='false')
        api = subprocess.Popen([sys.executable, '-m', 'uvicorn', 'app.main:app', '--host', '127.0.0.1',
                                '--port', '8198', '--no-access-log'], cwd=BACKEND, env=env)
        stack.callback(stop, api)
        import urllib.request
        for _ in range(100):
            if api.poll() is not None:
                raise RuntimeError('临时 API 未启动')
            try:
                with urllib.request.urlopen('http://127.0.0.1:8198/api/health', timeout=1):
                    break
            except OSError:
                time.sleep(.1)
        else:
            raise TimeoutError('临时 API 启动超时')
        env.pop('DATABASE_URL', None)
        env.pop('AASP_LOCAL_ROOT_PASSWORD', None)
        env.update(REVIEW_FIXTURE=json.dumps(data), REVIEW_SYNC=tmp, AASP_QA_OUTPUT=str(output))
        proc = subprocess.Popen(['node', 'node_modules/@playwright/test/cli.js', 'test',
                                 '--config', 'playwright.reviews-live.config.ts'], cwd=frontend, env=env)
        stack.callback(stop, proc)
        while proc.poll() is None:
            if (folder / 'advance').exists():
                (folder / 'advance').unlink()
                advance_pending(data['ids'][1])
                (folder / 'ready').touch()
            time.sleep(.1)
        if proc.returncode:
            raise SystemExit(proc.returncode)
        logs = verify(data)
        (output / 'audit.json').write_text(json.dumps(logs, indent=2), encoding='utf-8')
        print('数据库核验通过，批准、驳回各一条命令及成功审计。')


if __name__ == '__main__':
    main()
