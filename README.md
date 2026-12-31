# Trail Journal

Log hikes and watch your distance add up. A full stack portfolio app with a responsive browser frontend, a Python HTTP API, and SQLite persistence.

## Run

Requires Python 3.10 or newer. No third-party packages or API keys are needed.

```bash
python app.py
```

Open http://localhost:8000. Set the `PORT` environment variable to use another port. The SQLite database is created on first use.

## Features

- Add, edit, delete, and search records.
- See project-specific summary metrics.
- Export records as CSV.
- Validate data on the backend.

## API

`GET /api/config`, `GET /api/records`, `POST /api/records`, `PUT /api/records/{id}`, `DELETE /api/records/{id}`, `GET /api/summary`, `GET /api/export`.

This is a single-user demo. Add authentication and deployment configuration before hosting it for multiple users.
