# NYC Taxi Demand Anomaly - Root-Cause Incident Report

**Incident Date:** `2024-09-19`  
**Classification:** `DROP`  
**Anomaly Severity:** `0.85 / 1.00`  
**Baseline Comparison:** `rolling_4w`  

---

## 1. Executive Summary
> On 2024-09-19, taxi demand experienced a net drop of 25,000 trips. Root-cause analysis identifies the 'PAYMENT_TYPE' dimension as the primary driver (Concentrated Outage/Disruption). Specifically, 'Credit Card' accounted for 80.0% of the total deviation (-20,000 trips).

| Metric | Actual | Expected Baseline | Net Delta | Change (%) |
| :--- | :--- | :--- | :--- | :--- |
| **Citywide Daily Trips** | **67,500** | 100,000 | **-32,500** | **-32.50%** |

---

## 2. Dimension Concentration Ranking
Identifies which business hierarchy layer exhibits the highest divergence concentration.

| Dimension | Total Delta | Top Driver | Driver Delta | Driver Share (%) | HHI Concentration | Anomaly Pattern |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **Payment_type** | -25,000 | `Credit Card` | -20,000 | **80.0%** | 0.676 | Concentrated Outage/Disruption |
| **Borough** | -32,500 | `Manhattan` | -25,000 | **76.9%** | 0.616 | Concentrated Outage/Disruption |
| **Vendor** | -25,000 | `Creative Mobile Technologies` | -13,750 | **55.0%** | 0.505 | Concentrated Outage/Disruption |

---

## 3. Segment-Level Waterfall Attribution

### Borough Breakdown (Top Drivers)
| Segment Name | Actual Trips | Baseline Trips | Trip Delta | Relative Change (%) | Contribution to Drop (%) |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **Manhattan** | 45,000 | 70,000 | -25,000 | -35.7% | **76.9%** |
| **Queens** | 13,500 | 18,000 | -4,500 | -25.0% | **13.8%** |
| **Brooklyn** | 6,750 | 9,000 | -2,250 | -25.0% | **6.9%** |

### Payment_type Breakdown (Top Drivers)
| Segment Name | Actual Trips | Baseline Trips | Trip Delta | Relative Change (%) | Contribution to Drop (%) |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **Credit Card** | 60,000 | 80,000 | -20,000 | -25.0% | **80.0%** |
| **Cash** | 14,250 | 19,000 | -4,750 | -25.0% | **19.0%** |
| **Dispute** | 750 | 1,000 | -250 | -25.0% | **1.0%** |

### Vendor Breakdown (Top Drivers)
| Segment Name | Actual Trips | Baseline Trips | Trip Delta | Relative Change (%) | Contribution to Drop (%) |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **Creative Mobile Technologies** | 41,250 | 55,000 | -13,750 | -25.0% | **55.0%** |
| **Curb Mobility** | 33,750 | 45,000 | -11,250 | -25.0% | **45.0%** |

---

## 4. Operational Action Items
- **Payment Gateway Health Audit:** Credit card drop indicates potential in-vehicle VeriFone/Curb terminal offline connectivity glitches.
- **Tender Reconciliation:** Audit merchant processor gateway response codes during peak pickup hours.