"""Render an exact private LAN entry. Does not alter networking or credentials."""
import argparse
import ipaddress
from pathlib import Path


def configure(root,address,network):
    ip=ipaddress.IPv4Address(address);net=ipaddress.IPv4Network(network,strict=True)
    if not ip.is_private or ip not in net or net.prefixlen<24:
        raise ValueError('An exact private server IP and LAN /24 or narrower are required')
    root=Path(root)
    config='''worker_processes 1;
pid /tmp/nginx.pid;
error_log /dev/stderr warn;
events { worker_connections 128; }
http {
  access_log off;
  server_tokens off;
  client_body_temp_path /tmp/client_temp;
  proxy_temp_path /tmp/proxy_temp;
  fastcgi_temp_path /tmp/fastcgi_temp;
  uwsgi_temp_path /tmp/uwsgi_temp;
  scgi_temp_path /tmp/scgi_temp;
  resolver 127.0.0.11 valid=10s ipv6=off;
  server { listen 8080 default_server; server_name _; return 421; }
  server {
    listen 8080;
    server_name adamserver ADDRESS;
    allow NETWORK;
    deny all;
    location = /gateway-health { return 200 'ok'; }
    location / {
      set $gateway gateway:8080;
      proxy_pass http://$gateway;
      proxy_set_header Host $http_host;
      proxy_set_header X-Forwarded-For '';
      proxy_set_header X-Forwarded-Proto '';
      proxy_connect_timeout 3s;
      proxy_read_timeout 30s;
    }
  }
}
'''.replace('ADDRESS',str(ip)).replace('NETWORK',str(net))
    (root/'lan-nginx.conf').write_text(config)
    (root/'lan-nginx.conf').chmod(0o644)
    return {'address':str(ip),'network':str(net)}


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--address',required=True);p.add_argument('--network',required=True)
    p.add_argument('--root',type=Path,default=Path(__file__).resolve().parent)
    a=p.parse_args();print(configure(a.root,a.address,a.network))
