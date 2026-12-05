"""Run: python -m app.run   (or: uvicorn app.main:app --factory)"""
import uvicorn

from app.config import get_settings

if __name__ == "__main__":
    s = get_settings()
    uvicorn.run("app.main:create_app", factory=True, host=s.HOST, port=s.PORT, reload=s.DEBUG)
