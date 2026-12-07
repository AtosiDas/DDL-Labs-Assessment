# RAG Retrieval Evaluation & Calibration

How `RETRIEVAL_TOP_K` and `SIMILARITY_THRESHOLD` were chosen. The results below are reproducible with:

```powershell
cd backend
python -m app.rag.ingest_samples --force
python -m app.rag.evaluate
```

## Setup

| Setting | Value |
|---|---|
| Embedding model | `sentence-transformers/all-MiniLM-L6-v2` (384-d, local CPU) |
| Retrieval | Hybrid: pgvector cosine (HNSW) + Postgres full-text (`ts_rank_cd`), merged with Reciprocal Rank Fusion (k=60) |
| Chunking | Section-aware, 180 tokens max, 30-token sentence overlap, contextual header `"<doc title> — <section>"` |
| Index | 6 sample documents → 63 chunks |
| Evaluation set | `backend/tests/data/retrieval_eval.json`: 19 supported questions with a known expected document + section, 5 unsupported questions |

## Results (MiniLM-L6-v2 + hybrid, k = 5)

| Metric | Value |
|---|---|
| hit@1 (expected section ranked first) | **17/19 (89%)** |
| hit@3 | **19/19 (100%)** |
| hit@5 | **19/19 (100%)** |
| Mean Reciprocal Rank | **0.939** |
| Correct document ranked first | 19/19 (100%) |

The two questions not ranked first still had the right section in the top 3:

| Question | Expected | Rank | Ranked first instead |
|---|---|---|---|
| How much notice do I need to give for earned leave? | Leave Policy §6 Earned Leave | 3 | §7 Carry Forward (also about earned leave) |
| How many days of paternity leave do I get? | Leave Policy §11 Special Leave | 2 | §3 Summary of Annual Entitlements |

### Score distribution (top-1 cosine similarity)

| Group | Min | Median | Max |
|---|---|---|---|
| Supported questions | 0.405 | 0.580 | 0.776 |
| Unsupported questions | 0.142 | 0.338 | 0.423 |

| Unsupported question | Top-1 score | Nearest chunk |
|---|---|---|
| What is the office wifi password? | 0.423 | IT Usage Policy §3 Passwords |
| What is the weather in Kolkata today? | 0.406 | Facilities FAQ §1 Office Timings |
| Does the company reimburse gym membership? | 0.338 | Travel Policy §8 Other Reimbursable Expenses |
| Who won the cricket match yesterday? | 0.161 | Leave Policy §10 Holidays |
| How many stock options will I get? | 0.142 | Onboarding Guide §8 Key Systems |

## Choice of k = 5

* hit@3 is already 100%, so k = 5 gives a safety margin for paraphrased questions.
* Hybrid questions need passages from two sections at once (e.g. carry-forward rules **and** casual-leave rules). k = 5 covers both.
* 5 chunks × ≤180 tokens ≈ 900 tokens of context, which keeps prompts small and keeps the model focused.

## Choice of similarity threshold = 0.35

The two groups **overlap**: the weakest supported question (paternity leave, 0.405) scores below the strongest
unsupported ones ("wifi password" 0.423, "weather" 0.406). This happens because those unsupported questions
share vocabulary with real policy sections (passwords, office). No threshold separates the groups perfectly,
so the two kinds of error were weighed:

* **Threshold too high:** a question the documents *do* answer gets "not found". This is a real failure for the user.
* **Threshold too low:** an unsupported question reaches the LLM with loosely related excerpts. The system
  prompt requires the model to say it cannot find the answer when the excerpts do not contain it, and
  out-of-scope topics such as weather are declined anyway.

The threshold is therefore set **below the weakest supported score with a margin**: 0.405 − 0.05 ≈ **0.35**.

| Threshold 0.35 | Effect |
|---|---|
| Supported questions | 19/19 pass the gate |
| Gym, stock options, cricket | Rejected at retrieval ("not found" without calling the model on excerpts) |
| Wifi password, weather | Pass the gate; handled by the grounding rule or the scope rule in the prompt |

Within an answerable query, chunks are kept if they score within `SIMILARITY_FLOOR_MARGIN` (0.10) of the
threshold, so weaker passages from the same answer are not lost.

## Effect of hybrid search

The effect depends on how strong the embedding model is. The two measurements disagree, and both are reported here.

**With MiniLM-L6-v2** (live test run, top-10, same 19 questions):

| | Vector only | Hybrid |
|---|---|---|
| MRR@10 | **0.974** | 0.965 |

On this evaluation set hybrid is **marginally worse**, a difference of about one question ranking one place lower,
while hybrid keeps the expected section in the top 3 for all 19 questions (hit@3 = 100%, from `evaluate`). The questions were written by the document author in the documents'
own vocabulary, so MiniLM alone is already near its ceiling and the keyword half adds little.

**With the offline lexical test embedder** (no semantic understanding), the keyword half helps a lot:

| | Vector only | Hybrid |
|---|---|---|
| hit@3 | 79% | 95% |
| hit@5 | 84% | 100% |
| MRR | 0.70 | 0.84 |

**Why hybrid stays on.** Real employees don't phrase questions the way the policy is written. A question
worded differently, such as *"Tell me how many leaves will be allotted at the very first time"* (the documents say
"entitled", "pro-rated", "new joiners"), returned Travel Policy §3 (score 0.28) with vector search alone during
development. Exact terms like "Rs. 5,000" or "carry forward" also benefit from keyword matching. The cost measured
above is small (MRR −0.009; hybrid hit@3 still 100%), and the automated tests guard both sides:

* `test_hybrid_does_not_degrade_retrieval`: hybrid hit@3 is never lower, and MRR stays within 0.03 of vector-only.
* `test_hybrid_handles_vocabulary_mismatch`: the question above must surface a new-joiner or entitlement section in
  the top 3. In a live run this test uses MiniLM.

`HYBRID_SEARCH=false` switches it off. A larger evaluation set with independently written, paraphrased questions
would settle the trade-off properly.

## Possible improvements

* `BAAI/bge-small-en-v1.5` (also 384-d, so no schema change) usually beats MiniLM on retrieval benchmarks.
* A cross-encoder re-ranker over the fused top-20 would likely fix the two rank-2/3 cases.
* A larger evaluation set, written by people other than the document author, would avoid optimistic bias.
