import argparse
import json

from .db import migrate


def main():
    parser = argparse.ArgumentParser(description='AASP local engineering tools')
    commands = parser.add_subparsers(dest='command', required=True)
    commands.add_parser('migrate')
    fetch = commands.add_parser('collect-openalex')
    fetch.add_argument('--query', default='software engineering')
    fetch.add_argument('--limit', type=int, default=10)
    fetch.add_argument('--work-id', action='append', help='Fetch a known work ID using the single-entity API')
    dblp = commands.add_parser('collect-dblp')
    dblp.add_argument('--query', default='software engineering')
    dblp.add_argument('--limit', type=int, default=10)
    args = parser.parse_args()
    if args.command == 'migrate':
        migrate()
        print('MySQL migrations applied')
    else:
        from .collect import collect
        source = 'dblp' if args.command == 'collect-dblp' else 'openalex'
        print(json.dumps(collect(args.query, args.limit, source, getattr(args, 'work_id', None)), ensure_ascii=False))


if __name__ == '__main__':
    main()
