# NYC Taxi Demand Anomaly — Root-Cause Incident Report

**Incident Date:** `2024-07-28`  
**Classification:** `SURGE`  
**Anomaly Severity:** `0.74 / 1.00`  
**Baseline Comparison:** `rolling_4w`  

---

## 1. Executive Summary
> No significant root-cause drivers identified for 2024-07-28.

| Metric | Actual | Expected Baseline | Net Delta | Change (%) |
| :--- | :--- | :--- | :--- | :--- |
| **Citywide Daily Trips** | **100,000** | 100,000 | **+0** | **+0.00%** |

---

## 2. Dimension Concentration Ranking
Identifies which business hierarchy layer exhibits the highest divergence concentration.

| Dimension | Total Delta | Top Driver | Driver Delta | Driver Share (%) | HHI Concentration | Anomaly Pattern |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |

---

## 3. Segment-Level Waterfall Attribution

### Borough Breakdown (Top Drivers)
| Segment Name | Actual Trips | Baseline Trips | Trip Delta | Relative Change (%) | Contribution to Drop (%) |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **Bronx** | 2,000 | 2,000 | +0 | +0.0% | **0.0%** |
| **Brooklyn** | 9,000 | 9,000 | +0 | +0.0% | **0.0%** |
| **Manhattan** | 70,000 | 70,000 | +0 | +0.0% | **0.0%** |

### Payment_type Breakdown (Top Drivers)
| Segment Name | Actual Trips | Baseline Trips | Trip Delta | Relative Change (%) | Contribution to Drop (%) |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **Cash** | 19,000 | 19,000 | +0 | +0.0% | **0.0%** |
| **Credit Card** | 80,000 | 80,000 | +0 | +0.0% | **0.0%** |
| **Dispute** | 1,000 | 1,000 | +0 | +0.0% | **0.0%** |

### Vendor Breakdown (Top Drivers)
| Segment Name | Actual Trips | Baseline Trips | Trip Delta | Relative Change (%) | Contribution to Drop (%) |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **Creative Mobile Technologies** | 55,000 | 55,000 | +0 | +0.0% | **0.0%** |
| **Curb Mobility** | 45,000 | 45,000 | +0 | +0.0% | **0.0%** |

---

## 4. Operational Action Items
- **System-wide Review:** Macroeconomic or severe weather event; monitor next-day recovery pattern.