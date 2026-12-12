"""Exact operator-approved origins, shared by host and mutation checks."""
import ipaddress
import re
from urllib.parse import urlsplit


def exact_origin(value):
    value=value.rstrip('/')
    parsed=urlsplit(value)
    try:
        port=parsed.port
    except ValueError as error:
        raise ValueError('Invalid origin port') from error
    host=parsed.hostname or ''
    try:
        ipaddress.ip_address(host)
        valid_host=True
    except ValueError:
        valid_host=bool(re.fullmatch(r'[a-z0-9](?:[a-z0-9.-]*[a-z0-9])?',host)) and '..' not in host
    if (parsed.scheme not in ('http','https') or not valid_host or parsed.username
            or parsed.password or parsed.path or parsed.query or parsed.fragment
            or any(c.isspace() for c in value) or (port is not None and port<1)):
        raise ValueError('One exact HTTP(S) origin required')
    return value,host


def mutation_origin_allowed(request,settings):
    origin=request.headers.get('Origin')
    approved=(settings.ORIGIN,*getattr(settings,'ADDITIONAL_ORIGINS',()))
    return origin in approved and urlsplit(origin).netloc==request.get_host()
