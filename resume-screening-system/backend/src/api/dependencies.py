from fastapi import Depends, HTTPException, status
from fastapi.security import OAuth2PasswordBearer
from .core.security import verify_token
from .models.user import User
from .repositories.user_repository import UserRepository

oauth2_scheme = OAuth2PasswordBearer(tokenUrl="token")

async def get_current_user(token: str = Depends(oauth2_scheme)) -> User:
    user = verify_token(token)
    if not user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid authentication credentials",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return user

async def get_user_repository() -> UserRepository:
    return UserRepository()