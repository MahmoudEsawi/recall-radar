# 🛡️ RecallRadar
### *Catching Vehicle Safety Defects Months Before the Official Recall*

> **Samsung Innovation Campus AI Capstone — Team APORIA (Group 15)**

[![FastAPI](https://img.shields.io/badge/Backend-FastAPI-009688?logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com/)
[![React](https://img.shields.io/badge/Frontend-React%20%2B%20Tailwind-61DAFB?logo=react&logoColor=black)](https://react.dev/)
[![PostgreSQL](https://img.shields.io/badge/Database-Neon%20PostgreSQL-4169E1?logo=postgresql&logoColor=white)](https://neon.tech/)
[![Scikit-Learn](https://img.shields.io/badge/ML-Scikit--Learn-F7931E?logo=scikit-learn&logoColor=white)](https://scikit-learn.org/)
[![NHTSA](https://img.shields.io/badge/Data-NHTSA%20ODI-003366)](https://www.nhtsa.gov/nhtsa-datasets-and-apis)

---

## 🚨 The Problem
Every year, millions of drivers report safety defects to **NHTSA** long before an official recall is announced — but reading **2.27M+ free-text complaints** by hand is impossible.

**RecallRadar** groups complaints by `(Make + Model + Model Year + Main System)`, tracks monthly complaint velocity and Poisson anomalies without ever leaking future data, and ranks which vehicle groups are most likely to face an official recall within the next **12 months**.

---

## 🎥 Live Demo & Submission Docs
* 🌐 **[Live Web App](https://recall-radar-wine.vercel.app/)** — *Deployed on Vercel + Render + Neon PostgreSQL*
* 🎬 **[Watch Demo Video (`docs/demo.mp4`)](docs/demo.mp4)** — *2022 Honda Civic (Steering): flagged `HIGH` in Apr 2023 -> official recall `23V704000` in Oct 2023*
* 📊 **[Presentation Slides (`docs/Presentation - Group 15.pptx`)](docs/Presentation%20-%20Group%2015.pptx)**
* 📄 **[Final Report (`docs/Final Report - Group 15.docx`)](docs/Final%20Report%20-%20Group%2015.docx)**

---

## 📊 Key Results (2023–2025 Unseen Test Set, Top 50 Alerts/Month)
* **24× fewer false alerts** than a simple complaint-count baseline (**33** vs **799** false alerts/month)
* **15.8% Precision@50** and **8.6 months** median early warning before the official recall

| Model | Precision@50 | ROC-AUC | PR-AUC | False Alerts / mo | Median Lead Time |
| :--- | :---: | :---: | :---: | :---: | :---: |
| **Logistic Regression** ⭐ | **15.8%** | 0.889 | **0.081** | 33.2 | **8.6 mo** |
| Random Forest | 11.7% | **0.905** | **0.081** | 41.2 | 7.1 mo |
| Gradient Boosting | 10.8% | 0.869 | 0.067 | **26.5** | 5.7 mo |
| Complaint-Count Baseline | 13.2% | 0.730 | 0.056 | 798.6 | 8.9 mo |

---

## 🏗️ Architecture & Leak-Free Design
```mermaid
flowchart LR
    A[NHTSA Complaints & Recalls] --> B[Monthly Group Features & Labels]
    B --> C[Poisson Spike & Trend Models]
    C --> D[(Neon PostgreSQL · 1,696 Groups)]
    D --> E[FastAPI · Strict as_of Filter]
    E --> F[React Dashboard & Time Machine]
```

* **Zero Future Leakage (`as_of` rule):** Every API query and DB loader enforces `date <= as_of`, verified by **101 passing `pytest` tests**.
* **Production Scale:** **1,696** vehicle groups · **240,832** monthly rows · **1,851** matched recalls.

---

## 🚀 Quickstart

```bash
# 1. Backend (FastAPI + Neon PostgreSQL)
cd backend
cp .env.example .env   # add DATABASE_URL and DIRECT_DATABASE_URL
pip install -r requirements.txt
uvicorn app.main:app --reload --port 8000

# 2. Frontend (React + Vite)
cd frontend
npm ci
npm run dev
```

* **App:** `http://127.0.0.1:5173`
* **API Docs:** `http://127.0.0.1:8000/docs`

---

## 👥 Team APORIA (Group 15)
* **Faisal Ratrout** *(Team Lead, Full Stack)* — Database, loaders, FastAPI, dashboard, Model Results
* **Mahmoud Al-Esawi** *(Full Stack)* — Architecture, Time Machine, frontend integration, deployment
* **Mahdy Abu Hassan** *(AI)* — ETL, 365-day recall labeling, modeling, lead time
* **Aya Arshad** *(AI)* — Monthly counts, trend slopes, Poisson spike detection
* **Ghader Alarnaouti** *(AI)* — Text preprocessing, TF-IDF + K-Means, safety classifier
* **Roaa Al-Kisbeh** *(AI)* — Model training, temporal evaluation, presentation
