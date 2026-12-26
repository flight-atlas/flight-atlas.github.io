"""Minimal read-only BIFF8 (.xls) reader."""
import struct
U=struct.unpack_from
def stream(p):
    b=open(p,'rb').read(); ss=1<<U('<H',b,30)[0]; ms=1<<U('<H',b,32)[0]
    nfat,=U('<I',b,44); dirs,=U('<I',b,48); cut,=U('<I',b,56); mf,=U('<I',b,60); dif,nd=U('<II',b,68)
    sec=lambda i:b[(i+1)*ss:(i+2)*ss]
    fl=list(U('<109I',b,76)); 
    while dif<0xFFFFFFFA:
        s=U('<%dI'%(ss//4),sec(dif)); fl+=s[:-1]; dif=s[-1]
    fat=[]
    for i in fl[:]:
        if i<0xFFFFFFFA: fat+=U('<%dI'%(ss//4),sec(i))
    def chain(i):
        o=[]
        while i<0xFFFFFFFA: o.append(sec(i)); i=fat[i]
        return b''.join(o)
    d=chain(dirs); ents=[]
    for k in range(0,len(d),128):
        n,=U('<H',d,k+64)
        if n: ents.append((d[k:k+n-2].decode('utf-16le'),U('<I',d,k+116)[0],U('<I',d,k+120)[0]))
    root=ents[0]
    for n,st,sz in ents:
        if n in('Workbook','Book'):
            if sz>=cut: return chain(st)[:sz]
            mini=chain(root[1]); m=chain(mf); mfat=U('<%dI'%(len(m)//4),m); o=b''
            while st<0xFFFFFFFA: o+=mini[st*ms:(st+1)*ms]; st=mfat[st]
            return o[:sz]
def recs(w,pos=0):
    while pos+4<=len(w):
        t,l=U('<HH',w,pos); yield pos,t,w[pos+4:pos+4+l]; pos+=4+l
def sst(chunks):
    out=[]; ci=0; p=8; n=U('<I',chunks[0],4)[0]
    def need():
        nonlocal ci,p
        while p>=len(chunks[ci]): ci+=1; p=0
    def raw(k):
        nonlocal p
        o=b''
        while k:
            need(); x=chunks[ci][p:p+k]; o+=x; p+=len(x); k-=len(x)
        return o
    for _ in range(n):
        ln,=U('<H',raw(2)); f=raw(1)[0]
        rt=U('<H',raw(2))[0] if f&8 else 0; ex=U('<I',raw(4))[0] if f&4 else 0
        wide=f&1; s=''
        while ln:
            if p>=len(chunks[ci]): ci+=1; p=0; wide=chunks[ci][p]&1; p+=1
            av=(len(chunks[ci])-p)//(2 if wide else 1); k=min(ln,av); nb=k*(2 if wide else 1)
            s+=chunks[ci][p:p+nb].decode('utf-16le' if wide else 'latin-1'); p+=nb; ln-=k
        raw(rt*4+ex); out.append(s)
    return out
def rk(v):
    x=(v>>2)-(1<<30 if v&0x80000000 else 0) if v&2 else struct.unpack('<d',struct.pack('<Q',(v&0xFFFFFFFC)<<32))[0]
    return x/100 if v&1 else x
def read(p):
    w=stream(p); R=list(recs(w)); sheets=[]; strs=[]; xfs=[]; fm={}; d1904=0
    for i,(pos,t,d) in enumerate(R):
        if t==0x85:
            n=d[6]; nm=d[8:8+n*2].decode('utf-16le') if d[7]&1 else d[8:8+n].decode('latin-1'); sheets.append((nm,U('<I',d)[0],d[5]))
        elif t==0x22: d1904=U('<H',d)[0]
        elif t==0xE0: xfs.append(U('<H',d,2)[0])
        elif t==0x41E:
            n=U('<H',d,2)[0]; fm[U('<H',d)[0]]=d[5:5+n*2].decode('utf-16le') if d[4]&1 else d[5:5+n].decode('latin-1')
        elif t==0xFC:
            c=[d]; j=i+1
            while R[j][1]==0x3C: c.append(R[j][2]); j+=1
            strs=sst(c)
    out={}
    for nm,off,ty in sheets:
        if ty: continue
        cells={}; last=None
        for pos,t,d in recs(w,off):
            if t==0x0A: break
            def put(r,c,x,v): cells[(r,c)]=(v,fm.get(xfs[x],xfs[x]))
            if t==0xFD: r,c,x,i=U('<HHHI',d); put(r,c,x,strs[i])
            elif t==0x203: r,c,x,v=U('<HHHd',d); put(r,c,x,v)
            elif t==0x27E: r,c,x,v=U('<HHHI',d); put(r,c,x,rk(v))
            elif t==0xBD:
                r,c=U('<HH',d)
                for k in range((len(d)-6)//6): x,v=U('<HI',d,4+k*6); put(r,c+k,x,rk(v))
            elif t==6:
                r,c,x=U('<HHH',d)
                if d[12:14]==b'\xff\xff': last=(r,c,x)
                else: put(r,c,x,U('<d',d,6)[0])
            elif t==0x207 and last:
                n=U('<H',d)[0]; put(*last,d[3:3+n*2].decode('utf-16le') if d[2]&1 else d[3:3+n].decode('latin-1')); last=None
        out[nm]=cells
    return out,d1904
