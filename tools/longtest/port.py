from cand import *
import heapq
def port(a,risk=.005,maxpos=15,mp=.15,gross=.8,dirc=.7,fee=.001,a0=None,a1=None,verbose=''):
    a=a[(a[:,2]>=a0)&(a[:,2]<a1)]; a=a[np.argsort(a[:,2],kind='stable')]; r=net(a,fee)
    rng=np.random.default_rng(0); eq=1.;op=[];cur=[];peak=1.;dd=0;n=0;w=0; used=set()
    for i in range(len(a)):
        t=a[i,2]
        while op and op[0][0]<=t:
            x=heapq.heappop(op); eq+=x[1]; used.discard(x[2]); cur.append((x[0],eq)); peak=max(peak,eq); dd=max(dd,1-eq/peak)
        c=a[i,0]; s=a[i,1]
        if c in used or len(op)>=maxpos or sum(1 for x in op if x[3]==s)>=int(maxpos*dirc): continue
        rk=risk*eq; no=min(rk*a[i,5],mp*eq,gross*eq-sum(x[4] for x in op))
        if no<=.001: continue
        heapq.heappush(op,(a[i,3],no/a[i,5]*r[i],c,s,no)); used.add(c); n+=1; w+=r[i]>0
    while op: x=heapq.heappop(op); eq+=x[1]; cur.append((x[0],eq)); peak=max(peak,eq); dd=max(dd,1-eq/peak)
    print(f'{verbose:42s} {(eq-1)*100:+6.1f} %  maxDD {dd*100:4.1f} %  Trades {n} Treffer {100*w/max(n,1):.0f} %'); return cur
if __name__=='__main__':
    import tools
    sw=don('4h',180,2.,20.,240,1,own=1); al=np.concatenate([tools.T[k] for k in [("momentum","1h",2.,3.,0,1,1),("trend","4h",2.,4.,0,1,1),("breakout","1h",1.5,3.,0,1,1),("mean_reversion","15m",1.5,None,0,1,1)]])
    Y=[('2023 (ab Maerz)','2023-03-01','2024-01-01'),('2024','2024-01-01','2025-01-01'),('2025','2025-01-01','2026-01-01'),('1. Hj. 2026','2026-01-01','2026-07-01'),('2. Hj. 2026','2026-07-01','2026-12-26'),('seit 14.12.','2026-12-14','2026-12-26')]
    for n,x,y in Y:
        port(sw,a0=ts(x),a1=ts(y),verbose=n+' Swing 4h')
        if x>='2025': port(al,a0=ts(x),a1=ts(y),verbose=n+' bisherige Regeln')
