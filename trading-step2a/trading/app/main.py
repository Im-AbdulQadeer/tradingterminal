import asyncio
from contextlib import asynccontextmanager
from fastapi import FastAPI
from .market import Market

market = None

@asynccontextmanager
async def lifespan(app):
    global market
    market = Market()
    task = asyncio.create_task(market.run())
    yield
    task.cancel()

app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None)

@app.get("/status")
async def status():
    return market.status()
