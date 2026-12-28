"""블로거 로그인(OAuth). 계정을 만들지 않고, 로그인한 곳과 그곳의 사용자 번호만 쓴다."""
import hmac
import json
import os
import secrets
import urllib.request
from urllib.parse import urlencode

PROVIDERS = {
    'google': dict(authorize='https://accounts.google.com/o/oauth2/v2/auth', scope='openid',
                   token='https://oauth2.googleapis.com/token', profile='https://openidconnect.googleapis.com/v1/userinfo'),
    'kakao': dict(authorize='https://kauth.kakao.com/oauth/authorize', scope='',
                  token='https://kauth.kakao.com/oauth/token', profile='https://kapi.kakao.com/v2/user/me'),
    'naver': dict(authorize='https://nid.naver.com/oauth2.0/authorize', scope='',
                  token='https://nid.naver.com/oauth2.0/token', profile='https://openapi.naver.com/v1/nid/me'),
}


def configured():
    """열쇠를 둘 다 넣은 곳만 로그인에 쓴다."""
    return [p for p in PROVIDERS
            if os.getenv(f'{p.upper()}_CLIENT_ID') and os.getenv(f'{p.upper()}_CLIENT_SECRET')]


def start(provider, redirect_uri):
    """로그인 화면 주소와, 돌아왔을 때 맞춰 볼 state를 돌려준다."""
    state = secrets.token_urlsafe(24)
    query = dict(client_id=os.environ[f'{provider.upper()}_CLIENT_ID'], redirect_uri=redirect_uri,
                 response_type='code', state=state)
    if scope := PROVIDERS[provider]['scope']:
        query['scope'] = scope
    return f"{PROVIDERS[provider]['authorize']}?{urlencode(query)}", state


def fetch(url, data=None, headers=None):
    body = urlencode(data).encode() if data else None
    with urllib.request.urlopen(urllib.request.Request(url, body, headers or {}), timeout=10) as res:
        return json.load(res)


def identify(provider, code, state, redirect_uri):
    """'google:번호'처럼 로그인한 사람을 구별하는 값을 돌려준다. 이름이나 이메일은 받지 않는다."""
    at = PROVIDERS[provider]
    token = fetch(at['token'], dict(grant_type='authorization_code', code=code, state=state, redirect_uri=redirect_uri,
                                    client_id=os.environ[f'{provider.upper()}_CLIENT_ID'],
                                    client_secret=os.environ[f'{provider.upper()}_CLIENT_SECRET']))
    profile = fetch(at['profile'], headers={'Authorization': f"Bearer {token['access_token']}"})
    if provider == 'naver':
        profile = profile['response']
    return f"{provider}:{profile['sub' if provider == 'google' else 'id']}"


def phrase(secret, who, blog_id):
    """블로그 주인인지 확인할 때 글에 올리는 문구. 사람과 블로그마다 다르고 따로 저장하지 않는다."""
    return 'bookmark-' + hmac.new(secret, f'{who} {blog_id}'.encode(), 'sha256').hexdigest()[:12]
