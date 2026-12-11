"""Explicit, bounded Gmail read check; prints counts, never private message text."""
import argparse
from email_agent.main import build_reader


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--account',required=True,choices=('personal','university'))
    parser.add_argument('--limit',type=int,default=1,choices=range(1,11),metavar='1..10')
    args=parser.parse_args(argv)
    reader=build_reader(args.account)  # Existing readonly token; never interactive.
    messages=reader.list_recent(args.account,limit=args.limit)
    print(f'Read-only check: {len(messages)} messages returned. No AI or Gmail changes.')


if __name__=='__main__':main()
