"""由 ECS 拉取主线。控制脚本独立安装，不从待发布版本加载。"""
import argparse
from http.client import IncompleteRead
import hashlib
import json
import os
from pathlib import Path
import re
import socket
import subprocess
import tempfile
import time
from urllib.error import HTTPError, URLError
from urllib.request import urlopen

REPO = 'hint314/Academic-Achievement-Sharing-Platform'
CI = 'actions/workflows/454662175'
WORKFLOW = '9e2eba9cb4117cc0b2f816c6dbdc501a579fc299'
ROOT = Path('/opt/aasp')
CURRENT = ROOT / 'current'


def api(path):
    if os.environ.get('AASP_CD_USE_GH') == '1':
        return json.loads(subprocess.check_output(
            ['gh', 'api', f'repos/{REPO}/{path}'], timeout=30))
    with urlopen(f'https://api.github.com/repos/{REPO}/{path}', timeout=20) as r:
        return json.load(r)


def eligible(sha):
    runs = api(f'{CI}/runs?event=push&branch=main&head_sha={sha}&per_page=1')['workflow_runs']
    if not runs:
        return False
    run = runs[0]
    return (run['head_sha'] == sha and run['event'] == 'push' and
            run['head_branch'] == 'main' and run['conclusion'] == 'success' and
            run['path'] == '.github/workflows/verify.yml' and
            run['head_repository']['full_name'] == REPO)


CACHE = Path('/var/lib/aasp-cd')
CONTROL = Path('/opt/aasp-cd')
USER = 'aasp-cd'
FETCH_LIMIT = ['runuser', '-u', USER, '--', 'timeout', '-k', '3s', '35s']


def git(*args, attempt=0):
    repo = ['git', '-C', str(CACHE / 'source.git')]
    cmd = ['runuser', '-u', USER, '--'] + repo
    if args[0] == 'sync-main':
        # 仅复用与本次 GitHub 主线及 CI 完全一致的提交，后续仍检查版本和祖先。
        cached = subprocess.run(cmd + ['rev-parse','--verify','--quiet','refs/heads/main^{commit}'],
                                capture_output=True, text=True, timeout=10)
        if cached.returncode == 0 and cached.stdout.strip() == args[1]:
            print('复用已核实主线', args[1])
            return ''
        args = ('fetch', '--quiet', '--no-tags', f'https://github.com/{REPO}.git',
                'refs/heads/main:refs/heads/main')
    if args[0] == 'fetch':
        # 限制整组 Git 子进程的等待时间，给同一轮的兼容模式留出时间。
        mode = ([], ['-c', 'http.version=HTTP/1.1'],
                ['-c', 'http.version=HTTP/1.1', '-c', 'protocol.version=0'])[attempt]
        cmd = FETCH_LIMIT + repo
        cmd += ['-c', 'http.lowSpeedLimit=1', '-c', 'http.lowSpeedTime=15', *mode]
        print('抓取主线', attempt + 1, ('默认', 'HTTP/1.1', 'HTTP/1.1 Git v0')[attempt])
        return subprocess.check_output(cmd + list(args), text=True, timeout=45,
                                       stderr=subprocess.PIPE).strip()
    return subprocess.check_output(cmd + list(args), text=True, timeout=240).strip()


