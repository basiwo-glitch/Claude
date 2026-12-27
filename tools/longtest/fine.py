# same 4h entries, but exits simulated on 15m / 1h bars like the live monitor (stop moves inside the 4h bar)
from cand import *
import sys
def fine(tf):
    f=TF_SECONDS['4h']//TF_SECONDS[tf]; A4=[];Af=[]
    for ci,c in enumerate(coins):
        h4=d[c]['4h']; x=d[c].get(tf)
        if x is None: continue
        t=h4.candles.t+14400; hh=rmax(h4.h,180); ll=rmin(h4.l,180); tr=daily_trend_at(d[c]['1d'],t)
        for s,sd,en in ((1,'long',(h4.c>hh)&(tr>0)),(-1,'short',(h4.c<ll)&(tr<0))):
            en=en.copy(); en[:200]=False; en&=(t>=x.candles.t[0]+86400)
            sl=h4.c-s*2*h4.atr; tp=h4.c+s*20*h4.atr
            ei,xi,r,er=rep(h4,en,sl,tp,sd,240,1); A4.append(np.c_[np.full(len(ei),ci),np.full(len(ei),s),t[ei],t[xi],r,er])
            j=np.searchsorted(x.candles.t+TF_SECONDS[tf],t); ok=(j<len(x.c)); e2=np.zeros(len(x.c),bool); s2=np.full(len(x.c),np.nan); t2=s2.copy()
            k=np.flatnonzero(en&ok); k=k[(x.candles.t[j[k]]+TF_SECONDS[tf])==t[k]]
            e2[j[k]]=True; s2[j[k]]=sl[k]; t2[j[k]]=tp[k]
            ei,xi,r,er=rep(x,e2,s2,t2,sd,240*f,1); tt=x.candles.t+TF_SECONDS[tf]; Af.append(np.c_[np.full(len(ei),ci),np.full(len(ei),s),tt[ei],tt[xi],r,er])
    for n,a in (('4h-Exits',np.concatenate(A4)),(tf+'-Exits',np.concatenate(Af))):
        r=net(a,.001); print(tf,n,f'{r.mean():+.3f} R n={len(r)} Treffer {(r>0).mean():.2f}')
fine('1h'); fine('15m')
