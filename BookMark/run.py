"""웹 서버와 수집기를 함께 실행하고 브라우저를 엽니다. 하나가 멈추면 다른 하나도 끝냅니다."""
import http.client
import os
import subprocess
import sys
import time
import webbrowser
from pathlib import Path

import ports

HERE = Path(__file__).parent
LOCAL = '127.0.0.1'


def in_use(port):
    try:
        ports.claim(LOCAL, port).close()
        return False
    except OSError:
        return True


def is_bookmark(port):
    """그 포트에서 응답하는 것이 BookMark인지 확인한다."""
    conn = http.client.HTTPConnection(LOCAL, port, timeout=2)
    try:
        conn.request('GET', '/')
        return '<title>BookMark' in conn.getresponse().read(5000).decode('utf-8', 'replace')
    except (OSError, http.client.HTTPException):
        return False
    finally:
        conn.close()


def pick():
    """(포트, 이미 실행 중인지). 다른 프로그램이 쓰는 포트는 건너뛴다."""
    if os.getenv('PORT'):
        return int(os.environ['PORT']), False
    for port in range(8080, 8100):
        if not in_use(port):
            return port, False
        if is_bookmark(port):
            return port, True
        print(f'{port} 포트는 다른 프로그램이 쓰고 있어 다음 포트로 엽니다.', flush=True)
    raise SystemExit('8080~8099 포트를 모두 쓰고 있어 열 수 없습니다.')


def show(port):
    url = f'http://{LOCAL}:{port}/'
    print(f'\n  BookMark가 열렸습니다: {url}\n', flush=True)
    if os.getenv('NO_BROWSER') != '1':
        webbrowser.open(url)


def main():
    port, running = pick()
    if running:
        print('BookMark가 이미 실행 중입니다.')
        return show(port)
    env = {**os.environ, 'PORT': str(port)}
    jobs = [subprocess.Popen([sys.executable, str(HERE / name)], cwd=HERE, env=env) for name in ('web.py', 'collector.py')]
    try:
        shown = warned = False
        started = time.monotonic()
        while all(j.poll() is None for j in jobs):
            if not shown and is_bookmark(port):
                shown = True
                show(port)
                print('이 창을 닫으면 BookMark도 꺼집니다.', flush=True)
            if not shown and not warned and time.monotonic() - started > 20:
                warned = True
                print('20초가 지나도 열리지 않습니다. 이 창에 나온 내용을 알려 주세요.', flush=True)
            time.sleep(1)
        print('BookMark가 멈췄습니다. 위에 나온 내용을 확인해 주세요.', flush=True)
        # 실패로 끝내야 '실패하면 다시 시작' 설정이 동작한다.
        raise SystemExit(1)
    except KeyboardInterrupt:
        pass
    finally:
        for j in jobs:
            if j.poll() is None:
                j.terminate()
        for j in jobs:
            j.wait()


if __name__ == '__main__':
    main()
