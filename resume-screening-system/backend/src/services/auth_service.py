from sqlalchemy.orm import Session
from passlib.context import CryptContext
from models.user import User
from schemas.user import UserCreate, UserLogin
from core.exceptions import UserNotFoundException, InvalidCredentialsException

class AuthService:
    def __init__(self, db: Session):
        self.db = db
        self.pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")

    def hash_password(self, password: str) -> str:
        return self.pwd_context.hash(password)

    def verify_password(self, plain_password: str, hashed_password: str) -> bool:
        return self.pwd_context.verify(plain_password, hashed_password)

    def register_user(self, user: UserCreate) -> User:
        hashed_password = self.hash_password(user.password)
        db_user = User(email=user.email, hashed_password=hashed_password)
        self.db.add(db_user)
        self.db.commit()
        self.db.refresh(db_user)
        return db_user

    def login_user(self, user: UserLogin) -> User:
        db_user = self.db.query(User).filter(User.email == user.email).first()
        if not db_user or not self.verify_password(user.password, db_user.hashed_password):
            raise InvalidCredentialsException("Invalid email or password")
        return db_user

    def get_user(self, user_id: int) -> User:
        db_user = self.db.query(User).filter(User.id == user_id).first()
        if not db_user:
            raise UserNotFoundException("User not found")
        return db_user