"""Export one file for offline playback, or display a bounded local JSONL stream."""
import argparse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import time

TEMPLATE=Path(__file__).with_name('viewer.template.html')


def page(frames,stream=False,smooth=4,window_ms=250,step_ms=250):
    data=json.dumps(frames,separators=(',',':'),ensure_ascii=False).replace('<','\\u003c')
    note=('%d ms/帧，未平滑' % step_ms if smooth<=1 else
          '曲线按最近 %d 帧（约 %.1f s）滑动平均' % (smooth,smooth*step_ms/1000))
    return (TEMPLATE.read_text().replace('__STREAM__',json.dumps(stream))
            .replace('__SMOOTH__',str(int(smooth)))
            .replace('__WINDOW_MS__',str(int(window_ms)))
            .replace('__SMOOTH_NOTE__',note)
            .replace('__WIN_NOTE__','原始值' if smooth<=1 else '滑动平均显示')
            .replace('__OBSERVATIONS__',data)).encode()


def rows(source):
    if not source.exists():
        return []
    return [json.loads(s) for s in source.read_bytes().split(b'\n')[:-1] if s.strip()]


def serve(source,timeout):
    deadline=time.monotonic()+timeout
    done=source.with_suffix('.done')
    class Request(BaseHTTPRequestHandler):
        def log_message(self,*args):
            pass
        def do_GET(self):
            if self.headers.get('Host')!=address or self.headers.get('Sec-Fetch-Site')=='cross-site':
                return self.send_error(403)
            if self.path not in ('/','/frames'):
                return self.send_error(404)
            stream=self.path=='/frames'
            self.send_response(200)
            self.send_header('Cache-Control','no-store')
            self.send_header('Content-Type','text/event-stream' if stream else 'text/html; charset=utf-8')
            self.end_headers()
            if not stream:
                # A reload after completion should go straight to recorded playback.
                recorded=rows(source) if done.is_file() else []
                self.wfile.write(page(recorded,not recorded))
                return
            sent=0
            try:
                while time.monotonic()<deadline:
                    finished=done.is_file()
                    for frame in rows(source)[sent:]:
                        self.wfile.write(b'data: '+json.dumps(frame).encode()+b'\n\n')
                        sent+=1
                    if finished:
                        self.wfile.write(b'event: done\ndata: ok\n\n')
                        return
                    time.sleep(.04)
                self.wfile.write(b'event: expired\ndata: timeout\n\n')
            except (ConnectionError,BrokenPipeError):
                return
    with ThreadingHTTPServer(('127.0.0.1',0),Request) as server:
        address='%s:%s'%server.server_address
        print('http://'+address+'/',flush=True)
        server.timeout=.2
        while time.monotonic()<deadline:
            server.handle_request()


if __name__=='__main__':
    ap=argparse.ArgumentParser()
    ap.add_argument('trace',type=Path)
    ap.add_argument('--export',type=Path)
    ap.add_argument('--seconds',type=int,default=180)
    ap.add_argument('--smooth',type=int,default=4,help='moving-average frames; 1 disables smoothing')
    ap.add_argument('--window-ms',type=int,default=250,help='INT aggregation window shown in captions')
    ap.add_argument('--step-ms',type=int,default=250,help='frame interval shown in captions')
    a=ap.parse_args()
    if a.export:
        data=rows(a.trace)
        if not data or any(f['time_s']>g['time_s'] for f,g in zip(data,data[1:])):
            ap.error('missing or unsorted frames')
        a.export.write_bytes(page(data,smooth=a.smooth,window_ms=a.window_ms,step_ms=a.step_ms))
    else:
        serve(a.trace,a.seconds)
