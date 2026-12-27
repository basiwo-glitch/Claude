import numpy as np,pickle,datetime as D
coins,T=pickle.load(open('/tmp/lab/trades.pkl','rb')); MAJ={'BTC','ETH','SOL','XRP','BNB','DOGE'}
maj=np.array([c in MAJ for c in coins])
def net(a,fee=.001,slip=(3e-4,4.5e-4),fund=.0002/8):
    ci=a[:,0].astype(int); rt=2*fee+2*np.where(maj[ci],slip[0],slip[1])
    hrs=(a[:,3]-a[:,2])/3600
    return a[:,4]-rt*a[:,5]-np.where(a[:,1]<0,fund,0)*hrs*a[:,5]
def ct(r,t,days=1):  # t-stat clustered by day of entry
    if len(r)<5: return 0.
    k=np.unique((t//(86400*days)).astype(int),return_inverse=True)[1]; e=r-r.mean(); s=np.bincount(k,e)
    v=np.sqrt((s**2).sum())/len(r); return r.mean()/v if v>0 else 0.
def ts(s): return D.datetime.fromisoformat(s+'+00:00').timestamp()
