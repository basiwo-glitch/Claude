from cand import *
import tools, collections
T=dict(tools.T)
for N in (120,180,240):
    for sl in (2.,3.):
        for own in (0,1): T[('swing','4h',sl,N,1,own,1)]=don('4h',N,sl,20.,240,1,own=own or None)
T={k:v[np.argsort(v[:,2])] for k,v in T.items()}; Nn={k:tools.net(v) for k,v in T.items()}
by=collections.defaultdict(list)
for k in T: by[k[0]].append(k)
W=7*86400
def sim(days,tmin,parts,verbose=True,start=ts('2025-04-06'),end=ts('2026-12-26'),step=W,only=None):
    res=[];on=tot=0;pick=collections.Counter(); w=start
    while w<end:
        a=w-days*86400
        for sn,ks in by.items():
            if only and sn not in only: continue
            tot+=1; best=None
            for k in ks:
                t=T[k][:,2]; i,j=np.searchsorted(t,[a,w]); ok=T[k][i:j,3]<=w; r=Nn[k][i:j][ok]; tt=t[i:j][ok]
                if len(r)<100 or r.mean()<.05: continue
                q=np.minimum(((tt-a)/(w-a)*4).astype(int),3); pm=[r[q==z].mean() if (q==z).sum()>=10 else -1 for z in range(4)]
                if sum(x>0 for x in pm)<parts: continue
                s=ct(r,tt,7)
                if s>=tmin and (best is None or s>best[0]): best=(s,k)
            if best:
                k=best[1]; on+=1; pick[k[:2]]+=1; i,j=np.searchsorted(T[k][:,2],[w,w+step])
                for q in range(i,j): res.append((T[k][q,2],Nn[k][q],T[k][q,1]))
        w+=step
    if not res: print(f'{days}d t>={tmin} {parts}/4: nichts aktiv'); return
    r=np.array([x[1] for x in res]);t=np.array([x[0] for x in res]); h=t>=DEV
    print(f'{days}d t>={tmin} {parts}/4: aktiv {on}/{tot}, Folgewoche {r.mean():+.3f} R n={len(r)} t={ct(r,t,7):+.1f} | bis Jun26 {r[~h].mean() if (~h).any() else 0:+.3f} ({(~h).sum()}) | Jul-Dez26 {r[h].mean() if h.any() else 0:+.3f} ({h.sum()})',dict(pick.most_common(5)))
if __name__=='__main__':
    for days in (365,540):
        for tm in (1.,1.65,2.): 
            for parts in (3,4): sim(days,tm,parts)
