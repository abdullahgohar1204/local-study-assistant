# Indexing & `EXPLAIN ANALYZE` Notes

All benchmarks were executed against the live `study_assistant` PostgreSQL 18.7 database (`pgvector`, 79 ingested 768-d chunks across 2 PPTX documents) after applying [`indexes_and_views.sql`](indexes_and_views.sql).

## Indexes Added

| Index                             | Type                                                       | Table / Column                 | Purpose                                                |
| :-------------------------------- | :--------------------------------------------------------- | :----------------------------- | :----------------------------------------------------- |
| `idx_chunks_embedding_hnsw`       | **HNSW** (`vector_cosine_ops`, `m=16, ef_construction=64`) | `chunks(embedding)`            | Approximate nearest-neighbor cosine similarity (`<=>`) |
| `idx_chunks_search_vector_gin`    | **GIN**                                                    | `chunks(search_vector)`        | Full-text keyword search (`@@` with `tsquery`)         |
| `idx_courses_user_id`             | B-tree                                                     | `courses(user_id)`             | FK join & cascade delete                               |
| `idx_topics_course_id`            | B-tree                                                     | `topics(course_id)`            | FK join & cascade delete                               |
| `idx_documents_course_id`         | B-tree                                                     | `documents(course_id)`         | Course scoping filter & cascade                        |
| `idx_chunks_document_id`          | B-tree                                                     | `chunks(document_id)`          | Document-chunk joins & cascade                         |
| `idx_chat_sessions_user_id`       | B-tree                                                     | `chat_sessions(user_id)`       | User session lookup                                    |
| `idx_chat_sessions_course_id`     | B-tree                                                     | `chat_sessions(course_id)`     | Course session lookup                                  |
| `idx_messages_session_id`         | B-tree                                                     | `messages(session_id)`         | Chat history retrieval                                 |
| `idx_message_sources_chunk_id`    | B-tree                                                     | `message_sources(chunk_id)`    | Reverse citation lookup (`message_id` covered by PK)   |
| `idx_quizzes_course_id`           | B-tree                                                     | `quizzes(course_id)`           | Course quizzes lookup                                  |
| `idx_questions_quiz_id`           | B-tree                                                     | `questions(quiz_id)`           | Quiz rendering                                         |
| `idx_questions_topic_id`          | B-tree                                                     | `questions(topic_id)`          | Weak-topic aggregation                                 |
| `idx_questions_chunk_id`          | B-tree                                                     | `questions(chunk_id)`          | Question source citation lookup                        |
| `idx_attempts_quiz_id`            | B-tree                                                     | `attempts(quiz_id)`            | Quiz attempt counts & history                          |
| `idx_attempts_user_id`            | B-tree                                                     | `attempts(user_id)`            | Student attempt history                                |
| `idx_attempt_answers_question_id` | B-tree                                                     | `attempt_answers(question_id)` | Per-question analytics (`attempt_id` covered by PK)    |

---

## Summary of Measured Plans (79 chunks)

| Query                          | Plan (Default Planner)        | Plan (`enable_seqscan = off`)                             | Buffers (`shared hit`) | Execution Time                                |
| :----------------------------- | :---------------------------- | :-------------------------------------------------------- | :--------------------- | :-------------------------------------------- |
| Top-5 Vector (`<=>`)           | `Sort` + `Seq Scan on chunks` | **`Index Scan using idx_chunks_embedding_hnsw`**          | `171` → **`130`**      | `0.841 ms` → **`0.522 ms`**                   |
| Full-Text Search (`@@`)        | `Sort` + `Seq Scan on chunks` | **`Bitmap Index Scan on idx_chunks_search_vector_gin`**   | `19` → **`13`**        | `0.349 ms` (joined) / `0.640 ms` (standalone) |
| FK Join (`chunks ⋈ documents`) | `Hash Join` / `Nested Loop`   | **`Index Scan using idx_chunks_document_id`** + `Memoize` | **`17`**               | **`0.175 ms`**                                |

> **Why PostgreSQL prefers `Seq Scan` by default at 79 rows:** With only 79 rows fitting in ~10 heap pages, the cost-based optimizer correctly judges a sequential scan to have lower startup cost (`cost=0.00..10.99`) than traversing an HNSW graph (`cost=164.59..205.58`). Using `SET LOCAL enable_seqscan = off;` confirms all three index families (HNSW, GIN, B-tree) are valid, active, and selected for their respective operators. As ingested lecture notes grow into thousands of chunks, the planner switches automatically to HNSW/GIN/B-tree scans without query changes.

