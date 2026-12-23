"""Synthetic students and grade-card records. Everything here is fictional.

Plain-English logic: to test the pipeline we need cards whose true contents we know exactly, and we must not
use real students' records. So we invent students (names, enrollment numbers, courses, grades), work out their
SGPA and CGPA the way a real card does, and only then draw the card. A fixed random seed makes the invented
data repeatable. This file also holds the small functions that damage a card's CONTENT on purpose (a wrong
SGPA, a wrong total, a re-issued card that disagrees with the original), because the pipeline must catch
contradictions as well as misreads. Any resemblance to a real person is a coincidence.
"""
from __future__ import annotations

import copy
import random
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from typing import Dict, List, Sequence, Set

from nebula.config import load_grading

FIRST_NAMES = (
    "Aarav", "Vihaan", "Aditya", "Arjun", "Rohan", "Karan", "Ishaan", "Kabir", "Neel", "Yash",
    "Harsh", "Rahul", "Siddharth", "Vivek", "Ananya", "Diya", "Isha", "Kavya", "Meera", "Nisha",
    "Priya", "Riya", "Saanvi", "Tara", "Aisha", "Pooja", "Sneha", "Tanvi", "Anika", "Mihir",
    "Nikhil", "Pranav", "Rishi", "Sahil", "Tanmay", "Utkarsh", "Varun", "Zoya", "Devika", "Kiran",
)
LAST_NAMES = (
    "Sharma", "Verma", "Patel", "Mehta", "Shah", "Desai", "Iyer", "Nair", "Reddy", "Gupta",
    "Singh", "Kapoor", "Malhotra", "Bansal", "Chauhan", "Trivedi", "Pandya", "Bhatt", "Kulkarni", "Menon",
    "Rao", "Das", "Ghosh", "Sinha", "Jain", "Agarwal", "Thakur", "Mishra", "Pillai",
)

# Three invented institutes. They differ in how they print course codes and student names.
INSTITUTES = (
    {"name": "Example Institute of Technology", "hyphen": False, "name_style": "upper"},
    {"name": "Sample National Institute of Engineering", "hyphen": True, "name_style": "title"},
    {"name": "Demo University of Technology", "hyphen": False, "name_style": "title"},
)

BRANCHES = {
    "CS": "B.Tech. Computer Science",
    "EC": "B.Tech. Electronics and Communication",
    "ME": "B.Tech. Mechanical Engineering",
    "CE": "B.Tech. Civil Engineering",
    "EE": "B.Tech. Electrical Engineering",
    "MC": "B.Tech. Mathematics and Computing",
}

# (prefix, number, title, credits)
COURSE_POOL = (
    ("MA", "101", "Engineering Mathematics I", 4),
    ("MA", "102", "Engineering Mathematics II", 4),
    ("MA", "108", "Applied Calculus", 4),
    ("MA", "203", "Discrete Mathematics", 3),
    ("MA", "204", "Probability and Statistics", 3),
    ("MA", "205", "Linear Algebra", 3),
    ("MA", "301", "Numerical Methods", 3),
    ("CS", "101", "Programming Fundamentals", 4),
    ("CS", "105", "Computer Graphics", 3),
    ("CS", "108", "Information Systems", 3),
    ("CS", "201", "Data Structures", 4),
    ("CS", "202", "Computer Organization", 3),
    ("CS", "301", "Operating Systems", 4),
    ("CS", "302", "Database Systems", 3),
    ("CS", "303", "Computer Networks", 3),
    ("CS", "304", "Design of Algorithms", 4),
    ("CS", "305", "Software Engineering", 3),
    ("PH", "101", "Engineering Physics", 3),
    ("PH", "191", "Physics Laboratory", 1),
    ("CH", "101", "Engineering Chemistry", 3),
    ("CH", "191", "Chemistry Laboratory", 1),
    ("EE", "101", "Basic Electrical Engineering", 3),
    ("EE", "201", "Electrical Machines", 4),
    ("EC", "201", "Digital Electronics", 3),
    ("EC", "202", "Signals and Systems", 4),
    ("EC", "203", "Analog Circuits", 3),
    ("ME", "101", "Engineering Mechanics", 3),
    ("ME", "191", "Engineering Graphics", 2),
    ("ME", "201", "Thermodynamics", 3),
    ("ME", "202", "Fluid Mechanics", 4),
    ("CE", "201", "Structural Analysis", 4),
    ("HSS", "101", "Technical Communication", 2),
    ("HSS", "102", "Environmental Studies", 2),
    ("HSS", "201", "Economics for Engineers", 2),
    ("WS", "101", "Workshop Practice", 2),
)

