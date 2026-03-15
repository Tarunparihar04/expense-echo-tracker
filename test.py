import google.generativeai as genai
from dotenv import load_dotenv
import os

# Load environment variables
load_dotenv()

# Configure Gemini
genai.configure(
    api_key=os.getenv('AIzaSyAnwVpxiB2saJEOFqBqsJP7j27T3ZSD4XY'),
    client_options={"api_endpoint": "https://generativelanguage.googleapis.com/v1"}
)


# Test Gemini API
try:
    model = genai.GenerativeModel('gemini-1-pro')
    response = model.generate_content("Hello Gemini!")
    print("Response:", response.text)
except Exception as e:
    print("API Error:", e)
