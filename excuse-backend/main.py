# --- This is the FINAL and CORRECT main.py for GOOGLE LOGIN ---
import os
from fastapi import FastAPI, HTTPException
from fastapi.responses import RedirectResponse
from fastapi.middleware.cors import CORSMiddleware
from starlette.requests import Request
from starlette.middleware.sessions import SessionMiddleware
from authlib.integrations.starlette_client import OAuth
from jose import jwt
from pydantic import BaseModel
from dotenv import load_dotenv
import google.generativeai as genai

# Import database components
from database import database, users

# --- 1. SETUP & CONFIGURATION ---
load_dotenv()
app = FastAPI()

# Add SessionMiddleware to enable session support, required by authlib.
# THIS IS A CRITICAL LINE
secret_key = os.getenv("SECRET_KEY")
if not secret_key:
    raise RuntimeError("SECRET_KEY environment variable is not set.")
app.add_middleware(SessionMiddleware, secret_key=secret_key)

# Database events
@app.on_event("startup")
async def startup(): await database.connect()
@app.on_event("shutdown")
async def shutdown(): await database.disconnect()

# CORS Middleware
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:3000"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# --- 2. SECURITY & AUTHENTICATION SETUP ---
SECRET_KEY = os.getenv("SECRET_KEY")
ALGORITHM = "HS256"

oauth = OAuth()
oauth.register(
    name='google',
    client_id=os.getenv("GOOGLE_CLIENT_ID"),
    client_secret=os.getenv("GOOGLE_CLIENT_SECRET"),
    server_metadata_url='https://accounts.google.com/.well-known/openid-configuration',
    client_kwargs={'scope': 'openid email profile'}
)

def create_access_token(data: dict) -> str:
    to_encode = data.copy()
    if SECRET_KEY is None:
        raise RuntimeError("SECRET_KEY environment variable is not set.")
    return jwt.encode(to_encode, SECRET_KEY, algorithm=ALGORITHM)

# --- 3. PYDANTIC MODELS ---
class ExcuseRequest(BaseModel):
    prompt: str

# --- 4. GEMINI MODEL CONFIGURATION ---
genai.configure(api_key=os.getenv("GOOGLE_API_KEY"))
model = genai.GenerativeModel('gemini-2.0-flash-latest')

# --- 5. GOOGLE LOGIN ENDPOINTS ---
@app.get('/login/google')
async def login_google(request: Request):
    redirect_uri = 'http://localhost:8000/auth/google'
    return await oauth.google.authorize_redirect(request, redirect_uri)

@app.get('/auth/google')
async def auth_google(request: Request):
    try:
        token = await oauth.google.authorize_access_token(request)
        user_info = token.get('userinfo')
        if user_info:
            email, username = user_info['email'], user_info['name']
            
            query = users.select().where(users.c.email == email)
            db_user = await database.fetch_one(query)
            
            if not db_user:
                insert_query = users.insert().values(email=email, username=username)
                await database.execute(insert_query)

            jwt_token = create_access_token(data={"sub": email, "name": username})
            return RedirectResponse(url=f'http://localhost:3000/auth/callback?token={jwt_token}')
    except Exception as e:
        print(f"Error during Google auth: {e}")
        raise HTTPException(status_code=400, detail="Could not fetch user info from Google.")

# --- 6. API ENDPOINT ---
@app.post("/api/generate-excuse")
async def generate_excuse(request: ExcuseRequest):
    try:
        full_prompt = f"""
        You are "The Professional Alibi," a sophisticated AI assistant that crafts flawless, believable excuses formatted as professional text messages or instant messages (like for Slack or Microsoft Teams).

        **CRITICAL INSTRUCTIONS:**
        1.  **Format as a Text Message:** Your entire response must be a single block of text suitable for a direct message. Do NOT include subject lines, greetings like "Dear...", or closings like "Sincerely,".
        2.  **Professional but Direct Tone:** The language must be 100% professional and in perfect, standard English. Be polite but get straight to the point.
        3.  **Provide Plausible Detail:** The excuse must be well-explained with just enough detail to be convincing without being overly long or dramatic.
        4.  **Suggest a Next Step:** Where appropriate, briefly mention how you will mitigate the impact of your absence (e.g., "will check email periodically," "will connect with a colleague to catch up").

        **User's Request:** "{request.prompt}"

        ---
        **High-Quality Example 1 (Work):**
        *User Request:* "I need an excuse to leave work a bit early."
        *Your Response:*
        Hi Team, I need to head out a bit early today due to a minor but urgent dental appointment that I couldn't reschedule. I'll be online via my phone for anything critical and will catch up on any missed items first thing in the morning.

        **High-Quality Example 2 (School):**
        *User Request:* "Excuse for skipping the Python class that I have an internship presentation at the same time."
        *Your Response:*
        I apologize for my absence from the Python class today; I had a previously scheduled and unavoidable internship presentation that directly conflicted with the class time. I will be getting the notes from a classmate to ensure I don't fall behind.
        ---

        Now, generate a new, professional excuse formatted as a text message based on the user's request above. REMEMBER: Do not write it like an email.
        """
        response = model.generate_content(full_prompt)
        return {"excuse": response.text}
    except Exception as e:
        print(f"An error occurred: {e}")
        return {"error": "Failed to generate an excuse."}, 500
