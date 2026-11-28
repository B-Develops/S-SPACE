@echo off
cd /d "C:\Users\MBA-2\Documents\Coding\S-SPACE (ledger)\backend"

echo Starting School App Backend...
echo.

echo Creating database tables...
python -c "from database import engine; import models; models.Base.metadata.create_all(bind=engine); print('Tables created')"

echo.
echo Starting FastAPI server on http://localhost:8001
echo.
python -m uvicorn main:app --host 0.0.0.0 --port 8001