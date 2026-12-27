import sys, os, ctypes, copy, pickle, numpy as np
sys.path.insert(0,'/opt/ai-trader'); sys.path.insert(0,'/tmp/lab')
import arrow_min as A
from app.data.base import Candles, TF_SECONDS
from app.indicators import compute
from app.strategies.library import *
from app.strategies.base import daily_trend_at, htf_allows, berlin_hours
B='/tmp/hl/d/user_data/data/hyperliquid/futures/'
COINS=[c for c in open('/tmp/lab/coins.txt').read().split() if os.path.exists(B+f'{c}_USDC_USDC-1h-futures.feather')]
STR={s.name:s for s in (Scalping(),DayTrading(),Momentum(),TrendFollowing(),Breakout(),MeanReversion())}
L=ctypes.CDLL('/tmp/lab/rp.so'); D=np.ctypeslib.ndpointer(np.float64); I=np.ctypeslib.ndpointer(np.int32); U=np.ctypeslib.ndpointer(np.uint8)
L.replay.argtypes=[ctypes.c_int,D,D,D,D,U,D,D,ctypes.c_int,ctypes.c_int,ctypes.c_int,I,I,D,D]
def rep(ind,en,sl,tp,side,hold,trail):
    n=len(ind.c); m=int(en.sum())+1
    ei=np.empty(m,np.int32); xi=np.empty(m,np.int32); r=np.empty(m); er=np.empty(m); f=lambda x:np.ascontiguousarray(x,np.float64)
    k=L.replay(n,f(ind.o),f(ind.h),f(ind.l),f(ind.c),en.astype(np.uint8),f(sl),f(tp),1 if side=='long' else -1,hold,int(trail),ei,xi,r,er)
    return ei[:k],xi[:k],r[:k],er[:k]
def load():
    p='/tmp/lab/ind.pkl'
    if os.path.exists(p): return pickle.load(open(p,'rb'))
    out={}
    for c in COINS:
        m={}
        for tf in ('15m','1h','4h','1d'):
            fn=B+f'{c}_USDC_USDC-{tf}-futures.feather'
            if not os.path.exists(fn): continue
            d=A.read(fn); ok=d['volume']>=0
            if len(d['date'])<100: continue
            # start after listing: drop leading zero-volume prehistory
            nz=np.flatnonzero(d['volume']>0); s=nz[0] if len(nz) else 0
            m[tf]=compute(Candles(c,tf,*[np.asarray(d[k][s:],float) for k in ('date','open','high','low','close','volume')]))
        if '1h' in m and '1d' in m: out[c]=m
    pickle.dump(out,open(p,'wb')); return out
def cost(qv):  # round trip as fraction: 2*fee + 2*slip
    m=3 if qv<20e6 else 1.5 if qv<100e6 else 1
    return m
