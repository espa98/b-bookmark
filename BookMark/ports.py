"""포트를 혼자 쓰도록 연다. 이미 누가 쓰고 있으면 OSError가 난다."""
import socket
import sys


def claim(host, port):
    s = socket.socket()
    try:
        if sys.platform == 'win32':
            # Windows는 기본 설정으로는 같은 포트를 겹쳐 열 수 있어 독점을 요청한다.
            s.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        else:
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        s.bind((host, port))
        s.listen(128)
        return s
    except OSError:
        s.close()
        raise
