#!/usr/bin/env python3
"""实验结束后将两个发送端的已验证测量文件汇总到 H3；只允许两个固定文件名。"""
import argparse,hashlib,http.server,json,urllib.request
from pathlib import Path
p=argparse.ArgumentParser();p.add_argument('mode',choices=['serve','send']);p.add_argument('--host',choices=['h1','h2']);a=p.parse_args()
if a.mode=='serve':
 class Handler(http.server.BaseHTTPRequestHandler):
  def do_POST(self):
   if self.path not in ['/h1-verified-results.json.gz','/h2-verified-results.json.gz']:self.send_error(404);return
   n=int(self.headers.get('Content-Length','0'));path=Path(self.path[1:])
   if not 0<n<20000000 or path.exists():self.send_error(409);return
   data=self.rfile.read(n)
   if len(data)!=n:self.send_error(400);return
   path.write_bytes(data);digest=hashlib.sha256(data).hexdigest();self.send_response(200);self.end_headers();self.wfile.write(digest.encode());print(json.dumps({'path':str(path),'bytes':n,'sha256':digest}),flush=True)
 http.server.HTTPServer(('192.168.3.2',5590),Handler).serve_forever()
else:
 assert a.host;data=Path('verified-results.json.gz').read_bytes();digest=hashlib.sha256(data).hexdigest()
 req=urllib.request.Request('http://192.168.3.2:5590/'+a.host+'-verified-results.json.gz',data=data,method='POST')
 result=urllib.request.urlopen(req,timeout=20).read().decode();assert result==digest
 print(json.dumps({'host':a.host,'bytes':len(data),'sha256':digest,'receipt_match':True}))
