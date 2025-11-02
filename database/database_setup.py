from sqlalchemy import create_engine, Column, Integer, String, Float, Text, ForeignKey
from sqlalchemy.orm import declarative_base, relationship, sessionmaker
import datetime

Base = declarative_base()

# ---- Your Tables Here ----
class Recipe(Base):
    __tablename__ = 'recipes'
    id = Column(Integer, primary_key=True)
    title = Column(String, nullable=False)
    source_url = Column(String)
    servings = Column(String)
    total_time_minutes = Column(Integer)
    image_url = Column(String)
    rating = Column(Float)
    date_saved = Column(String, default=lambda: datetime.datetime.now().isoformat())

    ingredients = relationship("Ingredient", back_populates="recipe", cascade="all, delete-orphan")
    instructions = relationship("Instruction", back_populates="recipe", cascade="all, delete-orphan")
    tags = relationship("Tag", back_populates="recipe", cascade="all, delete-orphan")
    notes = relationship("Note", back_populates="recipe", cascade="all, delete-orphan")
    versions = relationship("Version", back_populates="recipe", cascade="all, delete-orphan")

class Ingredient(Base):
    __tablename__ = 'ingredients'
    id = Column(Integer, primary_key=True)
    recipe_id = Column(Integer, ForeignKey('recipes.id'))
    name = Column(String, nullable=False)
    quantity = Column(Float)
    unit = Column(String)
    recipe = relationship("Recipe", back_populates="ingredients")

class Instruction(Base):
    __tablename__ = 'instructions'
    id = Column(Integer, primary_key=True)
    recipe_id = Column(Integer, ForeignKey('recipes.id'))
    step_number = Column(Integer, nullable=False)
    text = Column(Text, nullable=False)
    time_seconds = Column(Integer)
    recipe = relationship("Recipe", back_populates="instructions")

class Tag(Base):
    __tablename__ = 'tags'
    id = Column(Integer, primary_key=True)
    recipe_id = Column(Integer, ForeignKey('recipes.id'))
    tag_type = Column(String, nullable=False)
    tag_value = Column(String, nullable=False)
    recipe = relationship("Recipe", back_populates="tags")

class Note(Base):
    __tablename__ = 'notes'
    id = Column(Integer, primary_key=True)
    recipe_id = Column(Integer, ForeignKey('recipes.id'))
    timestamp = Column(String, default=lambda: datetime.datetime.now().isoformat())
    note = Column(Text, nullable=False)
    recipe = relationship("Recipe", back_populates="notes")

class Version(Base):
    __tablename__ = 'versions'
    id = Column(Integer, primary_key=True)
    recipe_id = Column(Integer, ForeignKey('recipes.id'))
    timestamp = Column(String, default=lambda: datetime.datetime.now().isoformat())
    changes = Column(Text)
    recipe = relationship("Recipe", back_populates="versions")

# ---- Database Connection ----
engine = create_engine('sqlite:///recipes.db')
Base.metadata.create_all(engine)
Session = sessionmaker(bind=engine)
session = Session()

print("✅ Database created and tables initialized!")
