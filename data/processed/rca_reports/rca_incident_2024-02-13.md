# NYC Taxi Demand Anomaly - Root-Cause Incident Report

**Incident Date:** `2024-02-13`  
**Classification:** `DROP`  
**Anomaly Severity:** `0.85 / 1.00`  
**Baseline Comparison:** `rolling_4w`  

---

## 1. Executive Summary
> On 2024-02-13, taxi demand experienced a net drop of 29,754 trips. Root-cause analysis identifies the 'BOROUGH' dimension as the primary driver (Concentrated Outage/Disruption). Specifically, 'Manhattan' accounted for 90.1% of the total deviation (-26,797 trips).

| Metric | Actual | Expected Baseline | Net Delta | Change (%) |
| :--- | :--- | :--- | :--- | :--- |
| **Citywide Daily Trips** | **68,061** | 97,814 | **-29,754** | **-30.42%** |

---

## 2. Dimension Concentration Ranking
Identifies which business hierarchy layer exhibits the highest divergence concentration.

| Dimension | Total Delta | Top Driver | Driver Delta | Driver Share (%) | HHI Concentration | Anomaly Pattern |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **Borough** | -29,754 | `Manhattan` | -26,797 | **90.1%** | 0.817 | Concentrated Outage/Disruption |
| **Payment_type** | -29,753 | `Credit Card` | -24,645 | **82.8%** | 0.701 | Concentrated Outage/Disruption |
| **Vendor** | -29,756 | `Curb Mobility` | -21,274 | **71.5%** | 0.592 | Concentrated Outage/Disruption |

---

## 3. Segment-Level Waterfall Attribution

### Borough Breakdown (Top Drivers)
| Segment Name | Actual Trips | Baseline Trips | Trip Delta | Relative Change (%) | Contribution to Drop (%) |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **Manhattan** | 61,527 | 88,324 | -26,797 | -30.3% | **90.1%** |
| **Queens** | 5,800 | 8,121 | -2,321 | -28.6% | **7.8%** |
| **Brooklyn** | 372 | 752 | -380 | -50.6% | **1.3%** |

### Payment_type Breakdown (Top Drivers)
| Segment Name | Actual Trips | Baseline Trips | Trip Delta | Relative Change (%) | Contribution to Drop (%) |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **Credit Card** | 54,722 | 79,367 | -24,645 | -31.1% | **82.8%** |
| **Cash** | 10,163 | 13,259 | -3,096 | -23.4% | **10.4%** |
| **Flex Fare** | 2,187 | 4,005 | -1,818 | -45.4% | **6.1%** |

### Vendor Breakdown (Top Drivers)
| Segment Name | Actual Trips | Baseline Trips | Trip Delta | Relative Change (%) | Contribution to Drop (%) |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **Curb Mobility** | 51,656 | 72,930 | -21,274 | -29.2% | **71.5%** |
| **Creative Mobile Technologies** | 16,405 | 24,882 | -8,476 | -34.1% | **28.5%** |
| **Myle Technologies** | 0 | 6 | -6 | -100.0% | **0.0%** |

---

## 4. Operational Action Items
- **Dispatch Geo-Rebalancing:** Dispatch driver incentives and surge pricing to underperforming boroughs.
- **Transit & Weather Verification:** Audit local MTA subway disruptions, street closures, or local road events in the affected borough.
- **Airport Fleet Allocation:** Check flight cancellation logs if airport boroughs (Queens: JFK/LGA) account for disproportionate loss.