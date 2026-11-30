"""SQLAlchemy 2.0 models. One schema, created by Base.metadata.create_all."""
from __future__ import annotations

import datetime as dt

from sqlalchemy import Boolean, Float, ForeignKey, Integer, String, Text, UniqueConstraint, create_engine
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship, sessionmaker
from sqlalchemy import event

TAG_KINDS = ("dish_type", "meal_type", "ethnicity")


def _now() -> str:
    return dt.datetime.now().isoformat(timespec="seconds")


class Base(DeclarativeBase):
    pass


class Recipe(Base):
    __tablename__ = "recipes"
    id: Mapped[int] = mapped_column(primary_key=True)
    title: Mapped[str] = mapped_column(String, nullable=False)
    source_url: Mapped[str | None] = mapped_column(String, unique=True)
    source_text: Mapped[str | None] = mapped_column(String)  # free-text source ("Grandma", "Cookbook p.12")
    image_file: Mapped[str | None] = mapped_column(String)  # filename inside the images directory
    source_file: Mapped[str | None] = mapped_column(String, unique=True)  # import idempotency key
    servings: Mapped[str | None] = mapped_column(String)
    total_time_minutes: Mapped[int | None] = mapped_column(Integer)
    image_url: Mapped[str | None] = mapped_column(String)
    rating: Mapped[int | None] = mapped_column(Integer)  # 1-5; NULL = not rated / not made yet
    made: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[str] = mapped_column(String, default=_now)
    updated_at: Mapped[str] = mapped_column(String, default=_now, onupdate=_now)

    ingredients: Mapped[list[Ingredient]] = relationship(
        back_populates="recipe", cascade="all, delete-orphan", order_by="Ingredient.position")
    instructions: Mapped[list[Instruction]] = relationship(
        back_populates="recipe", cascade="all, delete-orphan", order_by="Instruction.position")
    tags: Mapped[list[Tag]] = relationship(back_populates="recipe", cascade="all, delete-orphan")
    notes: Mapped[list[Note]] = relationship(
        back_populates="recipe", cascade="all, delete-orphan", order_by="Note.id")

    def tag_values(self, kind: str) -> list[str]:
        return sorted(t.value for t in self.tags if t.kind == kind)


class Ingredient(Base):
    __tablename__ = "ingredients"
    id: Mapped[int] = mapped_column(primary_key=True)
    recipe_id: Mapped[int] = mapped_column(ForeignKey("recipes.id", ondelete="CASCADE"), index=True)
    position: Mapped[int] = mapped_column(Integer)
    raw: Mapped[str] = mapped_column(Text)            # the text exactly as written; source of truth
    quantity: Mapped[float | None] = mapped_column(Float)  # best-effort parse
    unit: Mapped[str | None] = mapped_column(String)
    name: Mapped[str | None] = mapped_column(String)
    group: Mapped[str | None] = mapped_column(String)  # e.g. "Sauce"
    recipe: Mapped[Recipe] = relationship(back_populates="ingredients")


class Instruction(Base):
    __tablename__ = "instructions"
    id: Mapped[int] = mapped_column(primary_key=True)
    recipe_id: Mapped[int] = mapped_column(ForeignKey("recipes.id", ondelete="CASCADE"), index=True)
    position: Mapped[int] = mapped_column(Integer)
    text: Mapped[str] = mapped_column(Text)
    group: Mapped[str | None] = mapped_column(String)
    recipe: Mapped[Recipe] = relationship(back_populates="instructions")


