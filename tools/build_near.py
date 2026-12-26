# 읍·면·동마다 가장 가까운 기상청 ASOS 관측소(자료 파일이 있는 곳)를 짝지어 near.json을 만든다
# 입력: stations.csv(저장소), stations_geo.csv(관측지점정보에서 뽑은 위경도), 단기예보 격자_위경도 엑셀
import csv,json,math,sys,collections
import pandas as pd
repo,geo,xlsx,idxp,out=sys.argv[1:6]
st={r['stnId']:r for r in csv.DictReader(open(repo+'/stations.csv',encoding='utf-8'))}
g={r['stnId']:r for r in csv.DictReader(open(geo,encoding='utf-8'))}
keys=json.load(open(idxp,encoding='utf-8'))['keys']
per_sido=collections.Counter(r['시도'] for r in st.values() if r['광역']!='고랭지')
C=[]
for i,r in st.items():
    if r['광역']=='고랭지':continue          # 고랭지 관측소는 「고랭지」 체크한 사람만 따로 씀
    k=f"{r['시도']} {r['시군']}" if r['시군'] else (r['시도'] if per_sido[r['시도']]==1 else None)
    if not k or k not in keys:continue
    C.append((i,r['stnNm'],k,float(g[i]['lat']),float(g[i]['lon'])))
def km(a,b,c,d):
    p=math.pi/180;x=math.sin((c-a)*p/2)**2+math.cos(a*p)*math.cos(c*p)*math.sin((d-b)*p/2)**2;return 6371*2*math.asin(math.sqrt(x))
SH={'서울특별시':'서울','부산광역시':'부산','대구광역시':'대구','인천광역시':'인천','대전광역시':'대전','울산광역시':'울산','세종특별자치시':'세종','경기도':'경기','강원특별자치도':'강원','충청북도':'충북','충청남도':'충남','전북특별자치도':'전북','경상북도':'경북','경상남도':'경남','제주특별자치도':'제주'}
GJ={'동구','서구','남구','북구','광산구'}
d=pd.read_excel(xlsx)
T=collections.defaultdict(lambda:collections.defaultdict(dict));agg=collections.defaultdict(list)
for _,r in d.iterrows():
    a=r['1단계'];b=r['2단계'] if isinstance(r['2단계'],str) else '';c=r['3단계'] if isinstance(r['3단계'],str) else ''
    if a=='전남광주통합특별시':s='광주' if b in GJ else '전남'
    elif a in SH:s=SH[a]
    else:continue
    if not b and not c:continue
    lat,lon=float(r['위도(초/100)']),float(r['경도(초/100)'])
    best=min(C,key=lambda x:km(lat,lon,x[3],x[4]));e=[best[2],best[1],round(km(lat,lon,best[3],best[4]),1),int(r['격자 X']),int(r['격자 Y'])]  # 끝 둘: 단기예보 격자
    if s=='세종':b='세종시'
    T[s][b][c]=e
    m=next((b[:j+1] for j,ch in enumerate(b) if ch=='시' and j<len(b)-1 and b.endswith('구')),None)
    if m and c:T[s][m].setdefault(c,e)            # 「고양시」처럼 구를 빼고 적어도 찾게
    if m and not c:agg[(s,m)].append((lat,lon,int(r['격자 X']),int(r['격자 Y'])))
for (s,m),L in agg.items():
    lat=sum(x[0] for x in L)/len(L);lon=sum(x[1] for x in L)/len(L);best=min(C,key=lambda x:km(lat,lon,x[3],x[4]))
    T[s][m][''] = [best[2],best[1],round(km(lat,lon,best[3],best[4]),1),L[0][2],L[0][3]]
json.dump({'v':2,'t':T},open(out,'w',encoding='utf-8'),ensure_ascii=False,separators=(',',':'))
n=sum(len(v) for s in T.values() for v in s.values());print('stations',len(C),'entries',n)