GRADES = tuple(load_grading().grade_scale)  # AA, AB, BB, ... in the order of config/grading.yaml
GRADE_WEIGHTS = (20, 25, 25, 15, 8, 4, 2, 1)  # good grades are common, FF is rare

# Serial numbers full of look-alike digits (0/O, 1/I, 5/S, 8/B), used for the 'confusable_chars' cards.
CONFUSABLE_SERIALS = ("105", "108", "180", "150", "501", "508", "018", "051", "810", "580")


@dataclass
class SemesterResult:
    semester: int
    exam_session: str
    courses: List[dict]
    total_credits: float
    sgpa: float
    cgpa: float


@dataclass
class Student:
    student_id: str
    name: str
    enrollment_no: str
    institute: str
    programme: str
    semesters: Dict[int, SemesterResult]


def _two_places(value: Decimal) -> Decimal:
    return value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def expected_sgpa(courses: Sequence[dict]) -> float:
    """SGPA the way a card computes it: credit-weighted average of grade points, rounded half-up to 2 places."""
    scale = load_grading().grade_scale
    credits = [Decimal(str(course["credits"])) for course in courses]
    points = [Decimal(str(scale[course["grade"]])) for course in courses]
    total_credits = sum(credits, Decimal(0))
    if total_credits == 0:
        return 0.0
    weighted = sum((credit * point for credit, point in zip(credits, points)), Decimal(0))
    return float(_two_places(weighted / total_credits))


def expected_cgpa(semesters_courses: Sequence[Sequence[dict]]) -> float:
    """CGPA: the same average taken over every course of every semester so far."""
    return expected_sgpa([course for courses in semesters_courses for course in courses])


def exam_session_for(admit_year: int, semester: int) -> str:
    """Odd semesters end in November, even ones in April. admit_year is the two-digit joining year."""
    base = 2000 + admit_year
    if semester % 2 == 1:
        return f"NOV {base + (semester - 1) // 2}"
    return f"APR {base + semester // 2}"


def _pick_grades(rng: random.Random, count: int) -> List[str]:
    if len(GRADES) != len(GRADE_WEIGHTS):
        raise ValueError("synth.GRADE_WEIGHTS needs one weight per grade in config/grading.yaml")
    return rng.choices(GRADES, weights=GRADE_WEIGHTS, k=count)


