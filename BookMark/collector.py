"""등록된 블로그의 새 글을 가져옵니다. python collector.py [--once]"""
import sys
import time
from urllib.parse import urlsplit

import feeds
import store


def collect(seconds=None):
    """seconds를 주면 그 시간이 지난 뒤에는 새 블로그를 시작하지 않는다. 남은 곳은 다음에 가져온다."""
    end = None if seconds is None else time.monotonic() + seconds
    for blog in store.due():
        if end is not None and time.monotonic() >= end:
            return
        try:
            page = feeds.download(blog['feed'], blog['etag'], blog['modified'])
            store.refreshed(blog, None if page.unchanged else feeds.parse(page))
        except Exception as e:  # 한 블로그의 문제로 전체 수집이 멈추지 않게 한다.
            store.failed(blog, f'{type(e).__name__}: {e}')
            print('수집 실패:', urlsplit(blog['feed']).hostname, type(e).__name__, flush=True)
        time.sleep(1)


def main():
    store.init()
    while True:
        try:
            collect()
        except Exception as e:
            print('수집기 오류:', type(e).__name__, e, flush=True)
        if '--once' in sys.argv:
            return
        time.sleep(30)


if __name__ == '__main__':
    main()