def transient(exc):
    if isinstance(exc, HTTPError):
        return exc.code in (408, 500, 502, 503, 504) and not (exc.headers or {}).get('Retry-After')
    if isinstance(exc, URLError):
        exc = exc.reason
    if isinstance(exc, socket.gaierror):
        return exc.errno == socket.EAI_AGAIN
    if isinstance(exc, subprocess.CalledProcessError):
        message = (exc.stderr or '').lower()
        if any(term in message for term in ('certificate', 'authentication', 'permission denied',
                                             'error: 401', 'error: 403', 'error: 429', 'rate limit')):
            return False
        if exc.returncode == 124 and isinstance(exc.cmd, list) and exc.cmd[:len(FETCH_LIMIT)] == FETCH_LIMIT:
            return True
        if exc.returncode != 128:
            return False
        status = re.search(r'(?:returned error: |http code |http )([45][0-9]{2})\b', message)
        if status:
            return status.group(1) in ('408', '502', '503', '504')
        return any(token in message for token in (
            'expected flush after ref listing', 'connection reset', 'early eof',
            'gnutls recv error (-110)', 'gnutls_handshake() failed: the tls connection was non-properly terminated',
            'could not resolve host: github.com', 'failed to connect to github.com',
            'operation too slow', 'http/2 stream', 'curl 92', 'curl 28', 'empty reply from server',
            'operation timed out'))
    return isinstance(exc, (TimeoutError, ConnectionResetError, ConnectionAbortedError, IncompleteRead))


def preflight_read(operation, *args):
    # 只在构建前重试网络读取，切换和恢复阶段仍然立即处理失败。
    budget = 120 if operation is git else 60
    started = time.monotonic()
    for attempt, delay in enumerate((2, 5, 0)):
        try:
            if operation is git and attempt:
                return operation(*args, attempt=attempt)
            return operation(*args)
        except (OSError, IncompleteRead, subprocess.CalledProcessError) as exc:
            if not delay or not transient(exc) or time.monotonic() - started + delay >= budget:
                if isinstance(exc, subprocess.CalledProcessError):
                    print('Git 抓取失败', exc.returncode, '可重试网络错误', transient(exc))
                raise
            reason = type(exc).__name__
            if isinstance(exc, subprocess.CalledProcessError):
                reason = 'Git 抓取超时' if exc.returncode == 124 else 'Git 传输中断'
            print('发布预检网络异常', reason, delay, '秒后重试')
            time.sleep(delay)
            if release_blocked():
                raise RuntimeError('发布已暂停或待恢复') from exc


def validate(previous, sha):
    git('merge-base', '--is-ancestor', previous, sha)
    if git('rev-parse', sha + ':.github/workflows/verify.yml') != WORKFLOW:
        raise RuntimeError('CI 配置已变化，需复核')
    if git('diff', '--name-only', previous, sha, '--', 'backend/migrations',
           'backend/requirements.txt'):
        raise RuntimeError('需人工确认数据库迁移或依赖变更')


def copy_tree(src, dst):
    import shutil
    if src.is_symlink() or not src.is_dir():
        raise RuntimeError('发布目录无效')
    dst.mkdir(mode=0o755)
    for item in src.iterdir():
        if item.is_symlink():
            raise RuntimeError('不接受符号链接')
        target = dst / item.name
        if item.is_dir():
            copy_tree(item, target)
        elif item.is_file() and item.stat().st_nlink == 1:
            shutil.copyfile(item, target)
            target.chmod(0o755 if item.stat().st_mode & 0o111 else 0o644)
        else:
            raise RuntimeError('不接受特殊文件或硬链接')


def build(sha, release):
    import shutil
    with tempfile.TemporaryDirectory(dir=CACHE) as tmp:
        work = Path(tmp)
        shutil.chown(work, USER, USER)
        git('archive', '-o', str(work / 'source.tar'), sha, 'frontend', 'backend', 'scripts')
        subprocess.run(['runuser', '-u', USER, '--', 'tar', '-xf', 'source.tar'],
                       cwd=work, check=True)
        for name in ('backend', 'scripts'):
            copy_tree(work / name, release / name)
        # 构建进程只允许写入临时工作区，不能修改正式版本和控制脚本。
        subprocess.run(['systemd-run', '--wait', '--pipe', '--collect', '--quiet',
                        '--uid=' + USER, '--working-directory=' + tmp,
                        '-p', 'ProtectSystem=strict', '-p', 'ProtectHome=yes',
                        '-p', 'NoNewPrivileges=yes', '-p', 'PrivateTmp=yes',
                        '-p', 'ReadWritePaths=' + tmp, '-p', 'MemoryMax=3G',
                        '-p', 'CPUQuota=150%', '-p', 'RuntimeMaxSec=900',
                        '/bin/bash', str(CONTROL / 'build.sh')], check=True)
        if (work / 'frontend').is_symlink():
            raise RuntimeError('构建目录被替换')
        copy_tree(work / 'frontend/dist', release / 'web')
        if not (release / 'web/index.html').stat().st_size:
            raise RuntimeError('缺少前端入口')
        (release / 'runtime').symlink_to('/var/lib/aasp/runtime')
        release.chmod(0o755)


