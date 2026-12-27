import json
import posixpath
import re
from urllib.parse import unquote
from urllib.request import Request, urlopen
from mitmproxy import http

# Shopizer authenticates its administration API (/api/v1/private, /api/v2/private) with the JWT of a user (an
# administrator), and the API of the customers (/api/v1/auth) with the JWT of a customer, both in the header
# Authorization: Bearer <token>; the other operations need no authentication. The proxy authenticates the requests to
# the administration API as the administrator that Shopizer creates at startup (admin@shopizer.com, password
# "password": UserServicesImpl of sm-shop), and the requests to the API of the customers as a customer that it
# registers itself with the sign-up of the API (POST /api/v1/customer/register), at the first request that needs each
# of them. The tools are not aware of it. A token stops working if it expires, if the username of its user changes, or
# if its password is reset (JWTTokenUtil.validateToken): after a 401, the proxy signs in again.
API = 'http://localhost:8080'
ADMIN = {'username': 'admin@shopizer.com', 'password': 'password'}
CUSTOMER_EMAIL = 'restgym@restgym.org'
CUSTOMER_PASSWORD = 'RESTgym-password-1'
CUSTOMER = {
    'emailAddress': CUSTOMER_EMAIL,
    'password': CUSTOMER_PASSWORD,
    'firstName': 'RESTgym',
    'lastName': 'Proxy',
    'language': 'en',
    'billing': {'firstName': 'RESTgym', 'lastName': 'Proxy', 'country': 'CA', 'stateProvince': 'QC'},
}

ADMIN_PREFIXES = ('/api/v1/private', '/api/v2/private')
CUSTOMER_PREFIX = '/api/v1/auth'

# The sessions of the proxy: {'admin' or 'customer': {'token': ..., 'id': ...}}
sessions = {}


def call(method, path, body=None, token=None):
    headers = {'Content-Type': 'application/json', 'Accept': 'application/json'}
    if token:
        headers['Authorization'] = f'Bearer {token}'
    data = None if body is None else json.dumps(body).encode()
    with urlopen(Request(API + path, data=data, headers=headers, method=method), timeout=60) as response:
        return json.load(response)


def sign_in(kind):
    try:
        if kind == 'admin':
            token = call('POST', '/api/v1/private/login', ADMIN).get('token')
            user_id = call('GET', '/api/v1/private/user/profile', token=token).get('id') if token else None
        else:
            # The customer of the proxy is registered once; the later sign-ins (e.g., after a 401) log it in
            try:
                answer = call('POST', '/api/v1/customer/register', CUSTOMER)
            except OSError:
                answer = call('POST', '/api/v1/customer/login', {'username': CUSTOMER_EMAIL, 'password': CUSTOMER_PASSWORD})
            token, user_id = answer.get('token'), answer.get('id')
    except (OSError, ValueError):
        return
    # Without a token (e.g., the sign-in failed), the requests are forwarded as they are, and the sign-in is tried again
    if isinstance(token, str) and token:
        sessions[kind] = {'token': token, 'id': user_id}


# The path as the API reads it (Tomcat and Spring MVC): without the query and the parameters of the segments (;...),
# decoded once, with . and .. segments resolved, without repeated slashes, and without the trailing slash (Spring
# matches the paths with and without it)
def normalize_path(path):
    path = path.split('?', 1)[0]
    path = '/'.join(segment.split(';', 1)[0] for segment in path.split('/'))
    path = posixpath.normpath('/' + unquote(path))
    return '/' + path.strip('/')


# The identifier in a path, as the API reads it (a Long: "01" and "+1" are 1)
def same_id(segment, user_id):
    return user_id is not None and re.fullmatch(r'[+-]?\d+', segment) is not None and int(segment) == int(user_id)


def body_of(flow):
    try:
        body = json.loads(flow.request.get_text() or 'null')
    except ValueError:
        return None
    return body if isinstance(body, dict) else None


def is_blocked(method, path, flow):
    # Requests that would end or change a session of the proxy (see "Endpoints that may interfere with authentication"
    # in README.md)
    admin_id = sessions.get('admin', {}).get('id')
    match = re.fullmatch(r'/api/v1/private/user/([^/]+)(/enabled|/password)?', path)
    if match and same_id(match.group(1), admin_id):
        # Deletion and change of the administrator (a PUT replaces the user, with its groups); disabling it; its password
        if (method in ('DELETE', 'PUT') and match.group(2) is None) or (method == 'PATCH' and match.group(2)):
            return True
    customer_id = sessions.get('customer', {}).get('id')
    match = re.fullmatch(r'/api/v1/private/customer/([^/]+)', path)
    if match and same_id(match.group(1), customer_id) and method in ('DELETE', 'PUT'):
        # Deletion and change of the customer of the proxy by the administration API (a PUT without a password gives it
        # a random one: CustomerFacadeImpl.update)
        return True
    if 'customer' in sessions and path == '/api/v1/auth/customer':
        # Deletion of the customer of the proxy (the customer of the token), and its change with a new password
        if method == 'DELETE':
            return True
        if method == 'PATCH':
            body = body_of(flow)
            return body is not None and isinstance(body.get('password'), str) and body['password'].strip() != ''
    if 'customer' in sessions and path == '/api/v1/auth/customer/password' and method == 'POST':
        # New password of the customer of the proxy: only with its username (compared exactly, as the query of the API on
        # the H2 database) and its current password, the only requests that change it
        body = body_of(flow)
        return (body is not None and isinstance(body.get('username'), str)
                and body['username'] == CUSTOMER_EMAIL and body.get('current') == CUSTOMER_PASSWORD)
    return False


# Remove the session cookie of Shopizer from a request. Shopizer saves the user authenticated by a token in the session of
# the request, and authenticates the later requests of the session as that user, without reading their token
# (JWTAdminAuthenticationManager, JWTCustomerAuthenticationManager): a session created by a request of the proxy as the
# customer would make the requests as the administrator fail (403), and vice versa. Every session is created by a request
# that the proxy authenticated (the sign-ins of the API answer a token, not a session): without the cookie, each request
# reaches the API with the token of the proxy, or with none, as for the tools that do not send cookies back
def remove_session_cookie(flow):
    if 'JSESSIONID' in flow.request.cookies:
        del flow.request.cookies['JSESSIONID']
        if not flow.request.cookies:
            flow.request.headers.pop('Cookie', None)


class Authenticate:
    def request(self, flow):
        remove_session_cookie(flow)
        method, path = flow.request.method.upper(), normalize_path(flow.request.path)
        if path.startswith(ADMIN_PREFIXES):
            kind = 'admin'
        elif path.startswith(CUSTOMER_PREFIX):
            kind = 'customer'
        else:
            return
        if kind not in sessions:
            sign_in(kind)
        if is_blocked(method, path, flow):
            flow.response = http.HTTPResponse.make(
                471,
                json.dumps({'message': 'Blocked by RESTgym: the request would end the session of the proxy'}),
                {'Content-Type': 'application/json', 'X-RESTgym-Blocked': 'true'})
            flow.response.reason = 'Blocked by RESTgym'
            return
        if kind in sessions:
            flow.request.headers['Authorization'] = f"Bearer {sessions[kind]['token']}"

    def response(self, flow):
        # 401: the token is not valid anymore (e.g., expired): the proxy signs in again at the next request
        if flow.response.status_code == 401:
            path = normalize_path(flow.request.path)
            kind = 'admin' if path.startswith(ADMIN_PREFIXES) else 'customer' if path.startswith(CUSTOMER_PREFIX) else None
            if kind:
                sessions.pop(kind, None)


addons = [Authenticate()]
