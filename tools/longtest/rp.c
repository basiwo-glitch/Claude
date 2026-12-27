#include <math.h>
// non-overlapping trades, same logic as Strategy.replay
int replay(int n,const double*o,const double*h,const double*l,const double*c,const unsigned char*en,
 const double*sla,const double*tpa,int side,int hold,int trail,int*ei,int*xi,double*rr,double*er){
 int k=0,busy=-1;
 for(int i=0;i<n-1;i++){ if(!en[i]||i<=busy)continue;
  double e=c[i],s=sla[i],t=tpa[i],risk=fabs(e-s),ext=e; if(!(risk>0)||!isfinite(risk)||!isfinite(t))continue;
  double r=NAN;int xj=-1;int last=i+hold<n-1?i+hold:n-1;
  for(int j=i+1;j<=last;j++){
   if(side>0){ if(l[j]<=s)r=((s<o[j]?s:o[j])-e)/risk; else if(h[j]>=t)r=(t-e)/risk; }
   else { if(h[j]>=s)r=(e-(s>o[j]?s:o[j]))/risk; else if(l[j]<=t)r=(e-t)/risk; }
   if(!isnan(r)){xj=j;break;}
   if(trail){ if(side>0){ if(h[j]>ext)ext=h[j]; if(ext-e>=risk&&ext-risk>s)s=ext-risk; }
              else { if(l[j]<ext)ext=l[j]; if(e-ext>=risk&&ext+risk<s)s=ext+risk; } } }
  if(isnan(r)){ if(i+hold<=n-1){xj=i+hold; r=(side>0?c[xj]-e:e-c[xj])/risk;} else continue; }
  ei[k]=i;xi[k]=xj;rr[k]=r;er[k]=e/risk;k++;busy=xj; }
 return k; }