class Tag(Base):
    __tablename__ = "tags"
    __table_args__ = (UniqueConstraint("recipe_id", "kind", "value"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    recipe_id: Mapped[int] = mapped_column(ForeignKey("recipes.id", ondelete="CASCADE"), index=True)
    kind: Mapped[str] = mapped_column(String, index=True)
    value: Mapped[str] = mapped_column(String, index=True)
    recipe: Mapped[Recipe] = relationship(back_populates="tags")


class Note(Base):
    __tablename__ = "notes"
    id: Mapped[int] = mapped_column(primary_key=True)
    recipe_id: Mapped[int] = mapped_column(ForeignKey("recipes.id", ondelete="CASCADE"), index=True)
    created_at: Mapped[str] = mapped_column(String, default=_now)
    text: Mapped[str] = mapped_column(Text)
    recipe: Mapped[Recipe] = relationship(back_populates="notes")


class ChatSession(Base):
    __tablename__ = "chat_sessions"
    id: Mapped[int] = mapped_column(primary_key=True)
    created_at: Mapped[str] = mapped_column(String, default=_now)
    current_recipe_id: Mapped[int | None] = mapped_column(ForeignKey("recipes.id", ondelete="SET NULL"))
    mode: Mapped[str] = mapped_column(String, default="chat")          # chat | cooking
    cook_step: Mapped[int] = mapped_column(Integer, default=0)
    context: Mapped[str | None] = mapped_column(Text)                  # dialog.Focus as JSON: what we're talking about
    messages: Mapped[list[ChatMessage]] = relationship(
        back_populates="session", cascade="all, delete-orphan", order_by="ChatMessage.id")


class ChatMessage(Base):
    __tablename__ = "chat_messages"
    id: Mapped[int] = mapped_column(primary_key=True)
    session_id: Mapped[int] = mapped_column(ForeignKey("chat_sessions.id", ondelete="CASCADE"), index=True)
    role: Mapped[str] = mapped_column(String)                          # user | assistant
    text: Mapped[str] = mapped_column(Text)
    created_at: Mapped[str] = mapped_column(String, default=_now)
    session: Mapped[ChatSession] = relationship(back_populates="messages")


class PendingAction(Base):
    """A proposed change waiting for the user's yes/no. Only confirmed actions ever touch recipes."""
    __tablename__ = "pending_actions"
    id: Mapped[int] = mapped_column(primary_key=True)
    session_id: Mapped[int] = mapped_column(ForeignKey("chat_sessions.id", ondelete="CASCADE"), index=True)
    recipe_id: Mapped[int] = mapped_column(ForeignKey("recipes.id", ondelete="CASCADE"))
    payload: Mapped[str] = mapped_column(Text)                         # JSON edit operation
    summary: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String, default="pending")     # pending | applied | cancelled
    created_at: Mapped[str] = mapped_column(String, default=_now)


class RecipeRevision(Base):
    """Snapshot of a recipe taken *before* an assistant edit; restoring it is 'undo'."""
    __tablename__ = "recipe_revisions"
    id: Mapped[int] = mapped_column(primary_key=True)
    recipe_id: Mapped[int] = mapped_column(ForeignKey("recipes.id", ondelete="CASCADE"), index=True)
    created_at: Mapped[str] = mapped_column(String, default=_now)
    reason: Mapped[str] = mapped_column(Text)
    snapshot: Mapped[str] = mapped_column(Text)                        # JSON
    undone: Mapped[bool] = mapped_column(Boolean, default=False)


def make_session_factory(url: str = "sqlite:///recipes.db"):
    engine = create_engine(url)
    if url.startswith("sqlite"):
        @event.listens_for(engine, "connect")
        def _fk(conn, _):  # SQLite ignores FKs unless asked
            conn.execute("PRAGMA foreign_keys=ON")
    Base.metadata.create_all(engine)
    _migrate(engine)
    return sessionmaker(bind=engine, expire_on_commit=False)


def _migrate(engine) -> None:
    """Add columns introduced after a database was first created (create_all never alters tables)."""
    from sqlalchemy import inspect, text
    insp = inspect(engine)
    have = {c["name"] for c in insp.get_columns("recipes")}
    with engine.begin() as conn:
        for col in ("source_text", "image_file"):
            if col not in have:
                conn.execute(text(f"ALTER TABLE recipes ADD COLUMN {col} VARCHAR"))
        if "chat_sessions" in insp.get_table_names():
            if "context" not in {c["name"] for c in insp.get_columns("chat_sessions")}:
                conn.execute(text("ALTER TABLE chat_sessions ADD COLUMN context TEXT"))
