"""
Main purpose: Runs an interactive, multi-turn terminal chat loop with the local
Ollama model (qwen3.5:4b), grounding responses with today's date and keeping
in-memory conversation history until the user types 'exit'.
"""

from datetime import date  # Standard library helper to fetch the current system date
from ollama import chat  # Ollama Python client for sending chat/streaming requests

# Format today's date (e.g., "Thursday, 31 December 2026") for the system prompt
today = date.today().strftime("%A, %d %B %Y")

# Initialize conversation history with the assistant's role and current date
messages = [
    {
        "role": "system",
        "content": f"You are a study assistant. Today is {today}. Answer briefly and stick to the question.",
    }
]

while True:
    # Prompt the user for the next question and exit cleanly on 'exit'
    question = input("\nAsk (or 'exit'): ")
    if question == "exit":
        break

    # Record the user's message in the conversation history
    messages.append({"role": "user", "content": question})

    # Stream the model's reply token by token while accumulating the full answer
    answer = ""
    for part in chat(model="qwen3.5:4b", messages=messages, think=False, stream=True):
        text = part["message"]["content"]
        print(text, end="", flush=True)
        answer += text

    # Save the complete assistant reply so follow-up turns retain context
    messages.append({"role": "assistant", "content": answer})
