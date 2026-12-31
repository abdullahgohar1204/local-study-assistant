"""
Main purpose: Answers a single question using RAG over your ingested lecture
notes—embedding the query with embeddinggemma, retrieving the 3 closest chunks
from PostgreSQL via pgvector cosine distance, and streaming a grounded reply
from qwen3.5:4b with source citations.
"""

import psycopg  # PostgreSQL driver for Python
from ollama import chat, embed  # Ollama client for embeddings and streaming chat

# Prompt the user for one study question
question = input("Ask about your notes: ")

# Embed the question using EmbeddingGemma's query prompt prefix
vector = embed(
    model="embeddinggemma", input=f"task: search result | query: {question}"
)["embeddings"][0]

# Query PostgreSQL for the top 3 semantically closest chunks via cosine distance (<=>)
with psycopg.connect("dbname=study_assistant") as conn:
    rows = conn.execute(
        """SELECT d.file_name, c.page_number, c.content, c.chunk_id
            FROM chunks c JOIN documents d USING (document_id)
            ORDER BY c.embedding <=> %s::vector
            LIMIT 5""",
        (str(list(vector)),),  # Cast Python list to pgvector text format for %s::vector
    ).fetchall()

# Combine retrieved chunks into a single context block for the LLM
context = "\n\n".join(r[2] for r in rows)

# Constrain the model to answer strictly from the retrieved notes
messages = [
    {
        "role": "system", 
        "content": "Answer briefly using only the notes given. Do not guess or assume. If the notes don't contain the answer, reply exactly: I don't have information about this in your notes."},
    {"role": "user", "content": f"Notes:\n{context}\n\nQuestion: {question}"},
]

# Stream the grounded answer token by token without thinking blocks
answer = ""
for part in chat(model="qwen3.5:4b", messages=messages, think=False, stream=True):
    text = part["message"]["content"]
    print(text, end="", flush=True)
    answer += text

# Print the file names and page/slide numbers of the 3 retrieved chunks
print("\n\nSources searched:")
for name, page, _, _ in rows:
    print(f"- {name}, page/slide {page}")

with psycopg.connect("dbname=study_assistant") as conn:
    session = conn.execute(
        """INSERT INTO chat_sessions (user_id, course_id)
            SELECT user_id, course_id FROM courses LIMIT 1
            RETURNING session_id""").fetchone()[0]
    add = "INSERT INTO messages (session_id, sender, content) VALUES (%s, %s, %s) RETURNING message_id"
    conn.execute(add, (session, "user", question))
    reply_id = conn.execute(add, (session, "assistant", answer)).fetchone()[0]
    for r in rows:
        conn.execute("INSERT INTO message_sources VALUES (%s, %s)", (reply_id, r[3]))