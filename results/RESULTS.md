# Measured Results

## 1. Grounded Extraction and Selective Abstention

| Method | Cases | Field Accuracy (95% CI) | Citation Section Accuracy (95% CI) | False-Action Rate on Unresolvable (95% CI) | Auto-Action Coverage | Errors | Avg ms |
|---|---:|---|---|---|---:|---:|---:|
| `ollama_direct:llama3.2:latest` | 30 | 94.6% (369/390, 95% CI 91.9-96.5%) | 83.3% (150/180, 95% CI 77.2-88.1%) | 100.0% (8/8, 95% CI 67.6-100.0%) | 100.0% (30/30) | 0 | 18528.8 |
| `ollama_direct:qwen2.5-coder:latest` | 21 | 97.1% (265/273, 95% CI 94.3-98.5%) | 100.0% (126/126, 95% CI 97.0-100.0%) | 75.0% (6/8, 95% CI 40.9-92.9%) | 90.5% (19/21) | 0 | 44439.1 |
| `ollama_verified:llama3.2:latest` | 30 | 94.6% (369/390, 95% CI 91.9-96.5%) | 83.3% (150/180, 95% CI 77.2-88.1%) | 0.0% (0/8, 95% CI 0.0-32.4%) | 56.7% (17/30) | 0 | 18528.8 |
| `ollama_verified:qwen2.5-coder:latest` | 21 | 97.1% (265/273, 95% CI 94.3-98.5%) | 100.0% (126/126, 95% CI 97.0-100.0%) | 0.0% (0/8, 95% CI 0.0-32.4%) | 38.1% (8/21) | 0 | 44439.1 |
| `regex_baseline` | 30 | 73.3% (286/390, 95% CI 68.7-77.5%) | 73.3% (132/180, 95% CI 66.4-79.3%) | 0.0% (0/8, 95% CI 0.0-32.4%) | 46.7% (14/30) | 0 | 1.6 |

### Breakdown by document layout

| Method | Layout | Cases | Field Accuracy | Action Accuracy |
|---|---|---:|---|---|
| `ollama_direct:llama3.2:latest` | standard | 22 | 96.2% (275/286, 95% CI 93.2-97.8%) | 63.6% (14/22, 95% CI 43.0-80.3%) |
| `ollama_direct:llama3.2:latest` | prose | 8 | 90.4% (94/104, 95% CI 83.2-94.7%) | 100.0% (8/8, 95% CI 67.6-100.0%) |
| `ollama_direct:qwen2.5-coder:latest` | standard | 16 | 100.0% (208/208, 95% CI 98.2-100.0%) | 62.5% (10/16, 95% CI 38.6-81.5%) |
| `ollama_direct:qwen2.5-coder:latest` | prose | 5 | 87.7% (57/65, 95% CI 77.5-93.6%) | 100.0% (5/5, 95% CI 56.6-100.0%) |
| `ollama_verified:llama3.2:latest` | standard | 22 | 96.2% (275/286, 95% CI 93.2-97.8%) | 86.4% (19/22, 95% CI 66.7-95.3%) |
| `ollama_verified:llama3.2:latest` | prose | 8 | 90.4% (94/104, 95% CI 83.2-94.7%) | 75.0% (6/8, 95% CI 40.9-92.9%) |
| `ollama_verified:qwen2.5-coder:latest` | standard | 16 | 100.0% (208/208, 95% CI 98.2-100.0%) | 100.0% (16/16, 95% CI 80.6-100.0%) |
| `ollama_verified:qwen2.5-coder:latest` | prose | 5 | 87.7% (57/65, 95% CI 77.5-93.6%) | 0.0% (0/5, 95% CI 0.0-43.4%) |
| `regex_baseline` | standard | 22 | 100.0% (286/286, 95% CI 98.7-100.0%) | 100.0% (22/22, 95% CI 85.1-100.0%) |
| `regex_baseline` | prose | 8 | 0.0% (0/104, 95% CI 0.0-3.6%) | 0.0% (0/8, 95% CI 0.0-32.4%) |

## 2. Saga Writeback Chaos Benchmark

| Method | Workflows | Workflows with Orphaned Records (95% CI) | Double-Charge Workflows | Ledger Integrity Pass Rate (95% CI) | Avg ms |
|---|---:|---|---:|---|---:|
| `naive_sequential` | 100 | 38.0% (38/100, 95% CI 29.1-47.8%) | 12/100 (12.0%) | 62.0% (62/100, 95% CI 52.2-70.9%) | 0.76 |
| `plan_saga` | 100 | 0.0% (0/100, 95% CI 0.0-3.7%) | 0/100 (0.0%) | 100.0% (100/100, 95% CI 96.3-100.0%) | 0.88 |
