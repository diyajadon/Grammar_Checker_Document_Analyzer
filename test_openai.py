import openai
import os

openai.api_key = os.getenv("OPENAI_API_KEY")

try:
    response = openai.chat.completions.create(
        model="gpt-3.5-turbo",
        messages=[
            {"role": "user", "content": "Say hello!"}
        ]
    )
    print(response.choices[0].message.content)

except Exception as e:
    if "insufficient_quota" in str(e):
        print("⚠️ You have exceeded your OpenAI API quota. Please check your plan or wait for quota reset.")
    else:
        print(f"An unexpected error occurred: {e}")
