"""Browser cookie persistence must match direct HTTP and HTTPS deployments."""
import pytest
from fastapi.testclient import TestClient
from jev_workspace.app import create_app
from jev_workspace.config import Settings
from jev_workspace.security import COOKIE_NAME, IdentityStore

PASSWORD = 'IsolatedWorkspacePassword!'

@pytest.mark.parametrize('scheme,force_secure,restorable', [
    ('http', False, True), ('https', False, True),
    ('https', True, True), ('http', True, False),
])
def test_cookie_only_refresh_logout_and_password_reset(tmp_path, scheme, force_secure, restorable):
    with TestClient(create_app(Settings(root=tmp_path, secure_cookie=force_secure)),
                    base_url=f'{scheme}://192.0.2.10:8766') as client:
        result = client.post('/v1/auth/login', json={'username':'admin','password':PASSWORD})
        assert result.status_code == 200
        cookie = result.headers['set-cookie']
        assert 'HttpOnly' in cookie and 'SameSite=strict' in cookie and 'Path=/' in cookie
        assert ('; Secure' in cookie) is (force_secure or scheme == 'https')
        # No Authorization: this is what a fresh document has after a full reload.
        for _ in range(3):
            refreshed = client.get('/v1/workspace/session').json()
            assert refreshed['authenticated'] is restorable
        token = result.json()['access_token']
        assert client.get('/v1/auth/token-clock', headers={'Authorization': f'Bearer {token}'}).status_code == 200
        if not restorable:
            return  # Explicit HTTPS-only must never silently downgrade for HTTP.
        assert refreshed['access_token'] == token
        assert client.post('/v1/workspace/logout').status_code == 403  # CSRF still enforced
        response = client.post('/v1/workspace/logout', headers={'X-JEV-CSRF':refreshed['csrf_token']})
        assert response.status_code == 200
        assert ('; Secure' in response.headers['set-cookie']) is (force_secure or scheme == 'https')
        assert COOKIE_NAME not in client.cookies
        assert client.get('/v1/workspace/session').json()['authenticated'] is False
        assert client.get('/v1/auth/token-clock', headers={'Authorization': f'Bearer {token}'}).status_code == 401
        client.post('/v1/auth/login', json={'username':'admin','password':PASSWORD})
        identity = IdentityStore(tmp_path)
        identity.reset('admin', 'ReplacementPassword1!', 'ReplacementPassword1!', identity.view()['revision'])
        assert client.get('/v1/workspace/session').json()['authenticated'] is False


def test_untrusted_forwarded_proto_cannot_change_cookie_policy(tmp_path):
    with TestClient(create_app(Settings(root=tmp_path)), base_url='http://192.0.2.10') as client:
        result = client.post('/v1/auth/login', json={'username':'admin','password':PASSWORD},
                             headers={'X-Forwarded-Proto':'https'})
        assert '; Secure' not in result.headers['set-cookie']
        assert client.get('/v1/workspace/session').json()['authenticated'] is True
