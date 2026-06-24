# Smart Lab Monitoring System

A Flask-based equipment reservation and queue management system for laboratories.

## Setup

1. Open the project folder in VS Code
2. Install Python extension and SQLite Viewer extension (by qwtel)
3. Open a terminal in VS Code and run:

```
pip install -r requirements.txt
python seed.py
python main.py
```

4. Open http://localhost:5000 in your browser

## Usage

- Register an account or login with a seeded user
- Browse equipment, join queues, and track usage
- Admins can manage equipment and view analytics

## Tech

Flask, SQLAlchemy, Flask-Login, SQLite
