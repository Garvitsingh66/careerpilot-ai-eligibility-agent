import re

SKILL_ALIASES = {
    "js": "javascript", "ecmascript": "javascript", "ts": "typescript", "py": "python",
    "python3": "python", "postgres": "postgresql", "psql": "postgresql", "k8s": "kubernetes",
    "node": "nodejs", "node.js": "nodejs", "reactjs": "react", "react.js": "react",
    "golang": "go", "ml": "machine learning", "gcp": "google cloud",
}

EDU_RANK = {
    "highschool": 1, "secondary": 1, "diploma": 2, "associate": 2,
    "bachelor": 3, "bachelors": 3, "bsc": 3, "bs": 3, "ba": 3, "btech": 3, "be": 3,
    "master": 4, "masters": 4, "msc": 4, "ms": 4, "mtech": 4, "mba": 4, "ma": 4,
    "phd": 5, "doctorate": 5,
}
EDU_NAMES = {1: "high school", 2: "diploma", 3: "bachelor", 4: "master", 5: "doctorate"}

KNOWN_RESTRICTIONS = {"NO_SPONSORSHIP", "NO_VISA_SPONSORSHIP", "ONSITE_ONLY", "ON_SITE_ONLY"}


def skill(s: str) -> str:
    s = re.sub(r"\s+", " ", s.strip().lower())
    return SKILL_ALIASES.get(s, s)


def edu_rank(level: str):
    return EDU_RANK.get(re.sub(r"[.'\s]|degree", "", level.lower()))


def restriction(r: str) -> str:
    return re.sub(r"[^A-Z0-9]+", "_", r.strip().upper()).strip("_")


def norm_text(s: str) -> str:
    return re.sub(r"\s+", " ", s.strip().lower())
