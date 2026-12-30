import jwt
from fastapi import Header, HTTPException, Request

from .config import NEXTAUTH_SECRET
from .sources.base import Lookup, PuzzleMaker


def get_lookup(request: Request) -> Lookup:
    return request.app.state.lookup


def get_puzzle_maker(request: Request) -> PuzzleMaker:
    return request.app.state.puzzle_maker


async def require_auth(authorization: str = Header(...)) -> dict:
    if not NEXTAUTH_SECRET:
        raise HTTPException(status_code=500, detail="Server misconfigured")
    if not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="Invalid authorization header")
    token = authorization[7:]
    try:
        payload = jwt.decode(token, NEXTAUTH_SECRET, algorithms=["HS256"])
        return payload
    except jwt.PyJWTError:
        raise HTTPException(status_code=401, detail="Invalid or expired token")
