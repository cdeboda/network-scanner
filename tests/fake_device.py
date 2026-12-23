import os,sys,json,socket,threading,ssl,struct
from http.server import *
HERE=os.path.dirname(os.path.abspath(__file__))
c=json.loads(sys.argv[1])
def banner(port,text):
    s=socket.create_server(('0.0.0.0',port))
    while 1:
        k,_=s.accept()
        def h(k=k):
            try: k.sendall(text.encode('latin1')); k.settimeout(3); k.recv(10)
            except OSError: pass
            k.close()
        threading.Thread(target=h,daemon=True).start()
def pj():
    s=socket.create_server(('0.0.0.0',4352))
    while 1:
        k,_=s.accept(); k.sendall(b'PJLINK 0\r'); f=k.makefile('rb')
        try:
            while 1:
                q=b''
                while not q.endswith(b'\r'):
                    x=f.read(1)
                    if not x: raise OSError
                    q+=x
                k.sendall({b'%1NAME ?\r':b'%1NAME=EBE20F89\r',b'%1INF1 ?\r':b'%1INF1=EPSON\r',b'%1INF2 ?\r':b'%1INF2=PowerLite 2250U\r'}.get(q,b'ERR\r'))
        except OSError: k.close()
def web(port,tls):
    class H(BaseHTTPRequestHandler):
        def log_message(*a):0
        def do_GET(s):
            if c.get('redir') and not tls: s.send_response(302); s.send_header('Location','https://%s/x'%s.headers['Host']); s.send_header('Content-Length','0'); s.end_headers(); return
            b=c.get('html','').encode(); s.send_response(c.get('code',200))
            if c.get('realm'): s.send_header('WWW-Authenticate','Basic realm="%s"'%c['realm'])
            s.send_header('Content-Length',str(len(b))); s.end_headers(); s.wfile.write(b)
    v=ThreadingHTTPServer(('0.0.0.0',port),H)
    if tls:
        x=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER); x.load_cert_chain(HERE+'/test-cert.pem',HERE+'/test-key.pem'); v.socket=x.wrap_socket(v.socket,server_side=True)
    v.serve_forever()
def nb():
    s=socket.socket(socket.AF_INET,socket.SOCK_DGRAM); s.bind(('0.0.0.0',137))
    while 1:
        d,a=s.recvfrom(999)
        s.sendto(d[:2]+b'\x84\0\0\0\0\1\0\0\0\0'+d[12:46]+b'\0\x21\0\1\0\0\0\0\0\x41'+b'\2'+b'WORKGROUP      \0\x84\0'+b'ROOM-PC        \0\x04\0'+bytes.fromhex('0A1122334455')+b'\0'*40,a)
def cast():
    e=lambda n:b''.join(bytes([len(p)])+p.encode() for p in n)+b'\0'
    rr=lambda o,k,b:e(o)+struct.pack('>HHIH',k,1,9,len(b))+b
    t=['_googlecast','_tcp','local']; s=socket.socket(socket.AF_INET,socket.SOCK_DGRAM); s.bind(('0.0.0.0',5353))
    while 1:
        d,a=s.recvfrom(9000)
        s.sendto(struct.pack('>HHHHHH',0,0x8400,0,2,0,0)+rr(t,12,e(['cc-1']+t))+rr(['cc-1']+t,16,bytes([17])+b'fn=Living Room TV'+bytes([18])+b'md=Google Nest Hub'),a)
def ssdp():
    s=socket.socket(socket.AF_INET,socket.SOCK_DGRAM); s.bind(('0.0.0.0',1900))
    while 1:
        d,a=s.recvfrom(999); s.sendto(('HTTP/1.1 200 OK\r\nLOCATION: http://%s:8060/d.xml\r\n\r\n'%c['ssdp']).encode(),a)
T=[]
if c.get('cast'): T.append((cast,()))
if c.get('ssdp'): T.append((ssdp,()))
for p,t in c.get('banner',{}).items(): T.append((banner,(int(p),t)))
if c.get('pj'): T.append((pj,()))
for p in c.get('http',[]): T.append((web,(p,False)))
for p in c.get('https',[]): T.append((web,(p,True)))
if c.get('nb'): T.append((nb,()))
for f,a in T: threading.Thread(target=f,args=a,daemon=True).start()
threading.Event().wait()
