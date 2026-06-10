import sys
import os


sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), '../')))


import asyncio
import google.genai.errors

from execute import WorkFlow

def main():
    try:
        asyncio.run(
            WorkFlow().run()
        )
    except google.genai.errors.ServerError as e:
        print(
            "❌ Google Generative AI service is unavailable. "
            f"Details: {e}"
        )


if __name__ == "__main__":
    main()