from tools import *
import collections
TFS={'15m':900,'1h':3600,'4h':14400,'1d':86400}
N={k:net(v) for k,v in T.items()}
O={k:np.argsort(v[:,2]) for k,v in T.items()}
T={k:v[O[k]] for k,v in T.items()}; N={k:N[k][O[k]] for k in N}
def win(k,a,b): t=T[k][:,2]; i,j=np.searchsorted(t,[a,b]); return i,j
by=collections.defaultdict(list)
for k in T: by[k[0]].append(k)
W=7*86400
def sim(gate,bars=1000,start=ts('2025-04-06'),end=ts('2026-12-26')):
    res=[]; on=0; tot=0
    w=start
    while w<end:
        for sn,ks in by.items():
            best=None
            for k in ks:
                L=bars*TFS[k[1]]; a=w-L; sp=a+.6*L
                i,j=win(k,a,sp); ok=T[k][i:j,3]<=sp; r=N[k][i:j][ok]
                if len(r)>=40 and (best is None or r.mean()>best[0]): best=(r.mean(),k,sp)
            tot+=1
            if not best or best[0]<.05: continue
            k,sp=best[1],best[2]; i,j=win(k,sp,w); ok=T[k][i:j,3]<=w; r=N[k][i:j][ok]; t=T[k][i:j,2][ok]
            if len(r)<20 or r.mean()<.05: continue
            if gate=='t' and r.mean()/(r.std(ddof=1)/len(r)**.5)<1.28: continue
            if gate=='day' and ct(r,t)<1.28: continue
            on+=1; i,j=win(k,w,w+W)
            for q in range(i,j): res.append((T[k][q,2],N[k][q],T[k][q,1],sn))
        w+=W
    r=np.array([x[1] for x in res]); t=np.array([x[0] for x in res]); s=np.array([x[2] for x in res])
    print(f"gate={gate:5s} Bars={bars}: aktiv {on}/{tot}, Folgewoche {r.mean():+.3f} R, n={len(r)}, t(Tag)={ct(r,t):.1f}, long {r[s>0].mean():+.3f} short {r[s<0].mean():+.3f}, seit 14.12: {r[t>=ts('2026-12-13')].mean() if (t>=ts('2026-12-13')).any() else float('nan'):+.3f} n={(t>=ts('2026-12-13')).sum()}")
    c=collections.defaultdict(list)
    for x in res: c[x[3]].append(x[1])
    print('      ',{a:(round(float(np.mean(b)),3),len(b)) for a,b in c.items()})
for g in ('mean','t','day'): sim(g)
