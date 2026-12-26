# near.json 만들기

읍·면·동마다 가장 가까운 기상청 ASOS 관측소를 짝지어 둔 표예요. 앱이 처음 한 번, 그리고 농장 지역을 바꿀 때만 받아요.

다시 만들어야 할 때(관측소가 바뀌거나 행정구역이 바뀔 때):

    python tools/build_near.py . tools/stations_geo.csv 격자_위경도.xlsx data/index.json data/near.json

- stations_geo.csv: 기상자료개방포털 「관측지점정보」에서 뽑은 위도·경도·높이
- 격자_위경도.xlsx: 공공데이터포털 「기상청_단기예보 조회서비스」 참고문서 안의 엑셀