def healthy(target):
    with urlopen('http://127.0.0.1:8000/api/health', timeout=3) as r:
        data = json.load(r)
    with urlopen('http://127.0.0.1:8080/', timeout=3) as r:
        page = r.read()
    pid = subprocess.check_output(['systemctl', 'show', 'aasp-api', '-p', 'MainPID',
                                   '--value'], text=True).strip()
    return (data.get('status') == 'ok' and data.get('service') == 'AASP' and
            page == (target / 'web/index.html').read_bytes() and
            Path('/proc', pid, 'cwd').resolve() == target / 'backend')


def activate(target):
    with tempfile.TemporaryDirectory(dir=ROOT) as tmp:
        link = Path(tmp) / 'current'
        link.symlink_to(target)
        os.replace(link, CURRENT)
    subprocess.run(['systemctl', 'restart', 'aasp-api.service'], check=True, timeout=100)
    for _ in range(15):
        try:
            if healthy(target) and probe(8000):
                return
        except (OSError, ValueError, subprocess.SubprocessError):
            pass
        time.sleep(2)
    raise RuntimeError('前后端健康检查未通过')


def switch(old, new):
    try:
        activate(new)
    except Exception:
        print('上线失败，尝试回退', old)
        activate(old)
        raise


CANDIDATE = 'aasp-cd-candidate.service'
PROXY_FILES = (Path('/etc/nginx/sites-available/aasp'), Path('/etc/nginx/conf.d/aasp-guest.conf'))
PRIMARY = b'proxy_pass http://127.0.0.1:8000;'
STAGED = b'proxy_pass http://127.0.0.1:18002;'


def probe(port):
    # 首次请求必须经过表结构加载和真实分类查询，健康接口本身只执行 SELECT 1。
    base = f'http://127.0.0.1:{port}/api/'
    with urlopen(base + 'health', timeout=3) as r:
        health = json.load(r)
    with urlopen(base + 'achievements?achievement_type=paper&page_size=1', timeout=3) as r:
        page = json.load(r)
    return (health.get('status') == 'ok' and health.get('service') == 'AASP'
            and page['total'] >= 1 and len(page['items']) == 1
            and page['items'][0]['achievement_type'] == 'paper')


def wait_candidate(target):
    for _ in range(45):
        pid = subprocess.check_output(['systemctl', 'show', CANDIDATE, '-p', 'MainPID',
                                       '--value'], text=True).strip()
        if not pid.isdigit() or int(pid) < 1:
            raise RuntimeError('候选服务已退出')
        if Path('/proc', pid, 'cwd').resolve() == target / 'backend':
            try:
                if probe(18002):
                    return
            except OSError as exc:
                if not isinstance(getattr(exc, 'reason', None), ConnectionRefusedError):
                    raise
        time.sleep(1)
    raise RuntimeError('候选预热超时')


def route(configs, temporary):
    for path, data in configs.items():
        current = path.read_bytes()
        if current not in (data, data.replace(PRIMARY, STAGED)):
            raise RuntimeError('代理配置被并发修改，停止覆盖')
        with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
            f.write(data.replace(PRIMARY, STAGED) if temporary else data)
            os.fchmod(f.fileno(), path.stat().st_mode & 0o777)
        os.replace(f.name, path)
    subprocess.run(['nginx', '-t'], check=True, timeout=10)
    subprocess.run(['systemctl', 'reload', 'nginx'], check=True, timeout=20)


