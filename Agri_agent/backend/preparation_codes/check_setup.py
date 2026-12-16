import os
import psycopg2
import google.generativeai as genai
from dotenv import load_dotenv

# 1. Load .env file
load_dotenv()

def check_postgres():
    print("--- Checking PostgreSQL connection ---")
    try:
        conn_url = os.getenv("DATABASE_URL")
        conn = psycopg2.connect(conn_url)
        cur = conn.cursor()
        cur.execute("SELECT version();")
        db_version = cur.fetchone()
        print(f"✅ Database connection successful!")
        print(f"   Version: {db_version[0]}")

        # Also check pgvector
        cur.execute("SELECT extversion FROM pg_extension WHERE extname = 'vector';")
        vector_version = cur.fetchone()
        if vector_version:
            print(f"✅ pgvector extension is ready (version: {vector_version[0]})")
        else:
            print("❌ pgvector extension is not activated in the current database.")

        cur.close()
        conn.close()
    except Exception as e:
        print(f"❌ Database connection failed: {e}")

def check_gemini():
    print("\n--- Checking Gemini API connection ---")
    try:
        api_key = os.getenv("GEMINI_API_KEY")
        if not api_key:
            print("❌ GEMINI_API_KEY was not found in .env")
            return

        genai.configure(api_key=api_key)

        model = genai.GenerativeModel('gemini-2.0-flash')

        # Try a simple generation request
        response = model.generate_content("Hello, can you hear me? Just reply with 'OK'.")
        print(f"✅ Gemini API responded successfully!")
        print(f"   AI reply: {response.text.strip()}")
    except Exception as e:
        print(f"❌ Gemini API call failed: {e}")

if __name__ == "__main__":
    check_postgres()
    check_gemini()