def make_student(
    rng: random.Random,
    number: int,
    used_enrollments: Set[str],
    last_semester: int,
    confusable: bool = False,
) -> Student:
    """Invent one student and simulate every semester up to last_semester."""
    institute = rng.choice(INSTITUTES)
    branch = "CS" if confusable else rng.choice(sorted(BRANCHES))
    admit_year = rng.choice((21, 22, 23, 24))
    name = f"{rng.choice(FIRST_NAMES)} {rng.choice(LAST_NAMES)}"
    if institute["name_style"] == "upper":
        name = name.upper()

    while True:
        serial = rng.choice(CONFUSABLE_SERIALS) if confusable else f"{rng.randint(1, 199):03d}"
        enrollment_no = f"U{admit_year}{branch}{serial}"
        if enrollment_no not in used_enrollments:
            break
        admit_year = rng.choice((21, 22, 23, 24))
    used_enrollments.add(enrollment_no)

    available = list(COURSE_POOL)
    semesters: Dict[int, SemesterResult] = {}
    history: List[List[dict]] = []
    for semester in range(1, last_semester + 1):
        picked = rng.sample(available, rng.randint(5, 8))
        for item in picked:
            available.remove(item)
        grades = _pick_grades(rng, len(picked))
        courses = []
        for (prefix, course_number, title, credits), grade in zip(picked, grades):
            code = f"{prefix}-{course_number}" if institute["hyphen"] else f"{prefix}{course_number}"
            courses.append({"course_code": code, "course_title": title, "credits": float(credits), "grade": grade})
        history.append(courses)
        semesters[semester] = SemesterResult(
            semester=semester,
            exam_session=exam_session_for(admit_year, semester),
            courses=courses,
            total_credits=float(sum(course["credits"] for course in courses)),
            sgpa=expected_sgpa(courses),
            cgpa=expected_cgpa(history),
        )

    return Student(
        student_id=f"S{number:03d}",
        name=name,
        enrollment_no=enrollment_no,
        institute=institute["name"],
        programme=BRANCHES[branch],
        semesters=semesters,
    )


def record_for(student: Student, semester: int) -> dict:
    """The record exactly as a correct card for this student and semester would print it."""
    result = student.semesters[semester]
    return {
        "institute_name": student.institute,
        "student_name": student.name,
        "enrollment_no": student.enrollment_no,
        "programme": student.programme,
        "semester": semester,
        "exam_session": result.exam_session,
        "courses": copy.deepcopy(result.courses),
        "total_credits": result.total_credits,
        "sgpa": result.sgpa,
        "cgpa": result.cgpa,
    }


# ---- deliberate contradictions in the printed content -------------------------------------------


def with_wrong_sgpa(rng: random.Random, record: dict) -> dict:
    """Print an SGPA that does not follow from the course table (off by at least 0.15)."""
    changed = copy.deepcopy(record)
    shift = round(rng.uniform(0.15, 0.90), 2)
    changed["sgpa"] = round(record["sgpa"] - shift, 2) if record["sgpa"] >= 5 else round(record["sgpa"] + shift, 2)
    return changed


def with_wrong_total_credits(rng: random.Random, record: dict) -> dict:
    """Print a total-credits figure that is not the sum of the course credits."""
    changed = copy.deepcopy(record)
    shift = rng.choice((1.0, 2.0, 3.0))
    lower = max(1.0, record["total_credits"] - shift)
    changed["total_credits"] = record["total_credits"] + shift if rng.random() < 0.5 or lower == record["total_credits"] else lower
    return changed


def with_wrong_cgpa(rng: random.Random, record: dict) -> dict:
    """Print a CGPA that does not follow from the semesters so far (off by at least 0.30)."""
    changed = copy.deepcopy(record)
    shift = round(rng.uniform(0.30, 1.00), 2)
    changed["cgpa"] = round(record["cgpa"] - shift, 2) if record["cgpa"] >= 5 else round(record["cgpa"] + shift, 2)
    return changed


def with_reissued_grade(rng: random.Random, student: Student, semester: int, record: dict) -> dict:
    """The same semester re-issued with one grade changed.

    SGPA and CGPA are recomputed, so each card is consistent with itself, but the two cards contradict
    each other. A single-card check cannot catch this; only comparing the cards can.
    """
    scale = load_grading().grade_scale
    changed = copy.deepcopy(record)
    rows = [index for index, course in enumerate(changed["courses"]) if course["credits"] >= 3]
    index = rng.choice(rows or list(range(len(changed["courses"]))))
    old_points = scale[changed["courses"][index]["grade"]]
    options = [grade for grade, points in scale.items() if abs(points - old_points) >= 3]
    changed["courses"][index]["grade"] = rng.choice(options)
    changed["sgpa"] = expected_sgpa(changed["courses"])
    earlier = [student.semesters[number].courses for number in range(1, semester)]
    changed["cgpa"] = expected_cgpa(earlier + [changed["courses"]])
    return changed
