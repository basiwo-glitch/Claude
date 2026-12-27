import os,sys,time
os.environ.update(DATABASE_URL='sqlite:////tmp/lab/e2e2.db',LOG_DIR='/tmp/lab/logs',DASHBOARD_PASSWORD='secret',LOG_LEVEL='ERROR',MAX_OPEN_POSITIONS='15',EXTRA_ACCOUNTS='X:0',KRAKEN_ACCOUNTS='KRAKEN_100:100',ENABLE_STOCKS='false',NTFY_TOPIC='',BINANCE_HOSTS='http://127.0.0.1:9')
if os.path.exists('/tmp/lab/e2e2.db'): os.remove('/tmp/lab/e2e2.db')
sys.path.insert(0,'/opt/ai-trader'); sys.path.insert(0,'/tmp/lab')
import numpy as np, lab
from lab import *
from app import clock, db, venues
from app.data.base import Candles,Ticker,MarketDataProvider,DataError
from app.data.hub import MarketData
from app.data.fx import FxService
D=lab.load(); NM={'kPEPE':'PEPE','kBONK':'BONK','kSHIB':'SHIB'}; S={NM.get(c,c)+'USDT':m for c,m in D.items()}
venues.tradeable=lambda v,refresh_sec=0: frozenset(S)
T=[ts for ts in [0]]
class P(MarketDataProvider):
    name='hist'; asset_class='crypto'
    def list_tickers(self):
        out=[]; t=clock.now()
        for s,m in S.items():
            x=m['1h']; i=np.searchsorted(x.candles.t+3600,t,side='right')-1
            if i<48 or t-x.candles.t[i]>7300: continue
            v=x.candles.v[i-23:i+1]*x.c[i-23:i+1]
            out.append(Ticker(symbol=s,asset_class='crypto',price=float(x.c[i]),change_pct=float(x.c[i]/x.c[i-24]-1)*100,quote_volume=max(float(v.sum())*5,2.1e7),high=float(x.h[i-23:i+1].max()),low=float(x.l[i-23:i+1].min()),quote_ccy='USDT',ts=t))
        return out
    def candles(self,s,tf,limit=500):
        m=S.get(s,{}).get(tf)
        if m is None: raise DataError('n/a')
        k=m.candles; n=np.searchsorted(k.t+TF_SECONDS[tf],clock.now()+1,side='right'); a=max(0,n-limit)
        return Candles(s,tf,k.t[a:n],k.o[a:n],k.h[a:n],k.l[a:n],k.c[a:n],k.v[a:n],'hist')
    def last_price(self,s):
        x=S[s]['15m']; i=np.searchsorted(x.candles.t+900,clock.now()+1,side='right')-1; return float(x.c[i]),clock.now()
    def quote_ccy(self,s): return 'USDT'
    def is_market_open(self,s,now=None): return True
import datetime as dt
t0=dt.datetime.fromisoformat(sys.argv[1]+'T00:00:00+00:00').timestamp()+60; t1=dt.datetime(2026,12,26,18,tzinfo=dt.timezone.utc).timestamp()
now=[t0]; clock.set_clock(now)
db.init_db()
from app.engine.orchestrator import Orchestrator
md=MarketData(providers={'crypto':P()},fx=FxService(fixed={'USD':.92,'USDT':.92}))
o=Orchestrator(md); w=time.time(); n=0
while now[0]<t1:
    r=o.run_cycle(); n+=1
    if r['status']!='ok': print(r); break
    if n in (1,): print(r)
    for _ in range(8): now[0]+=1800; o.run_monitor()
from app.db import *
from app.engine.portfolio import get_account,account_snapshot
with session_scope() as s:
    for a in o.accounts:
        x=account_snapshot(s,get_account(s,a)); q=s.query(Position).filter(Position.account==a,Position.status=='closed').all()
        print(f"{a:11s} {x['equity']:9.2f}  Trades {len(q)} Gewinner {sum(p.pnl_eur>0 for p in q)} offen {x['open_positions']} O R {np.mean([p.r_multiple for p in q]) if q else 0:+.2f}", {p.strategy for p in q})
print(n,'Zyklen',round(time.time()-w),'s')
