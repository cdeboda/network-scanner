"""Pretend devices on 127.0.0.x, each like one of the real kinds. All numbers are made up."""
import os,socket,threading,time,ssl
CERT=os.path.join(os.path.dirname(os.path.abspath(__file__)),'..','..','tests','')
from http.server import *
def tcp(ip,port,fn):
    s=socket.create_server((ip,port))
    def loop():
        while 1:
            k,_=s.accept()
            def h(k=k):
                try: fn(k)
                except (OSError,AssertionError): pass  # a port check connects and hangs up
                k.close()
            threading.Thread(target=h,daemon=True).start()
    threading.Thread(target=loop,daemon=True).start()
def udp(ip,port,fn,replyto=None):
    s=socket.socket(socket.AF_INET,socket.SOCK_DGRAM); s.bind((ip,port))
    def loop():
        while 1:
            try: d,a=s.recvfrom(4096)
            except ConnectionResetError: continue  # Windows, after an answer to a closed port
            r=fn(d)
            if r: s.sendto(r,(a[0],replyto or a[1]))
    threading.Thread(target=loop,daemon=True).start()
def web(ip,port,pages,server='fake',tls=False):
    class H(BaseHTTPRequestHandler):
        server_version=server;sys_version=''
        def log_message(*a):0
        def do_GET(s):
            code,b=pages.get(s.path,(404,'none')); s.send_response(code)
            if code==302: s.send_header('Location',b); b=''
            b=b.encode(); s.send_header('Content-Length',str(len(b))); s.end_headers(); s.wfile.write(b)
    v=ThreadingHTTPServer((ip,port),H)
    if tls:
        x=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER); x.load_cert_chain(CERT+'test-cert.pem',CERT+'test-key.pem'); v.socket=x.wrap_socket(v.socket,server_side=True)
    threading.Thread(target=v.serve_forever,daemon=True).start()
def cres(name,info): return lambda d:(b'\x15\0\0\0\1\4\0\3\0\0'+name.encode()).ljust(266,b'\0')+info.encode().ljust(128,b'\0') if len(d)==266 and d[0]==0x14 else None
B='127.0.0.'
udp(B+'11',41794,cres('CP3-LIBRARY-101','CP3 [v1.8001.0187 (Nov 04 2022), #00A1B2C3] @E-00107f0a0b0c'))
web(B+'11',80,{'/':(200,'<title>CP3-LIBRARY-101</title>'),'/Device/DeviceInfo':(200,'{"Device":{"DeviceInfo":{"SerialNumber":"10597059","MacAddress":"00:10:7f:0a:0b:0c"}}}')})
udp(B+'12',41794,cres('AM-3200-00107F111213','AM-3200 [v1.4499.00023 (Jan 01 2021), #1234567] @E-00107f111213'),41794)
tcp(B+'12',41795,lambda k:k.recv(9))
def extron(k):
    k.sendall(b'\r\n(c) Copyright 2020, Extron Electronics, IPCP Pro 350, V3.10, 60-1429-01\r\nTue, 29 Dec 2026 10:00:00\r\n')
    while d:=k.recv(9): k.sendall({b'1I':b'IPCP Pro 350\r\n',b'N':b'60-1429-01\r\n',b'Q':b'3.10\r\n',b'99I':b'A1B2C3D\r\n'}.get(d,b'E10\r\n'))
tcp(B+'13',23,extron)
def locked(k): k.sendall(b'\r\nExtron Electronics\r\nPassword:'); assert not k.recv(9)
tcp(B+'14',23,locked)
def biamp(k):
    for o in (b'\xff\xfd\x18',b'\xff\xfb\x01'):
        k.sendall(o); r=k.recv(3); assert r==b'\xff'+(b'\xfc' if o[1]==0xfd else b'\xfe')+o[2:],r
    k.sendall(b'\r\nWelcome to the Tesira Text Protocol Server\r\n\r\n')
    while d:=k.recv(99): k.sendall(d+(b'+OK "value":"4567890"\r\n' if b'serial' in d else b'+OK "value":"4.7.0.25130"\r\n'))
tcp(B+'15',23,biamp)
def pj(k,a={b'%1CLSS ?\r':b'%1CLSS=2\r',b'%1INF1 ?\r':b'%1INF1=EPSON\r',b'%1INF2 ?\r':b'%1INF2=EPSON L520U\r',b'%2SVER ?\r':b'%2SVER=1.02\r',b'%2SNUM ?\r':b'%2SNUM=X1AB234567C\r'}):
    k.sendall(b'PJLINK 0\r')
    while d:=k.recv(99): k.sendall(a.get(d,d[:6]+b'=ERR1\r'))
def ep(k):
    assert k.recv(99)==b'ESC/VP.net\x10\x03\0\0\0\0'; k.sendall(b'ESC/VP.net\x10\x03\0\0\x20\0')
    assert k.recv(9)==b'SNO?\r'; k.sendall(b'SNO=X1AB234567C\r:')
tcp(B+'16',4352,pj); tcp(B+'16',3629,ep)
tcp(B+'17',4352,lambda k:(k.sendall(b'PJLINK 1 a1b2c3d4\r'),k.recv(9))); tcp(B+'17',3629,lambda k:(k.recv(99),k.sendall(b'ESC/VP.net\x10\x03\0\0\x41\0')))
def mdc(k):
    while d:=k.recv(99):
        assert d[0]==0xaa and sum(d[1:-1])%256==d[-1] and len(d)==5 and d[3]==0
        v={0x8a:b'QM65C',0x0e:b'T-KSU2EWWC-1300.5',0x0b:b'0ABCHNEW123456\0\0'}[d[1]]
        r=bytes((0xff,1,len(v)+2,0x41,d[1]))+v; k.sendall(b'\xaa'+r+bytes((sum(r)%256,)))
tcp(B+'18',1515,mdc); tcp(B+'19',1515,lambda k:(k.sendall(b'MDCSTART<<TLS>>'),k.recv(9)))
web(B+'20',80,{'/':(200,'<title>Cisco Systems, Inc. IP Phone</title>'),'/DeviceInformationX':(200,'<x><MACAddress>AABBCCDDEEFF</MACAddress><HostName>SEPAABBCCDDEEFF</HostName><serialNumber>FCH1234ABCD</serialNumber></x>')})
# A TV whose model looks like a serial number, and one that wrongly gives its serial number as the model.
web(B+'23',8001,{'/api/v2/':(200,'{"device":{"name":"[TV] Room 204","modelName":"UN99ZZ123DEMOX"}}')})
web(B+'23',80,{'/':(200,'<title>UN99ZZ123DEMOX 0DEMO1234567X</title>')})
web(B+'24',8001,{'/api/v2/':(200,'{"device":{"name":"x","modelName":"0DEMO7654321Y"}}')})
if not os.path.exists(CERT+'test-cert.pem'): print('No tests/test-cert.pem and test-key.pem, so .21 has no secure page. Make them with openssl.')
else: web(B+'21',443,{'/':(302,'/login'),'/login':(200,'<title>ScreenBeam Room 204</title><td>Serial Number</td><td>SB99887766</td> 10.1.2.3')},tls=True)
def silent(k): k.recv(9); time.sleep(20)
tcp(B+'22',23,silent); tcp(B+'22',1515,silent); tcp(B+'22',4352,silent); tcp(B+'22',3629,silent); tcp(B+'22',80,silent)
if __name__=='__main__': time.sleep(9999)
