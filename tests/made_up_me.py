"""An invented student for the tests. Nobody real, and never used outside `tests/`."""

from __future__ import annotations

import base64

# A white PNG of one pixel, where a test needs any picture.
ONE_PIXEL = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8/5+hHgAHggJ/PchI7wAAAABJRU5ErkJggg=="
)

RESUME = """# Asha Testperson
asha.testperson@example.com | +91 98765 43210 | Pune, India | https://github.com/asha-testperson | https://linkedin.com/in/asha-testperson

## Education
### B.Tech Computer Science (AI and Data Science) | Example Institute of Technology, Pune | 2025 - 2029
- CGPA 8.4 of 10

## Technical Skills
- Languages: C++, Java, Python, SQL
- Tools: Git, Excel, Pandas, Flask

## Experience
### Web Development Intern | Example Foundation | May 2026 - Jul 2026
- Built the event sign-up page in Flask, used by 300 volunteers
- Wrote SQL queries for the weekly attendance report
- Answered questions from the volunteer team

## Projects
### Chess Clock | Java | Jan 2026
- Built a two-player chess clock with increments in Java
- Drew the screens by hand before coding them
### Bus Delay Explorer | Python, Pandas, SQL | Mar 2026
- Cleaned 40,000 rows of public bus timings with Pandas
- Stored them in SQLite and wrote SQL to find the ten most delayed routes
### Library Fines | C++ | Aug 2025
- Calculated library fines from a text file in C++

## Achievements
- Second place in the college coding contest, 2026
- Volunteer at the science fair
"""

GITHUB = {
    "user": "asha-testperson",
    "read_at": "2026-12-27T05:00:00",
    "own": 2,
    "forks": 0,
    "unread": [],
    "repos": [
        {
            "name": "weather-pipeline",
            "url": "https://github.com/asha-testperson/weather-pipeline",
            "description": "Downloads daily weather files and loads them into PostgreSQL with Airflow.",
            "pushed_at": "2026-11-02T10:00:00Z",
            "proof": {
                "python": "90% of the code is Python",
                "airflow": "dags/load.py imports airflow",
                "postgresql": "requirements.txt lists psycopg2",
                "docker": "the file Dockerfile",
            },
            "mentioned": ["data_pipelines"],
        },
        {
            "name": "dotfiles",
            "url": "https://github.com/asha-testperson/dotfiles",
            "description": "",
            "pushed_at": "2026-01-02T10:00:00Z",
            "proof": {"docker": "the file Dockerfile"},
            "mentioned": [],
        },
    ],
}
