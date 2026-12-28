"""등록된 블로그의 새 글을 가져옵니다. python collector.py [--once]"""
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urlsplit

import feeds
import store

# 함께 가져오는 블로그 수. DB 연결(최대 5개)을 웹 요청과 나눠 쓰므로 그보다 적게 둔다.
WORKERS = 4


def collect(seconds=None):
    """seconds를 주면 그 시간이 지난 뒤에는 새 블로그를 시작하지 않는다. 남은 곳은 다음에 가져온다."""
    end = None if seconds is None else time.monotonic() + seconds

    def fetch(blog):
        if end is not None and time.monotonic() >= end:
            return
        try:
            page = feeds.download(blog['feed'], blog['etag'], blog['modified'])
            store.refreshed(blog, None if page.unchanged else feeds.parse(page))
        except Exception as e:  # 한 블로그의 문제로 전체 수집이 멈추지 않게 한다.
            store.failed(blog, f'{type(e).__name__}: {e}')
            print('수집 실패:', urlsplit(blog['feed']).hostname, type(e).__name__, flush=True)
        # 블로그 서비스에 몰아서 요청하지 않게 잠깐 쉰다.
        time.sleep(1)

    with ThreadPoolExecutor(WORKERS) as workers:
        # 결과를 모두 꺼내야 저장 중에 난 오류도 알 수 있다.
        list(workers.map(fetch, store.due()))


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
