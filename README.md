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

![Project Status](https://img.shields.io/badge/Status-Active-brightgreen)
![Python](https://img.shields.io/badge/Python-3.11+-3776AB?logo=python&logoColor=white)
![Django](https://img.shields.io/badge/Django-6.0-092E20?logo=django&logoColor=white)
![Streamlit](https://img.shields.io/badge/Streamlit-Dashboard-FF4B4B?logo=streamlit&logoColor=white)
![License](https://img.shields.io/badge/License-MIT-green.svg)

## 📖 Introduction
**My Saber** is a platform that analyzes baseball data to provide deep insights. Beyond displaying simple stats, it reinterprets baseball through Sabermetrics perspectives such as 'Strong 2nd Batter Theory', 'Bullpen Importance (gmLI)', and 'Player Valuation (Surplus Value)'. It also features a pitching simulator based on actual MLB Statcast data and a dashboard for data collection status.

## ✨ Key Features

### 📊 1. Sabermetrics Analysis
* **Strong 2nd Batter:** Analyzes modern lineup trends and compares each MLB team's OPS/wRC+ by batting order against the league average. (KBO will be added once real data is available.)
* **Pitcher Meta:** Visualizes team Win Expectancy based on IP (Innings Pitched) and Runs allowed using heatmaps.
* **Relief Metrics:** Identifies true 'ace' relievers using WPA (Win Probability Added) and gmLI (Leverage Index). (KBO/MLB)
* **Cost Effectiveness:** Evaluates player efficiency by comparing Salary vs. actual Performance Value (Dollars) to find 'Surplus Value'.
* **Sample Size & Reliability:** Analyzes the Stabilization Point where baseball stats become statistically significant, using split-half reliability.

### 🎮 2. Simulation
* **Pitch Tunneling Simulator:** Experience 3D pitch trajectories based on actual MLB Statcast tracking data.

### 📈 3. Data Dashboard
* **Streamlit Dashboard:** Provides an overview of collected data (2016-2025), including pitch type distribution and top pitchers by pitch count.

---

## ✅ Validation

### Pitch simulator trajectory
Statcast's `vx0/vy0/vz0` and `ax/ay/az` are measured at **y = 50 ft**, not at release. Using them as the release velocity shifts where the ball arrives, so the simulator first steps back in time to the release point to recover the release velocity, then computes the trajectory. Strikes and balls are called where the ball crosses the front of home plate.

| | RMSE vs. recorded location (`plate_x`, `plate_z`) |
|---|---|
| Before the correction | 2.6 in horizontal, 2.2 in vertical |
| After the correction | 0.05 in horizontal, 0.05 in vertical |

*Measured on a sample of 3,725 pitches from the 2025 season.*

### Stat stabilization points
* Batters are grouped by batter ID and pitchers by pitcher ID, per season. (Statcast's `player_name` is the pitcher's name.)
* For each sample size N, only the **first N** events of each player-season with at least N events are used. They are split into odd and even halves, the two halves are correlated, and the result is adjusted with the Spearman-Brown formula.
* A test checks that the estimator recovers the theoretical value N/(N+a+b) on synthetic data (Beta-distributed talent, Bernoulli outcomes). See `analysis/tests.py`.

Sample size at which reliability reaches 0.7 (2016-2025 regular seasons, per player-season):

| Stat | Batters | Pitchers |
|---|---|---|
| Strikeout rate (K/PA) | ~120 PA | ~140 PA |
| Walk rate (BB/PA) | ~270 PA | 0.68 at 600 PA |
| Home run rate (HR/PA) | ~440 PA | 0.32 at 600 PA |
| Ground ball rate (GB%) | ~150 batted balls | ~110 batted balls |
| Batting average (AVG) | 0.53 at 600 AB | - |

**Limitations:** As N grows, the player pool narrows toward everyday players, so each curve mixes the effect of sample size with a change in population. The values are also about twice as late as the widely cited ones from Russell Carleton (Baseball Prospectus, 2012: K% at 60 PA, BB% at 120 PA); the estimation method and the seasons differ, so the two are not directly comparable.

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

> The analysis data files (`analysis/data/`) and the pitch database are too large to include in the repository. A fresh clone runs, but some charts are empty and the Streamlit dashboard needs the collected data; use the live demo to see everything.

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

## 📂 Directory Structure
```
my_saber/
├── analysis/       # Analysis Apps (Strong 2nd, Pitcher Metrics, etc.)
├── simulation/     # Simulation Apps (Pitch Tunnel, etc.)
├── core/           # Main Landing Page & Common Templates
├── dashboard/      # Streamlit Dashboard Code
├── data_science/   # Data Collection (ETL) & Analysis Scripts
├── config/         # Django Settings
└── manage.py       # Django Management Script
```

## 📝 License
This project is licensed under the MIT License - see the LICENSE file for details.
