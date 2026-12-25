"""A pretend building network for trying scans: Linux, as root.  python3 fake_network.py

Then run the app inside it:  ip netns exec pc python3 ../app/main.py
It removes every existing network namespace first.
"""
import subprocess as sp,json,os
HERE=os.path.dirname(os.path.abspath(__file__))
if not os.path.exists(HERE+'/test-key.pem'): sp.run(['openssl','req','-x509','-newkey','rsa:2048','-nodes','-days','3650','-subj','/CN=fake device','-keyout',HERE+'/test-key.pem','-out',HERE+'/test-cert.pem'],check=True,stderr=sp.DEVNULL)
def r(*a,ok=False): 
    p=sp.run(a,capture_output=True,text=True)
    if p.returncode and not ok: print(a,p.stderr)
for l in sp.run(['ip','netns'],capture_output=True,text=True).stdout.split('\n'):
    if l: r('ip','netns','del',l.split()[0],ok=True)
r('ip','link','del','v0',ok=True); r('ip','netns','add','lan'); L=lambda *a:r('ip','netns','exec','lan',*a)
L('ip','link','add','br0','type','bridge'); L('ip','link','set','br0','up'); L('ip','link','set','lo','up')
def node(n,ips,mac,quiet=False,dev=None):
    r('ip','netns','add',n); r('ip','link','add','p'+n,'netns','lan','type','veth','peer','name','eth0','netns',n)
    L('ip','link','set','p'+n,'master','br0','up'); N=lambda *a:r('ip','netns','exec',n,*a)
    N('ip','link','set','eth0','address',mac); N('ip','link','set','lo','up'); N('ip','link','set','eth0','up')
    for i in ips: N('ip','addr','add',i,'dev','eth0')
    if quiet: N('sysctl','-qw','net.ipv4.icmp_echo_ignore_all=1')
    if dev is not None: sp.Popen(['ip','netns','exec',n,'python3',os.path.join(HERE,'fake_device.py'),json.dumps(dev)],stdout=sp.DEVNULL,stderr=sp.DEVNULL,start_new_session=True)
node('pc',['10.40.39.200/21'],'02:aa:00:00:00:01')
node('d1',['10.40.32.10/21'],'00:05:a6:00:00:01',dev={'banner':{'23':'\xff\xfb\x01\r\n(c) Copyright 2019, Extron Electronics, IPCP Pro 350M, V3.07.0000-b002, 60-1429-01\r\nMon, 21 Dec 2026\r\n','22':'SSH-2.0-OpenSSH_7.4\r\n'},'http':[80],'code':401,'realm':'Extron','html':'<html><title>Login required</title>'})
node('d2',['10.40.32.12/21'],'9c:ae:d3:00:00:02',dev={'pj':1,'http':[80],'https':[443],'redir':1,'html':'<title>EPSON  Web &amp; Control</title>'})
node('d3',['10.40.32.34/21'],'10:65:a3:00:00:03',quiet=True)
node('d4',['10.40.32.60/21'],'00:12:5f:00:00:04',dev={'http':[8080],'html':'<title><img src=x onerror=alert(1)>=cmd|calc</title>'})
node('d5',['10.40.32.90/21'],'e0:46:ee:00:00:05',dev={})
node('d6',['10.40.32.20/21'],'24:7e:12:00:00:06',dev={})
node('d7',['10.40.33.77/21'],'da:11:22:33:44:55',dev={'nb':1})
node('d8',['10.40.32.44/21'],'00:1e:c5:00:00:07',dev={'banner':{'22':''}})
node('d9',['10.40.32.17/21'],'00:05:a6:00:00:08',dev={'http':[80],'html':'x'*3000})
node('h1',['10.40.33.80/21'],'f4:f5:d8:00:00:09',dev={'cast':1})
node('h2',['10.40.33.81/21'],'b0:a7:37:00:00:0a',dev={'ssdp':'10.40.33.81','http':[8060],'html':'<root><friendlyName>Den Roku</friendlyName><manufacturer>Roku</manufacturer><modelName>Roku Ultra</modelName></root>'})
