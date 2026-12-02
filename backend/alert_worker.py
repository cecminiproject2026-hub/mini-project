import argparse
import logging
import time

from app import db
from config import Config
from services.alert_subscriptions import run_due_alerts


def main():
    parser = argparse.ArgumentParser(description='Poll and deliver due project alerts.')
    parser.add_argument('--once', action='store_true', help='Process due alerts once, then exit.')
    args = parser.parse_args()
    poll_seconds = Config.ALERT_WORKER_POLL_SECONDS
    if poll_seconds < 5:
        raise ValueError('ALERT_WORKER_POLL_SECONDS must be at least 5 seconds.')
    logging.basicConfig(
        level=logging.INFO,
        format='%(asctime)s %(levelname)s %(name)s %(message)s',
    )
    while True:
        results = run_due_alerts(db)
        logging.getLogger(__name__).info(
            'Processed %s due project alert(s).',
            len(results),
        )
        if args.once:
            return
        time.sleep(poll_seconds)


if __name__ == '__main__':
    main()
