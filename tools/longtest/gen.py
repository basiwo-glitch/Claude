import lab,numpy as np,copy,pickle,time
from lab import *
GRID_TF={"daytrading":["15m","1h"],"momentum":["1h","4h","1d"],"trend":["4h","1d"],"breakout":["1h","4h","1d"],"mean_reversion":["15m","1h","4h"]}
d=lab.load(); MAJ={'BTC','ETH','SOL','XRP','BNB','DOGE'}
rows={}; t0=time.time(); coins=list(d)
for ci,c in enumerate(coins):
    m=d[c]
    for sn,tfs in GRID_TF.items():
        base=STR[sn]
        for tf in tfs:
            ind=m.get(tf)
            if ind is None or len(ind.c)<base.warmup+100: continue
            tr=daily_trend_at(m['1d'],ind.candles.t+TF_SECONDS[tf]) if tf!='1d' else None
            lo,sh=base.entries(ind); ct=ind.candles.t+TF_SECONDS[tf]
            for filt in ((0,1) if tr is not None else (0,)):
                for side,raw in (('long',lo),('short',sh)):
                    en=raw&htf_allows(tr,side) if filt else raw
                    for slv in (1.5,2.,3.):
                        for tpv in ([None] if sn=='mean_reversion' else (2.,3.,4.,6.)):
                            s=copy.copy(base); s.sl_atr=slv
                            if tpv: s.tp_atr=tpv
                            sl,tp=s.levels(ind,side)
                            for hold in (1,2):
                                for trail in (0,1):
                                    ei,xi,r,er=rep(ind,en,sl,tp,side,base.max_hold_bars*hold,trail)
                                    if len(ei): rows.setdefault((sn,tf,slv,tpv,trail,filt,hold),[]).append(np.c_[np.full(len(ei),ci),np.full(len(ei),1 if side=='long' else -1),ct[ei],ct[xi],r,er])
out={k:np.concatenate(v) for k,v in rows.items()}
pickle.dump((coins,out),open('trades.pkl','wb')); print(len(out),sum(map(len,out.values())),round(time.time()-t0),'s')