> **Important HNSW planner note:** `pgvector` HNSW index scans trigger when `ORDER BY embedding <=> %s::vector` uses a **bound parameter or constant vector** (as in `ask.py`), not a scalar subquery like `(SELECT embedding FROM chunks LIMIT 1)`.

---

## Recorded `EXPLAIN ANALYZE` Output

### 1. Vector Similarity Search (`pgvector` `<=>`)

**Default planner (79 rows, parameterized vector):**

```text
Limit  (cost=12.30..12.31 rows=5 width=12) (actual time=0.757..0.760 rows=5.00 loops=1)
  Buffers: shared hit=171
  ->  Sort  (cost=12.30..12.50 rows=79 width=12) (actual time=0.755..0.756 rows=5.00 loops=1)
        Sort Key: ((embedding <=> '[...768-d vector...]'::vector))
        Sort Method: top-N heapsort  Memory: 25kB
        Buffers: shared hit=171
        ->  Seq Scan on chunks  (cost=0.00..10.99 rows=79 width=12) (actual time=0.036..0.659 rows=79.00 loops=1)
              Buffers: shared hit=168
Planning Time: 0.421 ms
Execution Time: 0.841 ms
```

**With `SET LOCAL enable_seqscan = off;` (HNSW verified):**

```text
Limit  (cost=164.59..167.19 rows=5 width=12) (actual time=0.436..0.476 rows=5.00 loops=1)
  Buffers: shared hit=130
  ->  Index Scan using idx_chunks_embedding_hnsw on chunks  (cost=164.59..205.58 rows=79 width=12) (actual time=0.434..0.473 rows=5.00 loops=1)
        Order By: (embedding <=> '[...768-d vector...]'::vector)
        Index Searches: 1
        Buffers: shared hit=130
Planning Time: 0.132 ms
Execution Time: 0.522 ms
```

### 2. Full-Text Keyword Search (`tsvector` `@@`)

**With `SET LOCAL enable_seqscan = off;` (GIN verified):**

```text
Limit  (cost=21.43..21.44 rows=1 width=8) (actual time=0.565..0.568 rows=4.00 loops=1)
  Buffers: shared hit=13
  ->  Sort  (cost=21.43..21.44 rows=1 width=8) (actual time=0.562..0.564 rows=4.00 loops=1)
        Sort Key: (ts_rank_cd(search_vector, '''breadth'' & ''first'' & ''search'''::tsquery)) DESC
        Sort Method: quicksort  Memory: 25kB
        Buffers: shared hit=13
        ->  Bitmap Heap Scan on chunks  (cost=17.41..21.42 rows=1 width=8) (actual time=0.337..0.530 rows=4.00 loops=1)
              Recheck Cond: (search_vector @@ '''breadth'' & ''first'' & ''search'''::tsquery)
              Heap Blocks: exact=3
              Buffers: shared hit=10
              ->  Bitmap Index Scan on idx_chunks_search_vector_gin  (cost=0.00..17.41 rows=1 width=0) (actual time=0.052..0.053 rows=4.00 loops=1)
                    Index Cond: (search_vector @@ '''breadth'' & ''first'' & ''search'''::tsquery)
                    Index Searches: 1
                    Buffers: shared hit=7
Planning Time: 2.605 ms
Execution Time: 0.640 ms
```

### 3. Foreign-Key Join (`chunks` ⋈ `documents`)

**With `SET LOCAL enable_seqscan = off;` (B-tree FK index verified):**

```text
Nested Loop  (cost=0.28..25.50 rows=79 width=31) (actual time=0.025..0.118 rows=79.00 loops=1)
  Buffers: shared hit=17
  ->  Index Scan using idx_chunks_document_id on chunks c  (cost=0.14..22.90 rows=79 width=8) (actual time=0.007..0.047 rows=79.00 loops=1)
        Index Searches: 1
        Buffers: shared hit=13
  ->  Memoize  (cost=0.14..0.31 rows=1 width=31) (actual time=0.000..0.000 rows=1.00 loops=79)
        Cache Key: c.document_id
        Cache Mode: logical
        Hits: 77  Misses: 2  Evictions: 0  Overflows: 0  Memory Usage: 1kB
        Buffers: shared hit=4
        ->  Index Scan using documents_pkey on documents d  (cost=0.13..0.30 rows=1 width=31) (actual time=0.004..0.004 rows=1.00 loops=2)
              Index Cond: (document_id = c.document_id)
              Filter: (course_id = 1)
              Index Searches: 2
              Buffers: shared hit=4
Planning Time: 0.763 ms
Execution Time: 0.175 ms
```
