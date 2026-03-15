import google.generativeai as genai
import os
from dotenv import load_dotenv

load_dotenv()
key = os.getenv("GEMINI_API_KEY")
print("Loaded key:", key[:10] + "..." if key else "None")

genai.configure(api_key=key)

try:
    model = genai.GenerativeModel("gemini-1.5-flash")  # ✅ no 'models/' prefix
    response = model.generate_content("Test connection to Gemini API.")
    print("✅ Gemini working:", response.text)
except Exception as e:
    print("❌ Gemini error:", e)