def drain(port):
    # 等旧工作进程及已建立连接退完，再停止上游。
    time.sleep(2)
    for _ in range(60):
        active = subprocess.check_output(['ss', '-Hnt', 'state', 'established',
                                          f'sport = :{port}'])
        workers = subprocess.run(['pgrep', '-f', '^nginx: worker process is shutting down'],
                                 stdout=subprocess.DEVNULL)
        if not active.strip() and workers.returncode == 1:
            return
        time.sleep(1)
    raise RuntimeError('上游仍有活跃请求')


def private_json(name):
    import stat
    path = CONTROL / name
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_uid != 0 or info.st_mode & 0o077:
        raise RuntimeError('控制文件须为 root 私有普通文件')
    return json.loads(path.read_bytes())


def release_blocked():
    return (CONTROL / 'paused').exists() or (CONTROL / 'pending').exists()


def checked_main(head):
    branch = api('branches/main')
    return branch['commit']['sha'] == head and eligible(head)


def guest_policy():
    data = PROXY_FILES[-1].read_text()
    # 配置检查保留限流和本地上游约束，实际授权由匿名 HTTPS 请求验证。
    server = re.sub(r'#.*', '', data).rsplit('server {', 1)[-1]
    required = ('location ^~ /api/', 'location / {', 'limit_req zone=aasp_guest ',
                'limit_req zone=aasp_all_api ', PRIMARY.decode(), 'proxy_pass http://127.0.0.1:8080;')
    if not all(part in server for part in required) or re.search(r'auth_basic\s+(?!off;)', server):
        raise RuntimeError('HTTPS 公开访问或限流配置已变化，暂停发布')


def guest_check(target):
    import http.client
    from ipaddress import ip_address
    host = str(ip_address(private_json('guest.json')['host']))

    def get(path, status=200):
        # 每个请求独立建立 TLS 连接，不带 Cookie 或授权头，不跟随重定向。
        conn = http.client.HTTPSConnection(host, timeout=6)
        try:
            conn.request('GET', path)
            response = conn.getresponse()
            if response.status != status:
                raise RuntimeError(f'访客入口 {path} 返回 {response.status}')
            return response.read(8 * 1024**2)
        finally:
            conn.close()

    get('/api/admin/accounts', 401)
    get('/api/auth/me', 401)
    page = (target / 'web/index.html').read_bytes()
    listing = json.loads(get('/api/achievements?achievement_type=paper&page_size=1'))
    key = str(int(listing['items'][0]['id']))
    if (int(json.loads(get('/api/achievements/' + key))['id']) != int(key)
            or json.loads(get('/api/statistics'))['total'] < 1):
        raise RuntimeError('访客业务数据异常')
    for path in ('/', '/welcome', '/overview', '/achievements/' + key):
        if get(path) != page:
            raise RuntimeError('访客页面版本异常 ' + path)
    assets = re.findall(rb'(?:href|src)="(/assets/[\w.-]+)"', page)
    if not assets:
        raise RuntimeError('缺少前端资源')
    for asset in assets:
        path = asset.decode()
        if get(path) != (target / 'web' / path[1:]).read_bytes():
            raise RuntimeError('资源不一致 ' + path)


