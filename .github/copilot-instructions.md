# Coffee Cleaning Report System - AI Agent Instructions

## Project Overview
A hybrid Telegram bot + Flask web dashboard for managing coffee shop cleaning operations and supply inventory tracking. The bot handles user input for cleaning reports (with photos), cost calculations for supplies, and the Flask dashboard visualizes reports and supply analytics.

## Architecture

### Core Components
1. **Bot (`bot.py`)**: Async Telegram bot using aiogram 3.6.0
   - Collects cleaning reports with before/after photos (4 points: espresso point, machine interior)
   - Uses FSM (Finite State Machine) for multi-step data collection
   - Calculates supply costs with hardcoded unit prices (g, bottles, packs)
   - Saves photos locally to `photos/` directory with timestamps
   - Sends reports to Flask backend via `database.save_cleaning_report()`

2. **Web Dashboard (`app.py`)**: Flask server on port 80
   - `/` endpoint: Main dashboard showing recent reports, location stats, monthly supply breakdown
   - `/api/reports`: JSON endpoint returning recent reports with supply counts
   - `/api/monthly/<locationname>`: Monthly supply usage by location
   - Uses eager loading (`joinedload`) to avoid N+1 queries with location data

3. **Database Layer (`database.py`, `models.py`)**:
   - SQLite via SQLAlchemy ORM
   - Three core models: `User`, `Location`, `CleaningReport`
   - `CleaningReport` stores supplies as JSON arrays, costs as JSON dicts
   - Supports both local dev (`coffee_db.sqlite`) and Amvera deployment (`/data/coffee_db.sqlite`)
   - Environment detection via `AMVERA=1` flag

4. **Database Functions (`database.py`)**:
   - `save_cleaning_report(data: Dict)`: Main write path, validates location exists
   - `get_location_summary()`: Aggregates total/avg/min/max costs per location
   - `get_monthly_supplies_by_location()`: Groups supplies by month with `norm_item()` normalization

### Data Flow
```
Telegram Bot → collect photos + supplies + costs → save_cleaning_report()
                                                    → SQLite CleaningReport
                                                    ↓
Flask Dashboard → query recent reports → render dashboard.html
                → query location stats → display analytics
                → /api/* endpoints → CORS enabled for client-side requests
```

## Key Patterns & Conventions

### Supply Tracking
- Supplies stored as JSON array with `[{"item": name, "qty": number}]` structure
- Costs calculated with hardcoded unit prices in `bot.py`:
  - Grams: coffee, dry milk, chocolate, raf mix, sugar (price per gram)
  - Bottles: water, syrup
  - Packs: cups, lids, stirrers, napkins, wet wipes, holders
- All costs rounded to 2 decimals for money fields
- Example: `{"кофе": 10, "стаканы": 5}` (grams and packs)

### Database Session Management
- Always use try/finally: `db = SessionLocal()` → use → `db.close()` in finally block
- Never leave sessions open—prevents connection pool exhaustion
- Example in `database.py` functions and `app.py` routes

### Date/Time Handling
- Store all dates in UTC via `datetime.now()`
- Format for display: `"%d.%m.%Y %H:%M:%S"` (Russian format, 24-hour)
- Photo filenames use: `"%Y%m%d_%H%M%S"` + safe location name (spaces → underscores)

### Photo Storage
- Save locally to `PHOTOS_DIR` (initialized in `bot.py`)
- Filename: `{prefix}_{safe_location}_{timestamp}.jpg`
- Prefixes: `point_photo_before`, `point_photo_after`, `machine_inside_before`, `machine_inside_after`
- No external file service—purely local filesystem

### Text Normalization
- Use `norm_item()` from `database.py`: strips, lowercases, normalizes whitespace
- Critical for supply matching when aggregating by month (handles typos/variations)

## Development & Deployment

### Running Locally
- Flask: `python app.py` (port 80, requires admin on Windows)
- Bot: `python bot.py` (requires `API_TOKEN` and `ADMIN_CHAT_ID` in `.env`)
- Combined: `python main.py` (Flask in daemon thread + bot in main event loop)

### Environment Variables Required
```
API_TOKEN=<telegram-bot-token>
ADMIN_CHAT_ID=<admin-chat-id>
DATABASE_URL=<optional-override>  # Falls back to local/Amvera based on AMVERA flag
AMVERA=1  # Switch to Amvera deployment DB path
PORT=<optional>  # Flask port override
```

### Deployment (Amvera)
- Defined in `amvera.yml`: Python 3.11, pip toolchain
- Entrypoint: `bot.py` (runs both Flask + bot via async threading)
- Persistence: `/data/` mounted for database and photos
- Port: 80 (containerPort in amvera.yml)

### Testing/Debugging
- `check_db.py`: Debug script to inspect database contents
- `check_report_details.py`: Inspect specific report details
- Enable SQLAlchemy echo: Change `echo=False` to `echo=True` in `models.py` for SQL logging

## Important Implementation Notes

1. **Location Validation**: Always check location exists before creating reports—no foreign key cascade on insert
2. **JSON Flexibility**: Supply/cost JSON may be null—use `.get()` with defaults and check for None
3. **Flask Eager Loading**: Use `joinedload(CleaningReport.location)` to fetch location in one query
4. **Cost Calculation**: Hardcoded prices in `bot.py` (lines ~47-60)—update only there for consistency
5. **Cleanliness Rating**: Stored as string (not enum)—values determined by bot FSM states
6. **Session Scope**: Each function creates its own session—NOT shared globally (safety over performance)

## File Organization
```
├── bot.py          # Telegram bot logic, FSM states, supply cost calc
├── app.py          # Flask routes, dashboard rendering, API endpoints
├── models.py       # SQLAlchemy ORM + database connection config
├── database.py     # Query functions, report save, aggregations
├── main.py         # Entry point: runs Flask + bot in async/threaded model
├── models.py, requirements.txt, amvera.yml
├── templates/dashboard.html  # Jinja2 template for dashboard
├── static/img/     # Static assets
├── photos/         # Local storage for cleaning report photos
└── .env           # Local dev config (API_TOKEN, ADMIN_CHAT_ID)
```

## Common Tasks

- **Add new supply item**: Add unit price constant in `bot.py`, update `calc_supply_costs()` function
- **Add new location**: Use bot commands to create via `/addlocation` or DB direct insert
- **Modify dashboard metrics**: Edit `get_location_summary()` in `database.py` and template rendering in `app.py`
- **Change date format**: Update format strings in relevant functions (e.g., `"%d.%m.%Y"`)
- **Debug report save failures**: Check `save_cleaning_report()` for location validation and JSON parsing errors
