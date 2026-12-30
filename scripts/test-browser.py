"""使用临时端口和独立 MySQL 库运行浏览器测试。"""
import argparse
import os
import socket
import signal
import subprocess
import sys
import time
import uuid
from pathlib import Path
from urllib.error import URLError
from urllib.request import ProxyHandler, build_opener

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'backend'))
sys.path.insert(0, str(ROOT / 'backend' / 'tests'))

from sqlalchemy import create_engine
from app import db
from browser_seed import seed_browser_data


def free_port():
    with socket.socket() as probe:
        probe.bind(('127.0.0.1', 0))
        return probe.getsockname()[1]


def ready(url, process):
    opener = build_opener(ProxyHandler({}))
    for _ in range(100):
        if process.poll() is not None:
            raise RuntimeError('A QA server exited early. Inspect runtime/browser-qa logs.')
        try:
            with opener.open(url, timeout=1) as response:
                if response.status == 200:
                    return
        except (URLError, TimeoutError, ConnectionError):
            time.sleep(0.2)
    raise RuntimeError('QA server readiness timeout. Inspect runtime/browser-qa logs.')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--defer-reviews', action='store_true',
                        help='暂缓独立人工复核页用例，仍运行账号和认领审核测试')
    parser.add_argument('--preview', action='store_true', help='通过 Vite 预览已构建的 frontend/dist，运行前请先构建')
    args = parser.parse_args()
    if args.preview and not (ROOT / 'frontend/dist/index.html').is_file():
        parser.error('缺少 frontend/dist，请先执行 npm --prefix frontend run build')
    windows = sys.platform == 'win32'
    options = {'creationflags': subprocess.CREATE_NO_WINDOW} if windows else {'start_new_session': True}
    original = db.database_url()
    if original.host not in ('localhost', '127.0.0.1', '::1'):
        raise RuntimeError('浏览器测试仅允许本机 MySQL。')
    root_password = os.getenv('AASP_LOCAL_ROOT_PASSWORD')
    if not root_password:
        raise RuntimeError('Start the local MySQL with scripts/start-local.cmd -NoWeb first.')
    name = 'aasp_browser_' + uuid.uuid4().hex
    test_url = original.set(username='root', password=root_password, database=name)
    os.environ['DATABASE_URL'] = test_url.render_as_string(hide_password=False)
    runtime = ROOT / 'runtime' / 'browser-qa'
    runtime.mkdir(parents=True, exist_ok=True)
    processes, logs = [], []
    try:
        db.migrate()
        environment = {**os.environ, **seed_browser_data()}
        api_port, ui_port = free_port(), free_port()
        while ui_port == api_port:
            ui_port = free_port()
        api_url, ui_url = f'http://127.0.0.1:{api_port}', f'http://127.0.0.1:{ui_port}'
        environment.update(AASP_API_TARGET=api_url, AASP_E2E_BASE_URL=ui_url,
                           AASP_ALLOWED_ORIGINS=','.join([ui_url, api_url]), AASP_COOKIE_SECURE='false',
                           AASP_QA_OUTPUT=str(runtime))
        ui_args = ['preview'] if args.preview else ['--bypass-lock']
        commands = [
            ([sys.executable, '-m', 'uvicorn', 'app.main:app',
              '--host', '127.0.0.1', '--port', str(api_port)], ROOT / 'backend', api_url + '/api/health'),
            (['node', 'node_modules/vite/bin/vite.js', *ui_args, '--host', '127.0.0.1', '--port', str(ui_port), '--strictPort'],
             ROOT / 'frontend', ui_url),
        ]
        for index, (command, directory, url) in enumerate(commands):
            log = (runtime / f'server-{index}.log').open('w', encoding='utf-8')
            logs.append(log)
            # Vite 监听标准输入结束时会退出。后台测试交给本脚本统一回收。
            server_env = dict(environment, CI='true') if index == 1 else environment
            process = subprocess.Popen(command, cwd=directory, env=server_env, stdout=log,
                                       stderr=subprocess.STDOUT, **options)
            processes.append(process)
            ready(url, process)
        print('Browser QA uses an isolated database and temporary ports. No development accounts are changed.', flush=True)
        command = ['node', 'node_modules/@playwright/test/cli.js', 'test']
        if args.defer_reviews:
            command += ['--grep-invert', 'reviews[.]spec[.]ts']
            print('Deferred: reviews.spec.ts', flush=True)
        result = subprocess.Popen(command,
                                  cwd=ROOT / 'frontend', env=environment, **options,
                                  stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                                  encoding='utf-8', errors='replace')
        processes.append(result)
        while True:
            try:
                output, _ = result.communicate(timeout=2)
                break
            except subprocess.TimeoutExpired:
                for index, server in enumerate(processes[:2]):
                    code = server.poll()
                    if code is not None:
                        service = ('API', 'Vite')[index]
                        raise RuntimeError(f'{service} 提前退出，返回码 {code} (0x{code & 0xffffffff:08X})，见 server-{index}.log')
        print(output, end='', flush=True)
        return result.returncode
    finally:
        for process in reversed(processes):
            if process.poll() is None:
                if windows:
                    subprocess.run(['taskkill.exe', '/PID', str(process.pid), '/T', '/F'],
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **options)
                else:
                    os.killpg(process.pid, signal.SIGTERM)
                process.wait(timeout=10)
        for log in logs:
            log.close()
        db.engine().dispose()
        db.engine.cache_clear()
        db.tables.cache_clear()
        admin = create_engine(test_url.set(database=''), isolation_level='AUTOCOMMIT')
        assert name.startswith('aasp_browser_') and name.isidentifier()
        with admin.connect() as connection:
            connection.exec_driver_sql(f'DROP DATABASE IF EXISTS `{name}`')
        admin.dispose()
        os.environ['DATABASE_URL'] = original.render_as_string(hide_password=False)
        print('Browser QA servers stopped and temporary database removed.', flush=True)


if __name__ == '__main__':
    # Node's test reporter emits Unicode even when Windows selects a GBK pipe.
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    sys.stderr.reconfigure(encoding='utf-8', errors='replace')
    raise SystemExit(main())
