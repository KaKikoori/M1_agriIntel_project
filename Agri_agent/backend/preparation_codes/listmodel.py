# backend/preparation_codes/listmodel.py
import os
from pathlib import Path
from google import genai
from dotenv import load_dotenv

# 1. Load .env precisely
base_dir = Path(__file__).resolve().parent.parent
load_dotenv(dotenv_path=base_dir / ".env")

api_key = os.getenv("GEMINI_API_KEY")
print(f"--- Debug Info ---")
print(f"API key loaded: {api_key is not None}")

if not api_key:
    print("❌ Error: please ensure .env is in the backend directory and contains GEMINI_API_KEY")
else:
    # 2. Use the new client
    client = genai.Client(api_key=api_key)
    print("--- Fetching available model list ---")
    try:
        # List all available models
        for m in client.models.list():
            print(f"✅ Available model: {m.name}")
    except Exception as e:
        print(f"❌ Fetch failed: {e}")
