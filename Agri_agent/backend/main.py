import os
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from routers import auth, diagnose
from fastapi.staticfiles import StaticFiles
from database.connection import init_database

app = FastAPI(title="Agri AI - Intelligent Agriculture Diagnosis System")
app.mount("/uploads", StaticFiles(directory="uploads"), name="uploads")

origins = [
    "http://localhost:5173",
    "http://127.0.0.1:5173",
]

app.add_middleware(
    CORSMiddleware,
    allow_origins=origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(auth.router)
app.include_router(diagnose.router)

@app.get("/")
async def root():
    return {
        "message": "Welcome to Agri AI API",
        "status": "online",
        "capabilities": ["image_diagnosis", "plant_analysis"]
    }

@app.on_event("startup")
async def startup_event():
    try:
        init_database()
    except Exception as exc:
        print(f"⚠️ Database initialization warning: {exc}")

if __name__ == "__main__":
    import uvicorn
    uvicorn.run("main:app", host="127.0.0.1", port=8000, reload=True)