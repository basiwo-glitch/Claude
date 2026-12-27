import lab,numpy as np,pickle
from lab import *
from tools import ct,ts,MAJ
import warnings; warnings.filterwarnings('ignore')
d=lab.load(); coins=list(d); maj=np.array([c in MAJ for c in coins])
def rmax(x,n):
    from numpy.lib.stride_tricks import sliding_window_view as w
    o=np.full(len(x),np.nan); 
    if len(x)>n: o[n:]=w(x,n)[:-1].max(1)
    return o
def rmin(x,n): return -rmax(-x,n)
def net(a,fee,slip=(3e-4,4.5e-4),fund=.0002/8):
    ci=a[:,0].astype(int); rt=2*fee+2*np.where(maj[ci],slip[0],slip[1]); h=(a[:,3]-a[:,2])/3600
    return a[:,4]-rt*a[:,5]-np.where(a[:,1]<0,fund,0)*h*a[:,5]
btc=d['BTC']['1d']; bt=btc.candles.t+86400
def btcreg(tt,n=50):
    from app.indicators import ema
    e=ema(btc.c,n); lab_=np.where(btc.c>e,1,-1); i=np.searchsorted(bt,tt,side='right')-1
    return np.where(i>=0,lab_[np.maximum(i,0)],0)
def don(tf,N,sl,tp,hold,trail,reg=None,volf=None,own=None):
    R=[]
    for ci,c in enumerate(coins):
        ind=d[c].get(tf)
        if ind is None or len(ind.c)<N+60: continue
        t=ind.candles.t+TF_SECONDS[tf]; hh=rmax(ind.h,N); ll=rmin(ind.l,N); pc=np.r_[np.nan,ind.c[:-1]]
        up=(ind.c>hh); dn=(ind.c<ll)
        if reg: g=btcreg(t,reg); up&=g>0; dn&=g<0
        if own: tr=daily_trend_at(d[c]['1d'],t); up&=tr>0; dn&=tr<0
        if volf: up&=ind.vol_ratio>=volf; dn&=ind.vol_ratio>=volf
        up[:60]=False; dn[:60]=False
        for sd,en in (('long',up),('short',dn)):
            s=1 if sd=='long' else -1
            ei,xi,r,er=rep(ind,en,ind.c-s*sl*ind.atr,ind.c+s*tp*ind.atr,sd,hold,trail)
            if len(ei): R.append(np.c_[np.full(len(ei),ci),np.full(len(ei),s),t[ei],t[xi],r,er])
    return np.concatenate(R)
DEV=ts('2026-07-01')
def show(name,a,fee=.001,hold=False):
    r=net(a,fee); t=a[:,2]; m=t<DEV if not hold else t>=DEV; r=r[m];t=t[m];s=a[m,1]
    Y=[('23',ts('2023-01-01'),ts('2024-01-01')),('24',ts('2024-01-01'),ts('2025-01-01')),('25',ts('2025-01-01'),ts('2026-01-01')),('26H1',ts('2026-01-01'),DEV)] if not hold else [('26H2',DEV,ts('2027-01-01'))]
    print(f"{name:44s} {r.mean():+.3f} n={len(r):5d} tW={ct(r,t,7):+.1f} L{r[s>0].mean():+.2f} S{r[s<0].mean():+.2f} | "+' '.join(f"{n}:{r[q].mean():+.2f}({q.sum()})" for n,x,y in Y if (q:=(t>=x)&(t<y)).sum()))
if __name__=='__main__':
    for tf,Ns,h in (('1d',(20,55),60),('4h',(60,120,240),240),('1h',(120,240,480),480)):
        for N in Ns:
            for sl in (2.,3.,4.):
                show(f'{tf} Donchian{N} SL{sl:.0f} trail', don(tf,N,sl,20.,h,1))
