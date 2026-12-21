<div align="center">

[🇺🇸 English](README.md) | [🇰🇷 Korean](README_kr.md)

</div>

# My Saber: Baseball Analytics Platform ⚾️

> **데이터로 보는 야구의 새로운 관점** > KBO/MLB 데이터 분석부터 3D 피칭 시뮬레이션까지 제공하는 웹 애플리케이션입니다.

🔗 **라이브 데모: https://sabior.pythonanywhere.com/**

![tests](https://github.com/hj0304/My_Saber/actions/workflows/tests.yml/badge.svg)
![Project Status](https://img.shields.io/badge/Status-Active-brightgreen)
![Python](https://img.shields.io/badge/Python-3.11+-3776AB?logo=python&logoColor=white)
![Django](https://img.shields.io/badge/Django-6.0-092E20?logo=django&logoColor=white)
![Streamlit](https://img.shields.io/badge/Streamlit-Dashboard-FF4B4B?logo=streamlit&logoColor=white)

## 📖 프로젝트 소개
**My Saber**는 야구 데이터를 심층적으로 분석하여 인사이트를 제공하는 플랫폼입니다. 단순히 기록을 보여주는 것을 넘어, '강한 2번 타자 이론', '불펜 투수 중요도(gmLI)', '선수 가치 평가(Surplus Value)' 등 세이버메트릭스 관점에서 야구를 재해석합니다. 실제 MLB Statcast 데이터를 활용한 피칭 시뮬레이터와 데이터 수집 현황을 볼 수 있는 대시보드도 포함되어 있습니다.

## 📸 화면 (Screenshots)

| 타순 × 시즌 리그 OPS | 평균 회귀 계산기와 검증 |
|---|---|
| ![강한 2번](docs/screenshots/strong_second.png) | ![샘플 사이즈](docs/screenshots/sample_size.png) |

| 선발 투수 승리 확률 | 구종 터널링 |
|---|---|
| ![선발 메타](docs/screenshots/pitcher_meta.png) | ![터널링](docs/screenshots/pitch_tunnel.png) |

## ✨ 주요 기능 (Key Features)

### 📊 1. 세이버메트릭스 분석 (Analysis)
* **강한 2번 타자 (Strong 2nd Batter):** MLB 구단별·타순별 OPS/wRC+ 흐름을 리그 평균과 비교하고, 타순 × 시즌 히트맵으로 "2번 타자가 실제로 강해졌는가"를 한 화면에서 보여줍니다. 타순은 Statcast 투구 기록에서 직접 계산합니다.
* **선발 투수 메타 (Pitcher Meta):** 이닝 소화(IP)와 실점(Runs)에 따른 팀의 기대 승률(Win Rate)을 히트맵으로 시각화하고, 1실점 억제와 1이닝 소화의 효과를 비교합니다.
* **불펜 투수 지표 (Relief Metrics):** 승리 확률 기여도(WPA)와 등판 상황 중요도(gmLI)를 통해 '진짜 에이스' 불펜을 찾아냅니다. (KBO/MLB)
* **선수 가치 평가 (Cost Effectiveness):** 선수의 연봉(Salary) 대비 실제 활약 가치(Dollars)를 산출하여 '가성비(Surplus Value)' 선수를 분석합니다.
* **샘플 사이즈와 평균 회귀 (Sample Size):** 기록이 통계적으로 믿을 만해지는 시점(Stabilization Point)을 반분 신뢰도로 분석하고, 그 결과로 적은 표본의 기록에서 실력을 추정하는 평균 회귀 계산기를 제공합니다.
* **분석 방법 (Methodology):** 각 분석의 데이터, 계산 방법, 검증 결과, 한계를 한 페이지에 정리했습니다.

### 🎮 2. 시뮬레이션 (Simulation)
* **피칭 터널 시뮬레이터:** 실제 MLB 투구 추적 데이터(Statcast)를 기반으로 투수의 공 궤적을 3D 환경에서 체험할 수 있습니다. 투수별로 구종 조합의 터널링 지표(판단 지점 거리 대비 홈플레이트 거리)를 함께 보여줍니다.

### 📈 3. 데이터 대시보드 (Dashboard)
* **Streamlit 기반 대시보드:** 2016 시즌부터 수집된 MLB 데이터의 규모, 구종 분포, 누적 투구 수 상위 투수 등을 한눈에 파악할 수 있습니다.

## 🏗 구조 (Architecture)

```mermaid
flowchart LR
    S["MLB Statcast<br/>(pybaseball)"] -->|collect_data.py| P[("시즌별 parquet")]
    P --> B1[build_strong_second.py]
    P --> B2[build_pitcher_matrix.py]
    P --> B3["calc_stabilization.py<br/>calc_regression.py"]
    P --> B4[import_pitch_data.py]
    B1 --> O1[strong_second_data.json]
    B2 --> O2[pitcher_meta_matrix.json]
    B3 --> O3["stabilization_results_v2.csv<br/>regression_results.json"]
    B4 --> O4[("SQLite: 투구 데이터")]
    M["FanGraphs · 연봉 자료<br/>(직접 정리)"] --> O5[("SQLite: 선수 가치<br/>불펜 CSV")]
    O1 & O2 & O3 & O4 & O5 --> V[Django 뷰]
    V --> W["웹 페이지<br/>(Chart.js · Three.js)"]
```

새 시즌 수집부터 모든 결과 재생성까지 `python manage.py refresh_data --year 2026` 한 번으로 실행됩니다.

---

## ✅ 검증 (Validation)

### 타순 계산
Statcast에는 타순이 없어서 직접 계산합니다. 타순은 9명이 돌아가며 서고 대타는 교체된 선수의 자리를 잇기 때문에, 한 팀의 경기 내 k번째 타석은 항상 `((k-1) mod 9) + 1`번 타순입니다. 이 규칙으로 계산한 값을 FanGraphs 타순별 기록(2016~2025, 팀·타순 2,670칸)과 비교했습니다.

| | 결과 |
|---|---|
| 타석 수가 정확히 일치하는 칸 | 96.3% (나머지도 최대 3타석 차이) |
| OPS 차이 | 평균 0.0009 |
| 2025 시즌을 통째로 빼고 다시 만들었을 때 | 270칸 모두 타석 수 일치 |

wRC+는 구장 보정이 필요해 Statcast만으로는 계산할 수 없습니다. FanGraphs 값이 없는 시즌은 리그 평균 대비 wOBA로 추정하고(FanGraphs 값과 평균 3 정도 차이) 화면에 '추정'으로 표시합니다.

### 피칭 시뮬레이터 궤적
Statcast의 `vx0/vy0/vz0`, `ax/ay/az`는 릴리스 순간이 아니라 **y=50ft 지점**의 값입니다. 이 값을 릴리스 지점의 속도로 그대로 쓰면 도달 지점이 어긋나므로, 릴리스 지점까지 시간을 거슬러 올라가 속도를 역산한 뒤 궤적을 계산합니다. 스트라이크/볼은 그 시즌의 판정 평면(2025년까지 홈플레이트 앞면, 2026년부터 중앙)을 통과하는 지점으로 판정합니다.

| | 실제 도달 지점(`plate_x`, `plate_z`) 대비 RMSE |
|---|---|
| 보정 전 | 가로 2.6인치, 세로 2.2인치 |
| 보정 후 | 가로 0.05인치, 세로 0.05인치 |

*2025 시즌 투구 3,725개 표본 기준.*

**2026 시즌의 측정 평면 변경:** 2026 데이터를 추가하고 같은 검증을 다시 하자 세로 오차가 1.0인치로 커졌습니다. Statcast가 `plate_x`, `plate_z`를 재는 위치가 홈플레이트 앞면(뒤 꼭짓점에서 17인치)에서 중앙(8.5인치)으로 바뀐 것이 원인이었습니다(ABS 존 도입). 중앙 기준으로 비교하면 2026 투구의 오차도 가로·세로 0.04인치입니다(6만 구 표본). 시뮬레이터의 판정과 터널링 계산은 투구의 시즌에 맞는 평면을 사용합니다.

### 스탯 안정화 시점
* 타자는 타자 ID, 투수는 투수 ID로 선수-시즌을 묶습니다. (Statcast의 `player_name`은 투수 이름입니다.)
* 표본 N마다, 분모가 되는 이벤트가 N개 이상인 선수-시즌의 **첫 N개**만 사용합니다. 이를 홀·짝으로 나눠 두 절반의 상관을 구하고 Spearman-Brown 공식으로 보정합니다.
* 합성 데이터(Beta 분포 실력 + 베르누이 시행)에서 이론값 N/(N+a+b)를 재현하는지 테스트로 확인합니다. (`analysis/tests.py`)

신뢰도 0.7 도달 시점 (2016-2026 정규시즌, 선수-시즌 단위):

| 스탯 | 타자 | 투수 |
|---|---|---|
| 삼진율 (K/PA) | 약 120 PA | 약 145 PA |
| 볼넷율 (BB/PA) | 약 270 PA | 600 PA에서 0.68 |
| 홈런율 (HR/PA) | 약 450 PA | 600 PA에서 0.32 |
| 땅볼 비율 (GB%) | 타구 약 150개 | 타구 약 110개 |
| 타율 (AVG) | 600 AB에서 0.56 | - |

### 평균 회귀 (Regression to the Mean)
안정화 분석의 신뢰도가 `N / (N + M)` 꼴을 따른다고 보고 스탯별 M을 구하면, 표본 N개의 기록을 `N / (N + M)`만큼만 믿고 나머지를 리그 평균으로 채운 실력 추정치를 만들 수 있습니다. 이 추정치가 실제로 더 나은 예측인지, 시즌 전반기 기록으로 같은 선수의 후반기 기록을 예측해 확인했습니다 (2016-2026, 전·후반기 표본이 각각 50개 이상인 선수-시즌).

후반기 실제 기록과의 오차(RMSE, 작을수록 좋음):

| 스탯 | M | 전반기 그대로 | 리그 평균만 | 평균 회귀 | 오차 감소 |
|---|---|---|---|---|---|
| 타자 삼진율 | 54 PA | 0.0509 | 0.0681 | **0.0472** | 7% |
| 타자 볼넷율 | 109 PA | 0.0341 | 0.0345 | **0.0296** | 13% |
| 타율 | 515 AB | 0.0514 | 0.0428 | **0.0411** | 20% |
| 출루율 | 360 PA | 0.0544 | 0.0472 | **0.0444** | 18% |
| 장타율 | 327 AB | 0.1044 | 0.0919 | **0.0861** | 18% |
| 투수 삼진율 | 78 PA | 0.0563 | 0.0641 | **0.0504** | 10% |
| 투수 피홈런율 | 904 PA | 0.0209 | 0.0168 | **0.0166** | 21% |

분석한 18개 스탯 모두에서 평균 회귀 추정치가 '전반기 기록 그대로'와 '리그 평균만' 두 방법보다 정확했습니다. 계산 함수는 정답을 아는 합성 데이터로도 테스트합니다. (`analysis/tests.py`)

**안정화 분석의 한계:** N이 커질수록 분석 대상이 주전급 선수로 좁아지므로, 곡선에는 표본 크기의 효과와 대상 집단의 변화가 함께 들어 있습니다. 또한 널리 인용되는 Russell Carleton(Baseball Prospectus, 2012)의 값(K% 60 PA, BB% 120 PA)보다 약 2배 늦게 도달하는데, 추정 방법과 대상 시즌이 달라 직접 비교하기는 어렵습니다.

---

## 🛠 기술 스택 (Tech Stack)

### Backend
* **Python 3.11+**
* **Django 6.0**: 웹 프레임워크
* **Pandas / NumPy**: 데이터 전처리 및 분석
* **PyBaseball**: MLB 데이터 수집 라이브러리

### Frontend
* **HTML5 / CSS3**
* **TailwindCSS**: UI 스타일링 (`animate-fade-in-up`, 그라디언트 효과 등 활용)
* **Chart.js / Plotly**: 데이터 시각화

### Data Science & Tools
* **Streamlit**: 데이터 현황 대시보드
* **Scikit-learn**: 데이터 분석 모델링
* **SQLite**: 데이터베이스 (개발 환경)

---

## 🚀 설치 및 실행 (Getting Started)

이 프로젝트는 Django 웹 서버와 Streamlit 대시보드로 구성되어 있습니다.

> 스크립트가 만든 분석 결과 파일(타순, 선발 메타, 안정화, 평균 회귀)은 저장소에 들어 있어 클론만 해도 해당 페이지가 동작합니다. 투구 데이터베이스(피칭 시뮬레이터), 불펜·선수 가치 자료, Statcast 원본은 저장소에 없으므로 전체 기능은 라이브 데모에서 확인해 주세요.

### 1. 사전 요구 사항
* Python 3.11 이상이 설치되어 있어야 합니다.

### 2. 프로젝트 클론 및 패키지 설치
```bash
# 레포지토리 클론
git clone https://github.com/hj0304/my_saber.git
cd my_saber

# 가상환경 생성 (선택 사항)
python -m venv venv
source venv/bin/activate  # Mac/Linux
# venv\Scripts\activate  # Windows

# 필수 패키지 설치
pip install -r requirements.txt
```

### 3. 로컬 설정 파일 만들기
`config/settings.py`는 배포 기준(`DEBUG = False`)이므로, 로컬에서는 `config/local_settings.py`를 만들어 덮어씁니다.

```python
# config/local_settings.py
DEBUG = True
ALLOWED_HOSTS = ['127.0.0.1', 'localhost']
```

### 4. Django 서버 실행 (웹 애플리케이션)
데이터 분석 및 시뮬레이션 기능을 사용하려면 Django 서버를 실행하세요.

```bash
# 데이터베이스 마이그레이션
python manage.py migrate

# 서버 실행
python manage.py runserver
```
브라우저에서 http://127.0.0.1:8000/ 으로 접속합니다.

### 5. Streamlit 대시보드 실행 (데이터 현황)
수집된 데이터 통계를 확인하려면 Streamlit을 실행하세요.

```bash
streamlit run dashboard/app.py
```
브라우저에서 http://localhost:8501/ 으로 접속합니다.

### 6. 테스트 실행
```bash
python manage.py test
```

### 7. 데이터 다시 만들기
```bash
# 과거 시즌 Statcast 원본 수집 (시즌마다 한 번, 시즌당 약 1시간)
python data_science/collect_data.py 2025

# 새 시즌 수집 + 모든 분석 결과와 시뮬레이터 DB 재생성
python manage.py refresh_data --year 2026

# 수집은 건너뛰고 이미 받은 파일로 다시 계산만
python manage.py refresh_data --skip-collect
```

## 📂 프로젝트 구조 (Structure)
```
my_saber/
├── analysis/       # 분석 기능 앱 (강한 2번, 투수 지표 등)
├── simulation/     # 시뮬레이션 앱 (피칭 터널 등)
├── core/           # 메인 랜딩 페이지, 분석 방법 페이지, 공통 템플릿, refresh_data 명령
├── dashboard/      # Streamlit 대시보드 코드
├── data_science/   # 데이터 수집(ETL) 및 분석 스크립트
├── config/         # Django 설정
├── .github/        # GitHub Actions (테스트 자동 실행)
└── manage.py       # Django 관리 스크립트
```

## 📝 License
This project is licensed under the MIT License.
