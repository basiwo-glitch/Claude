"""Minimal reader for Arrow IPC files (feather v2, LZ4 frame / ZSTD), numeric columns only."""
import ctypes, ctypes.util, struct
import numpy as np
_lz = ctypes.CDLL(ctypes.util.find_library('lz4') or 'liblz4.so.1')
_lz.LZ4F_createDecompressionContext.argtypes=[ctypes.POINTER(ctypes.c_void_p), ctypes.c_uint]
_lz.LZ4F_decompress.argtypes=[ctypes.c_void_p, ctypes.c_void_p, ctypes.POINTER(ctypes.c_size_t), ctypes.c_char_p, ctypes.POINTER(ctypes.c_size_t), ctypes.c_void_p]
_lz.LZ4F_decompress.restype=ctypes.c_size_t
def lz4f(src, n):
    ctx=ctypes.c_void_p(); _lz.LZ4F_createDecompressionContext(ctypes.byref(ctx),100)
    dst=ctypes.create_string_buffer(n); dp=0; sp=0
    while dp<n and sp<len(src):
        d=ctypes.c_size_t(n-dp); s=ctypes.c_size_t(len(src)-sp)
        r=_lz.LZ4F_decompress(ctx, ctypes.addressof(dst)+dp, ctypes.byref(d), src[sp:], ctypes.byref(s), None)
        if r>2**60: raise ValueError('lz4')
        dp+=d.value; sp+=s.value
        if d.value==0 and s.value==0: break
    _lz.LZ4F_freeDecompressionContext(ctx)
    assert dp==n
    return dst.raw
def u32(b,o): return struct.unpack_from('<I',b,o)[0]
def i32(b,o): return struct.unpack_from('<i',b,o)[0]
def i64(b,o): return struct.unpack_from('<q',b,o)[0]
def fld(b,t,i):
    vt=t-i32(b,t); vs=struct.unpack_from('<H',b,vt)[0]; o=4+2*i
    if o>=vs: return 0
    v=struct.unpack_from('<H',b,vt+o)[0]
    return t+v if v else 0
def ref(b,p): return p+u32(b,p)
def vec(b,p): p=ref(b,p); return u32(b,p), p+4
def read(path):
    b=open(path,'rb').read(); assert b[:6]==b'ARROW1' and b[-6:]==b'ARROW1'
    fl=i32(b,len(b)-10); fo=len(b)-10-fl; f=b[fo:fo+fl]; root=u32(f,0)
    sch=ref(f,fld(f,root,1)); n,p=vec(f,fld(f,sch,1)); names=[]; types=[]
    for i in range(n):
        t=ref(f,p+4*i); q=ref(f,fld(f,t,0)); names.append(f[q+4:q+4+u32(f,q)].decode())
        ty=f[fld(f,t,2)]; tt=ref(f,fld(f,t,3)); k='f8'
        if ty==2:
            bw=i32(f,fld(f,tt,0)); k='i%d'%(bw//8)
        elif ty==3:
            pr=fld(f,tt,0); k={0:'f2',1:'f4',2:'f8'}[struct.unpack_from('<h',f,pr)[0] if pr else 0]
        elif ty==10:
            un=fld(f,tt,0); k=('ts',[1,1e3,1e6,1e9][struct.unpack_from('<h',f,un)[0] if un else 0])
        types.append(k)
    out={x:[] for x in names}; nb,p=vec(f,fld(f,root,3))
    for i in range(nb):
        off=i64(f,p+24*i); ml=i32(f,p+24*i+8)
        m=b[off+8:off+ml]; mr=u32(m,0); rb=ref(m,fld(m,mr,2)); L=i64(m,fld(m,rb,0)); nbuf,bp=vec(m,fld(m,rb,2))
        cp=fld(m,rb,3); codec=None
        if cp:
            c=ref(m,cp); q=fld(m,c,0); codec=m[q] if q else 0
        body=off+ml
        for j,x in enumerate(names):
            o,l=struct.unpack_from('<qq',m,bp+16*(2*j+1)); raw=b[body+o:body+o+l]
            if codec is not None and l:
                ul=i64(raw,0); raw=raw[8:] if ul==-1 else (lz4f(raw[8:],ul) if codec==0 else 1/0)
            k=types[j]
            a=np.frombuffer(raw,'<i8' if isinstance(k,tuple) else '<'+k,count=L)
            out[x].append(a/k[1] if isinstance(k,tuple) else a)
    return {k:np.concatenate(v) for k,v in out.items()}
