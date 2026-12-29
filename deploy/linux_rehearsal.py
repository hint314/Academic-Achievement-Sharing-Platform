"""仅在临时目录内演练符号链接切换、进程中断及 systemd 恢复。"""
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
from types import SimpleNamespace
from unittest.mock import patch

import publish as cd


def exercise(root, phase):
    old = root / 'releases' / ('a' * 40)
    new = old.parent / ('b' * 40)
    proxy = root / 'proxy.conf'
    current = root / 'current'
    if phase == 'prepare':
        old.mkdir(parents=True)
        new.mkdir()
        current.symlink_to(old)
        proxy.write_bytes(cd.PRIMARY)
        return

    def service(args, **kwargs):
        # 保留真实文件系统操作，禁止调用正式代理和服务管理命令。
        if args[:2] == ['systemctl', 'restart']:
            if phase == 'interrupt':
                assert current.resolve() == new
                os.kill(os.getpid(), signal.SIGKILL)
            if phase == 'rollback' and current.resolve() == new:
                raise RuntimeError('模拟新版启动失败')

    with (patch.multiple(cd, ROOT=root, CONTROL=root, CURRENT=current, PROXY_FILES=(proxy,)),
          patch.object(cd, 'private_json', side_effect=lambda name: json.loads((root / name).read_bytes())),
          patch.object(cd, 'active_candidate', return_value=False),
          patch.object(cd, 'healthy', side_effect=lambda target: current.resolve() == target),
          patch.object(cd, 'probe', return_value=True), patch.object(cd, 'drain'),
          patch.object(cd.subprocess, 'run', side_effect=service)):
        if phase == 'recover':
            assert current.resolve() == new and proxy.read_bytes() == cd.STAGED
            cd.run_mode(SimpleNamespace(recover=True))
        elif phase == 'interrupt':
            cd.journal(old, new, {proxy: cd.PRIMARY})
            cd.route({proxy: cd.PRIMARY}, True)
            cd.activate(new)
        elif phase == 'rollback':
            try:
                cd.switch(old, new)
            except RuntimeError as exc:
                assert str(exc) == '模拟新版启动失败'
            else:
                raise AssertionError('新版失败未触发回退')
            assert current.resolve() == old
        elif phase == 'normal':
            cd.switch(old, new)
            assert current.resolve() == new
            cd.activate(old)


def main():
    if os.getuid() == 0:
        raise SystemExit('禁止特权运行演练')
    if len(sys.argv) == 3:
        exercise(Path(sys.argv[1]), sys.argv[2])
        return
    if not sys.platform.startswith('linux') or os.getenv('GITHUB_ACTIONS') != 'true':
        raise SystemExit('仅允许非 root 的 GitHub 托管 Linux 临时运行器')
    with tempfile.TemporaryDirectory(dir=os.environ['RUNNER_TEMP']) as tmp:
        root = Path(tmp)
        for phase in ('prepare', 'normal', 'rollback'):
            exercise(root, phase)
        cmd = ['/usr/bin/python3', '-B', str(Path(__file__).resolve()), tmp]
        # 瞬时单元始终使用运行器普通账号，退出后自动回收。
        result = subprocess.run(['sudo', '-n', 'systemd-run', '--wait', '--collect',
                                 '--uid=' + str(os.getuid()), '-p', 'RuntimeMaxSec=45',
                                 '-p', 'NoNewPrivileges=yes',
                                 '-p', 'ExecStopPost=' + ' '.join(cmd + ['recover']),
                                 *cmd, 'interrupt'], timeout=75)
        assert result.returncode != 0
        assert (root / 'paused').is_file() and not (root / 'pending').exists()
        assert (root / 'current').resolve() == root / 'releases' / ('a' * 40)
        assert (root / 'proxy.conf').read_bytes() == cd.PRIMARY
        print('Linux 临时版本切换、启动失败回退、SIGKILL 后 ExecStopPost 恢复与暂停通过')


if __name__ == '__main__':
    main()
