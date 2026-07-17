import os
from contextlib import asynccontextmanager
from datetime import datetime
from typing import Generator

from fastapi import Depends, FastAPI, HTTPException, status
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import DateTime, String, Text, create_engine, func, select
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column, sessionmaker


DATABASE_URL = os.getenv("DATABASE_URL")
if not DATABASE_URL:
    database_host = os.getenv("DB_HOST", "localhost")
    database_port = os.getenv("DB_PORT", "5432")
    database_name = os.getenv("POSTGRES_DB", "dockerapp")
    database_user = os.getenv("POSTGRES_USER", "postgres")
    database_password = os.getenv("POSTGRES_PASSWORD", "postgres")
    DATABASE_URL = (
        f"postgresql+psycopg://{database_user}:{database_password}"
        f"@{database_host}:{database_port}/{database_name}"
    )

if DATABASE_URL.startswith("postgresql://"):
    DATABASE_URL = DATABASE_URL.replace("postgresql://", "postgresql+psycopg://", 1)

CORS_ORIGINS = [
    origin.strip()
    for origin in os.getenv(
        "CORS_ORIGINS",
        "http://localhost:5173,http://127.0.0.1:5173",
    ).split(",")
    if origin.strip()
]
CORS_ALLOW_CREDENTIALS = (
    os.getenv("CORS_ALLOW_CREDENTIALS", "true").lower() == "true"
)

engine = create_engine(DATABASE_URL, pool_pre_ping=True)
SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)


class Base(DeclarativeBase):
    pass


class DockerConfig(Base):
    __tablename__ = "docker_configs"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(100), unique=True, index=True)
    config_type: Mapped[str] = mapped_column(String(20))
    content: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class ConfigCreate(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    config_type: str = Field(pattern="^(dockerfile|compose)$")
    content: str = Field(min_length=1)


class ConfigUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=100)
    config_type: str | None = Field(default=None, pattern="^(dockerfile|compose)$")
    content: str | None = Field(default=None, min_length=1)


class ConfigResponse(ConfigCreate):
    model_config = ConfigDict(from_attributes=True)

    id: int
    created_at: datetime


def get_db() -> Generator[Session, None, None]:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


@asynccontextmanager
async def lifespan(_: FastAPI):
    Base.metadata.create_all(bind=engine)
    yield


app = FastAPI(
    title="Docker Config API",
    description="API de démonstration FastAPI avec PostgreSQL",
    version="1.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=CORS_ORIGINS,
    allow_credentials=CORS_ALLOW_CREDENTIALS,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/")
def root() -> dict[str, str]:
    return {"message": "Docker Config API fonctionne"}


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.post(
    "/configs",
    response_model=ConfigResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_config(payload: ConfigCreate, db: Session = Depends(get_db)):
    existing = db.scalar(
        select(DockerConfig).where(DockerConfig.name == payload.name)
    )
    if existing:
        raise HTTPException(status_code=409, detail="Ce nom existe déjà")

    config = DockerConfig(**payload.model_dump())
    db.add(config)
    db.commit()
    db.refresh(config)
    return config


@app.get("/configs", response_model=list[ConfigResponse])
def list_configs(db: Session = Depends(get_db)):
    return db.scalars(select(DockerConfig).order_by(DockerConfig.id)).all()


@app.get("/configs/{config_id}", response_model=ConfigResponse)
def get_config(config_id: int, db: Session = Depends(get_db)):
    config = db.get(DockerConfig, config_id)
    if not config:
        raise HTTPException(status_code=404, detail="Configuration introuvable")
    return config


@app.patch("/configs/{config_id}", response_model=ConfigResponse)
def update_config(
    config_id: int,
    payload: ConfigUpdate,
    db: Session = Depends(get_db),
):
    config = db.get(DockerConfig, config_id)
    if not config:
        raise HTTPException(status_code=404, detail="Configuration introuvable")

    for field, value in payload.model_dump(exclude_unset=True).items():
        setattr(config, field, value)

    db.commit()
    db.refresh(config)
    return config


@app.delete("/configs/{config_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_config(config_id: int, db: Session = Depends(get_db)) -> None:
    config = db.get(DockerConfig, config_id)
    if not config:
        raise HTTPException(status_code=404, detail="Configuration introuvable")

    db.delete(config)
    db.commit()
