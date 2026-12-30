# Gera app/src/mapa/geo.json a partir do OpenStreetMap (© colaboradores, ODbL)
import json,math,re,sys,os
import shapely
from shapely.geometry import LineString,Polygon,box,Point
from shapely.ops import unary_union,polygonize,linemerge,polylabel
from shapely.strtree import STRtree
N,O,K=-22.67,-43.30,5000
S,L=-23.06,-43.0
P=lambda la,lo:((lo-O)*math.cos(math.radians(N))*K,(N-la)*K)
W,H=P(S,L);cx=box(0,0,W,H)
J=lambda n:json.load(open(f'geo/{n}.json',encoding='utf8'))['elements']
ln=lambda g:LineString([P(p['lat'],p['lon']) for p in g])
polis=lambda g:[p for p in getattr(g,'geoms',[g]) if p.geom_type=='Polygon']
def d(p,c=0): return 'M'+'L'.join(f'{x:.{c}f} {y:.{c}f}' for x,y in list(p.coords)[:-1])+'Z'
def dp(g,mn=0,c=1): return ''.join(d(r,c) for p in polis(g) if p.area>mn for r in[p.exterior,*[i for i in p.interiors if Polygon(i).area>6]])
def area(e):
    if e['type']=='way':
        g=e.get('geometry',[]);return Polygon([P(p['lat'],p['lon']) for p in g]).buffer(0) if len(g)>3 else None
    f=[ln(m['geometry']) for m in e.get('members',[]) if m['type']=='way' and m.get('role')!='inner' and len(m.get('geometry',[]))>1]
    return unary_union(list(polygonize(unary_union(f)))) if f else None
# terra: à esquerda do sentido da linha de costa
ls=[ln(x['geometry']) for x in J('gb') if len(x.get('geometry',[]))>1]
ps=list(polygonize(unary_union([*[l.intersection(cx) for l in ls],cx.boundary])));v=[0]*len(ps);t=STRtree(ps)
for l in ls:
    for(x1,y1),(x2,y2) in zip(l.coords,l.coords[1:]):
        q=math.hypot(x2-x1,y2-y1)
        if q<.3: continue
        for sg in(1,-1):
            for i in t.query(Point((x1+x2)/2+(y2-y1)/q*.03*sg,(y1+y2)/2-(x2-x1)/q*.03*sg),predicate='within'): v[i]+=sg
terra=unary_union([p for p,k in zip(ps,v) if k>0])
aterro=unary_union([ln(x['geometry']).buffer(11) for x in J('verde') if x['tags'].get('aeroway')=='runway'])
terra=terra.union(aterro.intersection(cx).difference(terra)).buffer(5).buffer(-5).union(terra)
nome,ar=[],[]
for e in J('bairros'):
    if e['tags']['admin_level']!='10': continue
    g=area(e)
    if g is None or g.is_empty: continue
    g=g.intersection(terra)
    if g.area<8: continue
    nome.append(re.sub(r' [IV]+$','',e['tags'].get('name','')).replace(' (Ilha)',''));ar.append(g)
# tira sobreposições e simplifica com as bordas compartilhadas
livre=[];usado=Polygon()
for g in ar: livre.append(g.difference(usado).buffer(0));usado=usado.union(g)
sim=list(shapely.coverage_simplify(livre,1.6,simplify_boundary=True))
viz=STRtree(sim);cor=[-1]*len(sim)
for i in sorted(range(len(sim)),key=lambda i:-sim[i].area):
    u=[cor[j] for j in viz.query(sim[i].buffer(.6),predicate='intersects') if j!=i];cont=[u.count(c) for c in range(6)];m=min(cont);cor[i]=[c for c in range(6) if cont[c]==m][i%cont.count(m)]
bairros=[]
for n,g,c in zip(nome,sim,cor):
    pp=polis(g)
    if not pp: continue
    M=max(pp,key=lambda p:p.area);c0=polylabel(M,1);bairros.append({'n':n,'c':c,'d':dp(g,1.5),'x':round(c0.x),'y':round(c0.y),'a':round(M.area)})
bairros.sort(key=lambda b:-b['a'])
T=terra.simplify(.8)
mata,praia,pista,ponte=[],[],[],[]
for e in J('verde'):
    k=e['tags']
    if k.get('highway')=='motorway' and 'Ponte' in k.get('name',''): ponte.append(ln(e['geometry']));continue
    if k.get('aeroway')=='runway': pista.append(ln(e['geometry']).simplify(1));continue
    if k.get('natural') in('tree_row','wetland') or 'highway' in k: continue
    g=area(e)
    if g is None or g.is_empty: continue
    (praia if k.get('natural')=='beach' else mata).append(g)
mata=unary_union(mata).buffer(1.2).buffer(-1.2).intersection(terra).simplify(1.6)
praia=unary_union(praia).buffer(.6).simplify(.5)
lin=lambda G,c=0:''.join('M'+'L'.join(f'{x:.{c}f} {y:.{c}f}' for x,y in g.coords) for g in getattr(G,'geoms',[G]) if g.geom_type=='LineString')
rj=J('ruas')
def vias(tp,tol,mn):
    G=linemerge(unary_union([ln(w['geometry']) for w in rj if w['tags']['highway'] in tp and len(w['geometry'])>1])).intersection(cx).simplify(tol)
    return lin(shapely.MultiLineString([g for g in G.geoms if g.geom_type=='LineString' and g.length>mn]))
pt=linemerge(unary_union(ponte)) if ponte else None
if pt is not None and pt.geom_type!='LineString': pt=max(pt.geoms,key=lambda g:g.length)
borda=lambda x:max(q[1] for p in polis(T) for q in p.exterior.coords if abs(q[0]-x)<2)
o={'w':round(W),'h':round(H),'esq':round(borda(0)),'dir':round(borda(W)),'terra':dp(T,2),'bairros':bairros,'mata':dp(mata,14),'praia':dp(praia,.8),'pistas':lin(unary_union(pista)),'via':vias(('motorway','trunk'),1.5,12),'rua':vias(('primary','secondary'),2,26),'ponte':lin(pt.simplify(.6),1) if pt is not None else ''}
out=sys.argv[1];open(out,'w',encoding='utf8').write(json.dumps(o,ensure_ascii=False,separators=(',',':')))
print({k:len(json.dumps(x)) for k,x in o.items()},len(bairros),o['ponte'][:80],os.path.getsize(out))
