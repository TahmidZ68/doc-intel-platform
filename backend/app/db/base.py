from sqlalchemy import JSON, Text
from sqlalchemy.dialects.postgresql import JSONB, TSVECTOR
from sqlalchemy.orm import DeclarativeBase
from pgvector.sqlalchemy import Vector


class Base(DeclarativeBase):
    pass


JSONType = JSON().with_variant(JSONB(), "postgresql")
TSVectorType = Text().with_variant(TSVECTOR(), "postgresql")


def VectorType(dim: int = 1536):
    return JSON().with_variant(Vector(dim), "postgresql")
