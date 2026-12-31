from datetime import date
from ollama import chat

today = date.today().strftime("%A, %d %B %Y")
messages = [{"role": "system", "content": f"You are a study assistant. Today is {today}. Answer briefly and stick to the question."}]

while True:
    question = input("\nAsk (or 'exit'): ")
    if question == "exit":
        break
    messages.append({"role": "user", "content": question})

    answer = ""
    for part in chat(model="qwen3.5:4b", messages=messages, think=False, stream=True):
        text = part["message"]["content"]
        print(text, end="", flush=True)
        answer += text
    messages.append({"role": "assistant", "content": answer})

