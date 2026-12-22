import os

from dotenv import load_dotenv
from openai import OpenAI


def main() -> None:
    load_dotenv()
    client = OpenAI(
        api_key=os.getenv("API_KEY"),
        base_url=os.getenv("BASE_URL"),
    )
    model = os.getenv("MODEL")
    print("Chatbot 已启动，Ctrl+C 退出。")

    while True:
        try:
            user_input = input("\n你: ").strip()
            if not user_input:
                continue

            print("AI: ", end="", flush=True)
            stream = client.chat.completions.create(
                model=model,
                messages=[{"role": "user", "content": user_input}],
                stream=True,
            )
            for chunk in stream:
                delta = chunk.choices[0].delta.content
                if delta:
                    print(delta, end="", flush=True)
            print()
        except KeyboardInterrupt:
            print("\n再见！")
            break
