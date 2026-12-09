import argparse
import sys

from apps.tracker import create_tracker
from start_backend import setup_rst_block


def main(ip, port, next_trackers):
    is_localhost = (ip == "127.0.0.1" or ip == "::1" or ip.startswith("127.") or ip == "localhost")

    if not is_localhost:
        setup_rst_block(ip, port)

    create_tracker(ip, port, next_trackers)

    return 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(prog='Tracker', description='', epilog='Tracker daemon')
    parser.add_argument('--server-ip', '--ip', required=True)
    parser.add_argument('--server-port', '--port', type=int, default=9000)
    parser.add_argument('--next-trackers', default='')

    args = parser.parse_args()
    ip = args.server_ip
    port = args.server_port
    next_trackers = []
    if args.next_trackers:
        for item in args.next_trackers.split(','):
            item = item.strip()
            if item:
                h, p = item.split(':', 1)
                next_trackers.append((h, int(p)))

    sys.exit(main(ip, port, next_trackers))
