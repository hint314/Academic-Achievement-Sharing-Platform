"""从仓库根目录执行 python backend/contract.py，显式传 --write 才更新快照。"""
import argparse
import json
from pathlib import Path

from app.main import app

SNAPSHOT = Path(__file__).resolve().parents[1] / 'docs' / 'openapi.json'


def main():
    parser = argparse.ArgumentParser(description='检查 AASP 接口契约')
    parser.add_argument('--write', action='store_true', help='更新已评审的接口快照')
    args = parser.parse_args()
    schema = app.openapi()
    count = 0
    for path, methods in schema['paths'].items():
        for method, operation in methods.items():
            label = f'{method.upper()} {path}'
            if not operation.get('x-access'):
                raise SystemExit(f'{label} 缺少访问规则')
            for status, response in operation['responses'].items():
                body = response.get('content', {}).get('application/json', {}).get('schema')
                if status == '200' and path == '/api/me/ai/papers/{paper_id}':
                    body = response.get('content', {}).get('text/event-stream', {}).get('schema')
                if status == '200' and path.endswith('/fulltext/pdf'):
                    body = response.get('content', {}).get('application/pdf', {}).get('schema')
                if status != '204' and not body:
                    raise SystemExit(f'{label} 缺少 {status} 响应模型')
            count += 1
    if args.write:
        SNAPSHOT.write_text(json.dumps(schema, ensure_ascii=False, indent=2, sort_keys=True) + '\n',
                            encoding='utf-8', newline='\n')
    elif not SNAPSHOT.exists() or json.loads(SNAPSHOT.read_text(encoding='utf-8')) != schema:
        raise SystemExit('接口与 docs/openapi.json 不一致。先核对 SPEC 与调用方，评审通过后用 --write 更新并检查差异。')
    print(f'契约一致，共 {len(schema["paths"])} 条路径、{count} 个操作。')


if __name__ == '__main__':
    main()
