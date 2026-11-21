from sqlalchemy.orm import Session
import models, auth
from database import SessionLocal, engine

# Create all tables
models.Base.metadata.create_all(bind=engine)

db = SessionLocal()

# Create admin
admin = models.User(
    name="Admin User",
    email="admin@school.com",
    password_hash=auth.hash_password("admin123"),
    role="admin"
)
db.add(admin)

# Create teacher
teacher = models.User(
    name="Ms. Smith",
    email="teacher@school.com",
    password_hash=auth.hash_password("teacher123"),
    role="teacher"
)
db.add(teacher)
db.commit()

# Create class
class1 = models.Class(
    name="Class 10A",
    subject="Mathematics",
    grade="10",
    teacher_id=teacher.id
)
db.add(class1)
db.commit()

# Create students
for i in range(1, 6):
    student = models.User(
        name=f"Student {i}",
        email=f"student{i}@school.com",
        password_hash=auth.hash_password("student123"),
        role="student",
        class_id=class1.id,
        total_points=i * 50
    )
    db.add(student)

db.commit()

# Create lessons
lesson1 = models.Lesson(
    title="Algebra Basics",
    description="Introduction to algebraic expressions",
    content="Learn about variables and equations",
    class_id=class1.id,
    teacher_id=teacher.id,
    order_index=1
)
lesson2 = models.Lesson(
    title="Quadratic Equations",
    description="Solving quadratic equations",
    content="Factoring and quadratic formula",
    class_id=class1.id,
    teacher_id=teacher.id,
    order_index=2
)
db.add(lesson1)
db.add(lesson2)

# Create assignment
assignment1 = models.Assignment(
    title="Homework 1: Linear Equations",
    description="Solve the following linear equations",
    class_id=class1.id,
    teacher_id=teacher.id,
    max_points=100
)
db.add(assignment1)

db.commit()
print("Seed data created successfully!")
db.close()