<div align="center">

[🇺🇸 English](README.md) | [🇰🇷 Korean](README_kr.md)

</div>


# My Saber: Baseball Analytics Platform ⚾️

> **A New Perspective on Baseball with Data**
> A web application providing KBO/MLB data analysis and 3D pitching simulation.

🔗 **Live Demo: https://sabior.pythonanywhere.com/**

<div align="center">

[🇺🇸 English](README.md) | [🇰🇷 Korean](README_kr.md)

</div>

---

![tests](https://github.com/hj0304/My_Saber/actions/workflows/tests.yml/badge.svg)
![Project Status](https://img.shields.io/badge/Status-Active-brightgreen)
![Python](https://img.shields.io/badge/Python-3.11+-3776AB?logo=python&logoColor=white)
![Django](https://img.shields.io/badge/Django-6.0-092E20?logo=django&logoColor=white)
![Streamlit](https://img.shields.io/badge/Streamlit-Dashboard-FF4B4B?logo=streamlit&logoColor=white)
![License](https://img.shields.io/badge/License-MIT-green.svg)

## 📖 Introduction
**My Saber** is a platform that analyzes baseball data to provide deep insights. Beyond displaying simple stats, it reinterprets baseball through Sabermetrics perspectives such as 'Strong 2nd Batter Theory', 'Bullpen Importance (gmLI)', and 'Player Valuation (Surplus Value)'. It also features a pitching simulator based on actual MLB Statcast data and a dashboard for data collection status.

## 📸 Screenshots

| League OPS by batting order and season | Regression-to-the-mean calculator and validation |
|---|---|
| ![Strong 2nd](docs/screenshots/strong_second.png) | ![Sample size](docs/screenshots/sample_size.png) |

| Starter win probability | Pitch tunneling |
|---|---|
| ![Pitcher meta](docs/screenshots/pitcher_meta.png) | ![Tunneling](docs/screenshots/pitch_tunnel.png) |

## ✨ Key Features

### 📊 1. Sabermetrics Analysis
* **Strong 2nd Batter:** Compares each MLB team's OPS/wRC+ by batting order against the league average, with an order-by-season heatmap that answers "did the No. 2 hitter really get stronger?" on one screen. Batting order is derived directly from Statcast pitch data.
* **Pitcher Meta:** Visualizes team Win Expectancy based on IP (Innings Pitched) and Runs allowed using heatmaps, and compares the effect of one fewer run against one more inning.
* **Relief Metrics:** Identifies true 'ace' relievers using WPA (Win Probability Added) and gmLI (Leverage Index). (KBO/MLB)
* **Cost Effectiveness:** Evaluates player efficiency by comparing Salary vs. actual Performance Value (Dollars) to find 'Surplus Value'.
* **Sample Size & Regression to the Mean:** Finds the Stabilization Point where a stat becomes reliable using split-half reliability, then uses it in a calculator that estimates true talent from a small sample.
* **Methodology:** One page listing the data, method, validation, and limitations of every analysis.

### 🎮 2. Simulation
* **Pitch Tunneling Simulator:** Experience 3D pitch trajectories based on actual MLB Statcast tracking data. Each pitcher's page also shows a tunneling table for every pair of pitch types (distance at the decision point vs. distance at the plate).

### 📈 3. Data Dashboard
* **Streamlit Dashboard:** Provides an overview of collected data (2016 onward), including pitch type distribution and top pitchers by pitch count.

## 🏗 Architecture

```mermaid
flowchart LR
    S["MLB Statcast<br/>(pybaseball)"] -->|collect_data.py| P[("Parquet per season")]
    P --> B1[build_strong_second.py]
    P --> B2[build_pitcher_matrix.py]
    P --> B3["calc_stabilization.py<br/>calc_regression.py"]
    P --> B4[import_pitch_data.py]
    B1 --> O1[strong_second_data.json]
    B2 --> O2[pitcher_meta_matrix.json]
    B3 --> O3["stabilization_results_v2.csv<br/>regression_results.json"]
    B4 --> O4[("SQLite: pitches")]
    P & O4 --> B5[build_tunneling.py]
    B5 --> O6[tunneling_results.json]
    M["FanGraphs, salary data<br/>(compiled by hand)"] --> O5[("SQLite: player value<br/>reliever CSVs")]
    O1 & O2 & O3 & O4 & O5 & O6 --> V[Django views]
    V --> W["Web pages<br/>(Chart.js, Three.js)"]
```

One command, `python manage.py refresh_data --year 2026`, collects a new season and rebuilds every result.

---

## ✅ Validation

### Batting order
Statcast has no batting-order column, so it is derived. The order cycles through nine spots and a substitute takes over the spot of the player he replaces, so a team's k-th plate appearance in a game is always in spot `((k-1) mod 9) + 1`. The derived values were compared with FanGraphs splits by batting order (2016-2025, 2,670 team-spot cells).

| | Result |
|---|---|
| Cells with exactly the same PA count | 96.3% (the rest differ by at most 3 PA) |
| OPS difference | 0.0009 on average |
| Rebuilding the whole 2025 season from scratch | PA count matches in all 270 cells |

wRC+ cannot be computed exactly from Statcast alone. For seasons without FanGraphs values it is estimated from wOBA relative to the league and a park factor, and labelled as an estimate on the page. The park factor comes straight from Statcast game scores (runs per game in home games over runs per game in road games across the last three seasons; for a team that moved, only seasons in the new park).

| Each season estimated with a fit that leaves it out (2,670 cells) | Mean error vs. FanGraphs | Largest team bias |
|---|---|---|
| wOBA only | 3.42 | 15.1 (Colorado) |
| wOBA + park factor | **2.47** | 3.8 (Colorado) |

### Pitch simulator trajectory
Statcast's `vx0/vy0/vz0` and `ax/ay/az` are measured at **y = 50 ft**, not at release. Using them as the release velocity shifts where the ball arrives, so the simulator first steps back in time to the release point to recover the release velocity, then computes the trajectory. Strikes and balls are called where the ball crosses that season's zone plane (the front of home plate through 2025, the middle of the plate from 2026).

| | RMSE vs. recorded location (`plate_x`, `plate_z`) |
|---|---|
| Before the correction | 2.6 in horizontal, 2.2 in vertical |
| After the correction | 0.05 in horizontal, 0.05 in vertical |

*Measured on a sample of 3,725 pitches from the 2025 season.*

**The measurement plane changed in 2026:** when the 2026 season was added and the same check was run again, the vertical error grew to 1.0 in. The cause was that Statcast now records `plate_x` and `plate_z` at the middle of home plate (8.5 in from the back tip) instead of the front (17 in), following the introduction of the ABS zone. Compared at the middle, 2026 pitches are also within 0.04 in both ways (sample of 60,000 pitches). The simulator's calls and the tunneling numbers use the plane that matches each pitch's season.

### Tunneling and whiff rate
To check that the tunneling table relates to real outcomes, 23,568 pitcher-season pitch pairs (1,673 pitchers, 2016-2026; at least 100 pitches of each type and 100 combined swings) were compared within the same pair of pitch types. Whiff rate is measured against the league rate for each pitch type and season.

| Holding the other distance fixed | Change in whiff rate | 95% interval |
|---|---|---|
| 1 in farther apart at the plate | +0.32 pp | +0.27 to +0.37 |
| 1 in closer at the decision point | +0.17 pp | +0.11 to +0.24 |

Pairs that look alike and then arrive apart do draw more whiffs, but the decision-point effect is about half the plate effect, and the ratio of the two distances alone correlates only 0.04 with whiff rate. Intervals come from 500 bootstrap rounds resampling pitchers; this is a correlation and does not control for velocity or stuff. On the simulator page each pair's ratio is also ranked against league pitchers throwing the same pair.

### Stat stabilization points
* Batters are grouped by batter ID and pitchers by pitcher ID, per season. (Statcast's `player_name` is the pitcher's name.)
* For each sample size N, only the **first N** events of each player-season with at least N events are used. They are split into odd and even halves, the two halves are correlated, and the result is adjusted with the Spearman-Brown formula.
* A test checks that the estimator recovers the theoretical value N/(N+a+b) on synthetic data (Beta-distributed talent, Bernoulli outcomes). See `analysis/tests.py`.
* Each curve is drawn with a 95% interval (500 bootstrap rounds resampling players). Batting average, for example, is 0.56 at 600 AB with an interval of 0.40 to 0.66.

Sample size at which reliability reaches 0.7 (2016-2026 regular seasons, per player-season):

| Stat | Batters | Pitchers |
|---|---|---|
| Strikeout rate (K/PA) | ~120 PA | ~145 PA |
| Walk rate (BB/PA) | ~270 PA | 0.68 at 600 PA |
| Home run rate (HR/PA) | ~450 PA | 0.32 at 600 PA |
| Ground ball rate (GB%) | ~150 batted balls | ~110 batted balls |
| Batting average (AVG) | 0.56 at 600 AB | - |

### Regression to the mean
If reliability follows `N / (N + M)`, each stat has a constant M, and a record from N events can be trusted by `N / (N + M)` with the rest filled in by the league average. To check that this estimate really predicts better, each player's first-half record was used to predict his second-half record (2016-2026, player-seasons with at least 50 events in each half).

Error against the actual second-half record (RMSE, lower is better):

| Stat | M | First half as is | League average only | Regressed | Error reduction |
|---|---|---|---|---|---|
| Batter strikeout rate | 54 PA | 0.0509 | 0.0681 | **0.0472** | 7% |
| Batter walk rate | 109 PA | 0.0341 | 0.0345 | **0.0296** | 13% |
| Batting average | 515 AB | 0.0514 | 0.0428 | **0.0411** | 20% |
| On-base percentage | 360 PA | 0.0544 | 0.0472 | **0.0444** | 18% |
| Slugging | 327 AB | 0.1044 | 0.0919 | **0.0861** | 18% |
| Pitcher strikeout rate | 78 PA | 0.0563 | 0.0641 | **0.0504** | 10% |
| Pitcher home run rate | 904 PA | 0.0209 | 0.0168 | **0.0166** | 21% |

For all 18 stats analysed, the regressed estimate beat both using the first half as is and using the league average alone. The functions are also tested on synthetic data with a known answer. See `analysis/tests.py`.

**Limitations of the stabilization analysis:** As N grows, the player pool narrows toward everyday players, so each curve mixes the effect of sample size with a change in population. The values are also about twice as late as the widely cited ones from Russell Carleton (Baseball Prospectus, 2012: K% at 60 PA, BB% at 120 PA); the estimation method and the seasons differ, so the two are not directly comparable.

### Next-season projection
The same idea was applied to season-level projection: weight the previous three seasons 5:4:3 (most recent first), trust that weighted record in proportion to its weighted sample size, and fill the rest with the league average. Records from 2023-2025 were used to project 2026 and compared with what actually happened (players with at least 200 events in 2026 and 100 in 2025).

| Stat | Players | Last season as is | 3-season weighted | League average only | Weighted + regressed | Error reduction |
|---|---|---|---|---|---|---|
| Batter strikeout rate | 298 | 0.0380 | 0.0334 | 0.0598 | **0.0326** | 14% |
| Batter walk rate | 298 | 0.0268 | 0.0232 | 0.0286 | **0.0219** | 18% |
| Batting average | 278 | 0.0337 | 0.0308 | 0.0287 | **0.0266** | 21% |
| On-base percentage | 296 | 0.0384 | 0.0340 | 0.0334 | **0.0298** | 22% |
| Slugging | 278 | 0.0706 | 0.0648 | 0.0617 | **0.0569** | 19% |
| Pitcher strikeout rate | 271 | 0.0439 | 0.0405 | 0.0550 | **0.0391** | 11% |
| Pitcher home run rate | 271 | 0.0139 | 0.0120 | 0.0117 | **0.0107** | 23% |

For all 18 stats the weighted and regressed projection beat the other three methods, and the same holds when every season from 2019 to 2026 is projected this way and pooled. For AVG, OBP and SLG the league average is a better guess than last season's record. Estimating M without the 2026 season changes the error by less than 0.4%. Aging is not modelled.

### Starter meta: controlling for team strength
In the win-probability matrix, allowing one fewer run matters about twice as much as pitching one more inning. Starters on strong teams both go deeper and get more run support, so a logistic regression checks whether that gap comes from team strength (46,742 starts within the matrix range).

| | One fewer run | One more inning |
|---|---|---|
| No controls | +9.8 pp | +5.4 pp |
| Controlling for own and opponent season win% (excluding the game itself) and home field | +9.5 pp | +5.0 pp |

The estimates barely move, so the result is not explained by team strength.

---

## 🛠 Tech Stack

### Backend
* **Python 3.11+**
* **Django 6.0**: Web Framework
* **Pandas / NumPy**: Data Processing & Analysis
* **PyBaseball**: MLB Data Collection Library

### Frontend
* **HTML5 / CSS3**
* **TailwindCSS**: UI Styling
* **Chart.js / Plotly**: Data Visualization

### Data Science & Tools
* **Streamlit**: Data Status Dashboard
* **Scikit-learn**: Analysis Modeling
* **SQLite**: Database (Development)

---

## 🚀 Getting Started

This project consists of a Django web server and a Streamlit dashboard.

> The result files built by the scripts (batting order, pitcher meta, stabilization, regression) are in the repository, so those pages work on a fresh clone. The pitch database (pitch simulator), the reliever and player-value data, and the raw Statcast files are not, so use the live demo to see everything.

### 1. Prerequisites
* Python 3.11 or higher is required.

### 2. Installation
```bash
# Clone the repository
git clone https://github.com/hj0304/my_saber.git
cd my_saber

# Create virtual environment (Optional)
python -m venv venv
source venv/bin/activate  # Mac/Linux
# venv\Scripts\activate  # Windows

# Install dependencies
pip install -r requirements.txt
```

### 3. Create a local settings file
`config/settings.py` holds production defaults (`DEBUG = False`), so create `config/local_settings.py` to override them locally.

```python
# config/local_settings.py
DEBUG = True
ALLOWED_HOSTS = ['127.0.0.1', 'localhost']
```

### 4. Run Django Server (Web Application)
Run the Django server to access analysis and simulation features.

```bash
# Database migration
python manage.py migrate

# Run server
python manage.py runserver
```
Access the app at http://127.0.0.1:8000/.

### 5. Run Streamlit Dashboard (Data Overview)
Run Streamlit to view data statistics.

```bash
streamlit run dashboard/app.py
```
Access the dashboard at http://localhost:8501/.

### 6. Run tests
```bash
python manage.py test
```

### 7. Rebuild the data
```bash
# Collect the raw Statcast data of a past season (once per season, about an hour each)
python data_science/collect_data.py 2025

# Collect a new season and rebuild every result and the simulator database
python manage.py refresh_data --year 2026

# Skip collection and only recompute from the files already collected
python manage.py refresh_data --skip-collect
```

## 📂 Directory Structure
```
my_saber/
├── analysis/       # Analysis Apps (Strong 2nd, Pitcher Metrics, etc.)
├── simulation/     # Simulation Apps (Pitch Tunnel, etc.)
├── core/           # Landing Page, Methodology Page, Common Templates, refresh_data command
├── dashboard/      # Streamlit Dashboard Code
├── data_science/   # Data Collection (ETL) & Analysis Scripts
├── config/         # Django Settings
├── .github/        # GitHub Actions (runs the tests)
└── manage.py       # Django Management Script
```

## 📝 License
This project is licensed under the MIT License - see the LICENSE file for details.
