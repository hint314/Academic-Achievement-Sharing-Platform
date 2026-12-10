import argparse
import json
from getpass import getpass

from .db import migrate


def main():
    parser = argparse.ArgumentParser(description='AASP local engineering tools')
    commands = parser.add_subparsers(dest='command', required=True)
    commands.add_parser('migrate')
    admin = commands.add_parser('create-admin', help='Interactively initialize the first administrator')
    admin.add_argument('--login-name', default='admin')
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
    elif args.command == 'create-admin':
        from pydantic import ValidationError
        from .auth import create_initial_admin
        password = getpass('Password (12-128 characters): ')
        if password != getpass('Confirm password: '):
            parser.exit(1, 'Passwords do not match. No account was created.\n')
        try:
            identity = create_initial_admin(args.login_name, password)
        except ValidationError:
            parser.exit(1, 'Use a 3-40 character lowercase login name and a 12-128 character password.\n')
        except ValueError as error:
            parser.exit(1, str(error) + '\n')
        print(f'Administrator initialized (account ID {identity}).')
    else:
        from .collect import collect
        source = 'dblp' if args.command == 'collect-dblp' else 'openalex'
        print(json.dumps(collect(args.query, args.limit, source, getattr(args, 'work_id', None)), ensure_ascii=False))


if __name__ == '__main__':
    main()