def journal(old, new, configs):
    record = {'old': old.name, 'new': new.name,
              'configs': [hashlib.sha256(data).hexdigest() for data in configs.values()]}
    with tempfile.NamedTemporaryFile(dir=CONTROL, delete=False) as f:
        f.write(json.dumps(record).encode())
        f.flush()
        os.fsync(f.fileno())
    os.replace(f.name, CONTROL / 'pending')
    # 先持久化恢复信息，再允许变更代理。
    if os.name == 'nt':
        return
    fd = os.open(CONTROL, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def active_candidate():
    state = subprocess.check_output(['systemctl', 'show', CANDIDATE, '-p', 'ActiveState',
                                     '--value'], text=True).strip()
    return state not in ('inactive', 'failed')


def recover():
    if not (CONTROL / 'pending').exists():
        return
    import sys
    (CONTROL / 'paused').touch()
    try:
        record = private_json('pending')
        if not (re.fullmatch('[0-9a-f]{7,40}', record['old']) and
                re.fullmatch('[0-9a-f]{40}', record['new'])):
            raise RuntimeError('恢复记录异常')
        old, new = (ROOT / 'releases' / record[k] for k in ('old', 'new'))
        if old.resolve(strict=True) != old or CURRENT.resolve() not in (old, new):
            raise RuntimeError('版本指针已被其他任务修改')
        configs = {p: p.read_bytes().replace(STAGED, PRIMARY) for p in PROXY_FILES}
        if [hashlib.sha256(v).hexdigest() for v in configs.values()] != record['configs']:
            raise RuntimeError('代理已被其他任务修改')
        try:
            ready = CURRENT.resolve() == old and healthy(old) and probe(8000)
        except (OSError, ValueError, subprocess.SubprocessError):
            ready = False
        if not ready:
            if active_candidate():
                try:
                    available = probe(18002)
                except (OSError, ValueError, KeyError):
                    available = False
                if available:
                    route(configs, True)
                    drain(8000)
            activate(old)
        if not healthy(old) or not probe(8000):
            raise RuntimeError('旧版复核失败')
        if not ready or active_candidate() or any(p.read_bytes() != v for p, v in configs.items()):
            route(configs, False)
            drain(18002)
        if active_candidate():
            subprocess.run(['systemctl', 'stop', CANDIDATE], check=True)
        (CONTROL / 'pending').unlink()
        print('已恢复旧版，保持暂停', old.name)
    except BaseException:
        print('<2>AASP 回退失败，禁止继续发布，保留恢复记录和候选服务', file=sys.stderr)
        raise


def guarded_switch(old, new):
    configs = {path: path.read_bytes() for path in PROXY_FILES}
    if any(PRIMARY not in data or STAGED in data for data in configs.values()):
        raise RuntimeError('代理配置与预期不符')
    if subprocess.check_output(['ss', '-Hltn', 'sport = :18002']).strip():
        raise RuntimeError('候选端口已被占用')
    if active_candidate():
        raise RuntimeError('已有候选服务')
    if release_blocked() or CURRENT.resolve() != old:
        raise RuntimeError('发布暂停、恢复未完成或现网版本变化')
    journal(old, new, configs)
    subprocess.run(['systemd-run', '--collect', '--unit=' + CANDIDATE,
                    '--working-directory=' + str(new / 'backend'),
                    '-p', 'User=aasp', '-p', 'Group=aasp', '-p', 'UMask=0027',
                    '-p', 'EnvironmentFile=/etc/aasp/service.env',
                    '-p', 'NoNewPrivileges=yes', '-p', 'PrivateTmp=yes',
                    '-p', 'ProtectSystem=strict', '-p', 'ProtectHome=yes',
                    '-p', 'ReadWritePaths=/var/lib/aasp/runtime',
                    '/opt/aasp/venv/bin/python', '-B', '-m', 'uvicorn', 'app.candidate:create',
                    '--factory', '--host', '127.0.0.1', '--port', '18002', '--no-access-log'],
                   check=True)
    safe_to_stop = True
    passed = False
    try:
        wait_candidate(new)
        if (not checked_main(new.name)
                or (CONTROL / 'paused').exists() or CURRENT.resolve() != old or not healthy(old)
                or any(path.read_bytes() != data for path, data in configs.items())):
            raise RuntimeError('预热期间现网变化')
        print('候选预热及分类查询通过', new.name)
        safe_to_stop = False
        try:
            route(configs, True)
            drain(8000)
            if (CURRENT.resolve() != old or not probe(18002)
                    or not checked_main(new.name)
                    or any(p.read_bytes() != data.replace(PRIMARY, STAGED) for p, data in configs.items())
                    or (CONTROL / 'paused').exists()):
                raise RuntimeError('候选复查失败')
            switch(old, new)
            guest_check(new)
            passed = True
        finally:
            # 主服务回退失败时保留已就绪的候选，避免代理指向不可用端口。
            if CURRENT.resolve() not in (old, new) or not healthy(CURRENT.resolve()):
                raise RuntimeError('主服务异常，保留候选等待人工核查')
            if CURRENT.resolve() == new and not passed:
                raise RuntimeError('切换未通过，保留候选等待恢复')
            route(configs, False)
            drain(18002)
            if CURRENT.resolve() == new:
                guest_check(new)
            safe_to_stop = True
    finally:
        if safe_to_stop:
            subprocess.run(['systemctl', 'stop', CANDIDATE], check=True)
    (CONTROL / 'pending').unlink()


def publish(rehearse=False):
    import shutil
    if not rehearse and release_blocked():
        return
    old = CURRENT.resolve(strict=True)
    if old.parent != ROOT / 'releases' or not re.fullmatch('[a-f0-9]{7,40}', old.name):
        raise RuntimeError('现网目录不符合约定')
    head = preflight_read(api, 'branches/main')['commit']['sha']
    if not re.fullmatch('[0-9a-f]{40}', head):
        raise RuntimeError('无效版本')
    if not rehearse and head == old.name:
        print('当前已是 main', head)
        return
    if not preflight_read(eligible, head):
        print('等待当前提交的主线 CI 成功', head)
        return
    preflight_read(git, 'sync-main', head)
    if git('rev-parse', 'refs/heads/main') != head:
        raise RuntimeError('正在更新主线，稍后重试')
    previous = git('rev-parse', '--verify', old.name + '^{commit}')
    if not rehearse and previous == head:
        return
    validate(previous, head)
    if not rehearse:
        if not git('diff', '--name-only', previous, head, '--', 'backend/app', 'backend/maintenance', 'frontend/src',
                   'frontend/public', 'frontend/index.html', 'frontend/package*.json',
                   'frontend/vite.config.*', 'scripts'):
            print('无应用变化，跳过发布')
            return
        guest_policy()
        guest_check(old)
    if not healthy(old):
        raise RuntimeError('现网检查未通过')
    dest = old.parent / head
    if not rehearse and dest.exists():
        raise RuntimeError('已尝试该版本，请检查发布记录')
    if shutil.disk_usage(ROOT).free < 5 * 1024**3:
        raise RuntimeError('可用空间不足 5 GiB')
    with tempfile.TemporaryDirectory(dir=old.parent) as tmp:
        stage = Path(tmp) / 'release'
        stage.mkdir()
        build(head, stage)
        if rehearse:
            print('预演成功，未切换', head, '首页一致',
                  (stage / 'web/index.html').read_bytes() == (old / 'web/index.html').read_bytes())
            return
        if release_blocked() or not checked_main(head):
            return
        if CURRENT.resolve() != old or (CONTROL / 'paused').exists() or not healthy(old):
            raise RuntimeError('现网变化，取消切换')
        guest_policy()
        stage.rename(dest)
        guarded_switch(old, dest)
        print('上线成功', head)


def run_mode(args):
    import fcntl
    with (CONTROL / 'lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if args.recover:
            recover()
        else:
            try:
                publish(args.rehearse)
            except BaseException:
                if args.apply:
                    recover()
                raise


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--apply', action='store_true')
    mode.add_argument('--rehearse', action='store_true')
    mode.add_argument('--recover', action='store_true')
    args = parser.parse_args()
    if args.apply or args.rehearse or args.recover:
        run_mode(args)
    else:
        head = api('branches/main')['commit']['sha']
        print(head, '主线 CI 通过' if eligible(head) else '暂不发布')
